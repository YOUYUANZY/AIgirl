"""市场只提交已验证目录里的坐标。目录内容和本机选择在登记时再核对一次。"""
from datetime import datetime, timezone
from pathlib import Path
from shutil import rmtree
import sysconfig
from tempfile import mkdtemp
from typing import Literal
from zipfile import BadZipFile

from pydantic import Field

from .distribution import Distribution, Digest, Name, Positive, SOURCES, StrictRecord, Version, version_tuple
from .errors import HostError
from .plugin_workers import worker_target
from .sdk import HOST_API_VERSION, CAPABILITIES


class Choice(StrictRecord):
    id: Name
    version: Version
    sha256: Digest
    token: Digest


class Selection(StrictRecord):
    revision: Positive
    confirmed: Literal[True]
    items: list[Choice] = Field(min_length=1, max_length=64)


class Market:
    def __init__(self, host, source: Distribution):
        self.host = host
        self.source = source
        self.plugins = host.plugins

    def _require_active(self):
        if "market" not in self.plugins.active:
            raise HostError("market_disabled", "请先启用内置插件市场并重启。", 409)

    def _reason(self, item):
        if not item["data_compatible"]:
            return "此版本需要单独迁移数据"
        if item["host_api"] != HOST_API_VERSION:
            return "宿主接口版本不匹配"
        if missing := set(item["requires"]) - CAPABILITIES:
            return "缺少宿主能力 " + "、".join(sorted(missing))
        if item["platform"] != sysconfig.get_platform().replace("-", "_"):
            return "不支持当前系统架构"
        if item["worker_target"] and item["worker_target"] != worker_target():
            return "需要运行环境 " + item["worker_target"]
        if item["bytes"] > self.source.settings["plugin_bytes"]:
            return "超过本机下载限制"
        return self.source.plugin_incompatibility(item)

    def _rows(self, payload):
        groups = {}
        for item in payload["items"]:
            groups.setdefault(item["id"], []).append(item)
        local = {row["id"]: row for row in self.plugins.status()}
        for name, versions in groups.items():
            versions.sort(key=lambda v: version_tuple(v["version"]), reverse=True)
            best = next((i for i in versions if not self._reason(i)), versions[0])
            reason = self._reason(best)
            record = local.get(name, {})
            installed = record.get("version")
            origin = record.get("origin")
            action = "install"
            if record.get("pending_restart"):
                reason = "请先重启以应用已有更改"
            elif origin == "project":
                reason = "正在使用开发源码，请在开发仓管理"
            elif record:
                try:
                    old = version_tuple(installed)
                    new = version_tuple(best["version"])
                    if old > new:
                        reason = "已安装较新版本，保留现有版本"
                    elif origin == "official":
                        action = "installed" if new == old else "update"
                except ValueError:
                    reason = "无法比较本地版本，请先在已安装中核对"
            yield {**best, "reason": reason, "action": "blocked" if reason else action,
                   "installed_version": installed, "running_version": record.get("running_version"),
                   "origin": origin, "enabled": record.get("enabled", False),
                   "pending_restart": record.get("pending_restart", False), "token": self.plugins.selection(name),
                   "source_url": f'https://github.com/{SOURCES["plugins"]}/tree/{best["source_commit"]}/plugins/{name}'}

    def snapshot(self):
        self._require_active()
        payload = self.source.cached("plugins")
        if not payload:
            return {"revision": 0, "items": [], "warning": None, "checked_at": None}
        stamp = datetime.fromtimestamp(self.source.path("plugins").stat().st_mtime, timezone.utc)
        with self.plugins._lock:
            items = list(self._rows(payload))
        return {"revision": payload["revision"], "checked_at": stamp.isoformat(), "items": items, "warning": None}

    def refresh(self, op):
        self._require_active()
        def log_request(url):
            self.host.event(op.id, "host", "distribution_stage", {"stage": "catalog_request", "url": url})

        payload = self.source.refresh("plugins", on_request=log_request)
        return {"operation_id": op.id, "revision": payload["revision"]}

    def _selected(self, selection):
        self._require_active()
        payload = self.source.cached("plugins")
        if not payload or payload["revision"] != selection.revision:
            raise HostError("market_changed", "插件目录已变更，请刷新后重新选择。", 409)
        rows = {row["id"]: row for row in self._rows(payload)}
        selected = []
        for choice in selection.items:
            row = rows.pop(choice.id, None)
            if not row or any(row[key] != value for key, value in choice.model_dump().items()):
                raise HostError("market_changed", "选择或已安装状态有变化，请重新确认。", 409)
            if row["action"] not in {"install", "update"}:
                raise HostError("market_blocked", row["reason"] or "当前安装已是兼容版本。", 409)
            selected.append(row)
        return selected

    def install(self, op, selection: Selection):
        with self.plugins._lock:
            items = self._selected(selection)
        total = sum(i["bytes"] for i in items)
        completed = 0
        packages = []

        def progress(received, _):
            self.source.progress[op.id] = {"received": completed + received, "total": total}

        def confirm():
            self._selected(selection)
            self.host._close_cancellation(op.id)

        folder = None
        try:
            previous = self.source.check_previous(
                selection.revision, items, lambda: self.host._check_cancel(op.id),
                lambda url: self.host.event(op.id, "host", "distribution_stage",
                                            {"stage": "package_release", "url": url}))
            folder = Path(mkdtemp(dir=self.source.cache, prefix="plugins-"))
            for item in items:
                release = previous.get(item["release_revision"])
                self.host.event(op.id, "host", "distribution_stage", {
                    "stage": "download", "id": item["id"], "version": item["version"],
                    "url": self.source.url("plugins", item, release=release), "revision": selection.revision,
                })
                dest = folder / (item["id"] + ".zip")
                self.source.download("plugins", item, dest, release=release, progress=progress,
                                     check=lambda: self.host._check_cancel(op.id))
                packages.append((dest, item))
                completed += item["bytes"]
            with self.source.lock:
                installed = self.plugins.install_official(
                    packages, op.id, max_bytes=self.source.settings["plugin_unpacked_bytes"], validate=confirm)
        except (OSError, BadZipFile, ValueError, EOFError, NotImplementedError) as error:
            raise HostError("market_package", "安装失败，请核对安装包、磁盘空间和运行环境。", 422) from error
        finally:
            self.source.progress.pop(op.id, None)
            if folder is not None:
                try:
                    rmtree(folder)
                except OSError as error:
                    self.plugins.failed("market", error, "cleanup")
        self.host.event(op.id, "host", "distribution_stage", {"stage": "registered", "installed": installed})
        return {"installed": installed, "operation_id": op.id}
