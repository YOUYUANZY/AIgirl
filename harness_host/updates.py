"""发行桌面的本体更新。宿主负责准备及确认，退出后由原安装器的启动器执行切换。"""

from threading import Lock
from time import monotonic, sleep
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from .distribution import version_tuple
from .errors import HostError
from .updater import (
    inspect_archive, load_record, launch_directory, matches_payload, package_path, save_record, validate_release,
)


class Updates:
    def __init__(self, host, distribution):
        self.host = host
        self.source = distribution
        self.session = launch_directory(distribution.project, host.root)
        self.trial = load_record(self.session / "trial.json") if self.session else None
        self.frozen = bool(self.trial)
        self.lock = Lock()
        self.message = ""

    def start_jobs(self):
        if self.trial:
            return
        if self.session:
            result = load_record(self.session / "result.json")
            if result:
                self.message = result["message"]
                self._record(result)
        self.host.jobs.start()

    def _record(self, result):
        self.host.event(result["operation"], "host", "distribution_stage", {
            "stage": result["stage"], "version": result["version"],
            "code": result["code"], "duration_ms": result["duration_ms"],
        })

    def _running(self):
        # 内置市场随程序更新，允许同一个内置组件换版。普通插件必须保留实际版本与来源。
        return {p["id"]: [p["running_origin"], None if p["running_origin"] == "builtin" else p["running_version"]]
                for p in self.host.plugins.status() if p["running_version"]}

    def confirm_ready(self, session: str | None):
        """首帧已渲染。父进程提交默认版本后，才允许新窗口写入或执行后台任务。"""
        if not self.trial or not self.session:
            raise HostError("no_update_trial", "当前没有待确认的版本", 409)
        if session != self.session.name:
            raise HostError("update_session", "只有当前试运行窗口能确认新版本", 403)
        with self.lock:
            if not self.frozen:
                return {"ready": True}
            ready = {"version": self.source.version, "session": self.session.name, "running": self._running()}
            self.host.store.sessions()
            save_record(self.session / "ready.json", ready)
            deadline = monotonic() + self.source.settings["update_start_timeout_seconds"]
            while not (self.session / "accepted").is_file():
                if (self.session / "abort").exists() or monotonic() >= deadline:
                    (self.session / "abort").touch()
                    raise HostError("update_rejected", "更新验证失败，等待恢复", 409)
                sleep(.05)
            result = load_record(self.session / "result.json")
            self.message = result["message"]
            self.frozen = False
            self.host.jobs.start()
            self._record(result)
            return {"ready": True}

    def _require_installation(self):
        if not self.session:
            raise HostError("not_managed", "仅支持由安装版 AIgirl.exe 启动的桌面更新", 409)
        if self.frozen:
            raise HostError("update_pending", "正在切换版本", 409)

    def _blockers(self, item):
        try:
            validate_release(item, self.source.version)
        except HostError as exc:
            return [str(exc)]
        problems = []
        target = version_tuple(item["version"])
        capabilities = set(item["capabilities"])
        for row in self.host.plugins.status():
            label = row["title"]
            if row["pending_restart"]:
                problems.append(f"{label} 有待生效的更改，请先重启应用")
                continue
            if not row["enabled"] or row["origin"] == "builtin":
                continue
            plugin = self.host.plugins.active.get(row["id"])
            if not plugin:
                problems.append(f"{label} 激活失败，请先修复或停用")
                continue
            spec = plugin.manifest
            if row["origin"] == "official" and (
                target < version_tuple(row["min_app"])
                or row.get("max_app") and target >= version_tuple(row["max_app"])
            ):
                problems.append(f"{label} 不支持此版本，请先更新或停用")
            elif spec.host_api != item["host_api"] or not capabilities.issuperset(spec.requires):
                problems.append(f"{label} 需要的宿主接口已变化，请先更新或停用")
            elif any(worker.target != item["worker_target"] for worker in spec.workers):
                problems.append(f"{label} 与新版 Python 不兼容，请先更新或停用")
        return problems

    def _ready(self, item):
        try:
            with package_path(self.host.root, item).open("rb") as raw:
                return matches_payload(raw, item)
        except OSError:
            return False

    def status(self):
        state = {"managed": bool(self.session), "version": self.source.version, "latest": None,
                 "revision": 0, "changes": "", "bytes": 0, "ready": False, "blockers": [],
                 "message": self.message if self.session else "此实例由源码或独立宿主启动，不能在线更新本体"}
        if not self.session:
            return state
        try:
            item = self.source.cached("app")
            if item is None:
                return state
            if version_tuple(item["version"]) <= version_tuple(self.source.version):
                state["message"] = self.message or "当前已是最新版本"
                return state
            problems = self._blockers(item)
            state.update(latest=item["version"], revision=item["revision"], changes=item["changes"],
                         bytes=item["bytes"], blockers=problems,
                         ready=not problems and self._ready(item))
            if not self.message and any(row["origin"] == "local" for row in self.host.plugins.status()):
                state["message"] = "存在本地插件，兼容性需结合插件说明确认"
        except HostError as exc:
            state["message"] = str(exc)
        return state

    def check(self, op):
        self._require_installation()
        with self.lock:
            self.host._check_cancel(op.id)
            def log_request(url):
                self.host.event(op.id, "host", "distribution_stage", {"stage": "app_check", "url": url})

            item = self.source.refresh("app", check=lambda: self.host._check_cancel(op.id), on_request=log_request)
            self.message = ""
            self.host.event(op.id, "host", "distribution_stage",
                            {"stage": "app_checked", "version": item["version"], "revision": item["revision"]})
            return self.status()

    def _target(self, version, revision=None):
        self._require_installation()
        item = self.source.cached("app")
        if not item or version != item["version"] or revision is not None and item["revision"] != revision:
            raise HostError("update_changed", "可用版本已变化，请重新检查", 409)
        blockers = self._blockers(item)
        if blockers:
            raise HostError("update_blocked", "。".join(blockers), 409)
        return item

    def download(self, op, revision: int, version: str):
        with self.lock:
            item = self._target(version, revision)
            target = package_path(self.host.root, item)
            target.parent.mkdir(exist_ok=True, parents=True)
            temporary = target.with_suffix(f".{uuid4().hex}.part")
            try:
                self.host.event(op.id, "host", "distribution_stage",
                                {"stage": "app_download", "version": version, "url": self.source.url("app", item)})
                def progress(received, total):
                    self.source.progress[op.id] = {"received": received, "total": total}

                self.source.download("app", item, temporary, check=lambda: self.host._check_cancel(op.id),
                                     progress=progress)
                with ZipFile(temporary) as archive:
                    inspect_archive(archive, version, self.source.settings)
                if self._target(version, revision)["sha256"] != item["sha256"]:
                    raise HostError("update_changed", "更新包已变化，请重新检查", 409)
                self.host._close_cancellation(op.id)
                temporary.replace(target)
            except (OSError, BadZipFile, ValueError) as exc:
                raise HostError("update_prepare_failed", "无法准备更新，请检查磁盘空间和安装包", 409) from exc
            finally:
                self.source.progress.pop(op.id, None)
                temporary.unlink(missing_ok=True)
            self.host.event(op.id, "host", "distribution_stage", {"stage": "app_prepared", "version": version})
            return self.status()

    def restart(self, op, version: str):
        with self.lock:
            item = self._target(version)
            if not self._ready(item):
                raise HostError("update_not_ready", "请先下载更新包", 409)
            host = self.host
            slot = host._operation_lock
            # 与 Host.request_cancel 保持相同顺序，避免停止和确认更新相互等待。
            with host._cancellation_lock, slot.changed:
                if (slot.busy or slot.waiting or host.interactive._workers or host.jobs.current
                        or host._cancel_events.keys() - {op.id} or host._closing.is_set()):
                    raise HostError("update_busy", "正在处理消息或其他任务，请稍后再试", 409)
                host._close_cancellation(op.id)
                save_record(self.session / "request.json", {
                    "operation": op.id, "version": version, "revision": item["revision"],
                    "sha256": item["sha256"], "running": self._running(),
                })
                self.frozen = True
                host._closing.set()
            host.event(op.id, "host", "distribution_stage", {"stage": "app_restart_requested", "version": version})
            return {"restarting": True, "version": version, "operation_id": op.id}

    def close_window(self):
        if self.frozen and self.session and (self.session / "request.json").is_file():
            print("HARNESS_RESTART", flush=True)
