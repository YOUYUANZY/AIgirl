"""Windows 安装版启动器。只有安装器自带的原版进程可以提交当前版本。"""

from contextlib import closing, suppress
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4
from zipfile import ZipFile
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys

from .distribution import Distribution, RELEASE, safe_entries, version_tuple
from .errors import HostError
from .instance import own_data_root


PROJECT = Path(__file__).resolve().parents[1]
DESKTOP = "aigirl-harness-desktop.exe"
LAUNCHER_VERSION = 1


def load_record(path: Path):
    return json.loads(path.read_text("utf8")) if path.is_file() else None


def save_record(path: Path, record):
    temporary = path.with_name(uuid4().hex + ".part")
    try:
        with temporary.open("x", encoding="utf8") as output:
            json.dump(record, output, ensure_ascii=False)
            output.flush()
            os.fsync(output.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def installed_version(folder: Path):
    return (folder / "version.txt").read_text("utf8").strip()


def launch_directory(project: Path, data: Path) -> Path | None:
    """发行标记、原版启动器会话、安装记录及当前解释器均须匹配。"""
    name = os.environ.get("AIGIRL_LAUNCH_DIR")
    if not name or os.environ.get("AIGIRL_DESKTOP") != "1" or project != PROJECT:
        return None
    session = Path(name).resolve()
    base = session.parent.parent
    if (session.parent.name != ".aigirl-update" or not session.is_dir()
            or Path(sys.executable).resolve() != project / "python/python.exe"
            or not (base / "AIgirl.exe").is_file() or not (base / "components.ini").is_file()
            or data != Path(os.environ["LOCALAPPDATA"]).resolve() / "AIgirl/storage/desktop"):
        return None
    version = installed_version(project)
    if not re.fullmatch(RELEASE, version) or project not in {base / "app", base / "versions" / version}:
        return None
    return session


def validate_release(item, current):
    if version_tuple(item["version"]) <= version_tuple(current):
        raise HostError("update_version", "只能安装更高的正式版本", 409)
    if item["min_launcher"] > LAUNCHER_VERSION:
        raise HostError("update_launcher", "请使用新版安装器升级启动程序", 409)
    if not item["data_compatible"]:
        raise HostError("update_data", "此版本需要单独处理数据升级，不能直接切换", 409)
    if item["platform"] != "win_amd64" or not item["worker_target"]:
        raise HostError("update_platform", "此版本不支持当前桌面环境", 409)


def package_path(data, item):
    return data / "updates" / (item["sha256"] + ".zip")


def matches_payload(raw, item):
    return (os.fstat(raw.fileno()).st_size == item["bytes"]
            and file_digest(raw, "sha256").hexdigest() == item["sha256"])


def inspect_archive(archive, version, settings):
    entries = safe_entries(archive, settings["update_unpacked_bytes"])
    required = {"version.txt", "python/python.exe", DESKTOP, "config.toml", "harness_host/__main__.py",
                "harness_host/updater.py", "plugins/market/plugin.json", "plugins/market.lock.json"}
    if (not required.issubset(e.filename for e in entries if not e.is_dir())
            or archive.getinfo("version.txt").file_size > 128
            or archive.read("version.txt").decode("utf8").strip() != version):
        raise HostError("update_contents", "更新包不完整，或版本与发布清单不符", 422)
    return entries


def _checked_directory(path):
    if path.resolve() != path:
        raise ValueError("更新目录包含重定向")
    return path


def _remove_version(base, version):
    """卸载仅清理安装时登记的文件，新放入的文件和用户数据不在清单内。"""
    if not re.fullmatch(RELEASE, version):
        raise ValueError("无效版本")
    listing = base / ".aigirl-update" / (version + ".files")
    folder = _checked_directory(base / "versions" / version)
    paths = []
    for name in load_record(listing) or ():
        item = _checked_directory(folder / name)
        if not item.is_relative_to(folder) or item == folder or ":" in name:
            raise ValueError("更新清单越界")
        paths.append(item)
    for path in paths:
        path.unlink(missing_ok=True)
    if folder.is_dir():
        for root, _, _ in os.walk(folder, topdown=False):
            if not any(Path(root).iterdir()):
                Path(root).rmdir()
    listing.unlink(missing_ok=True)


def _backup_entries(data: Path):
    skip = {"host.lock", "webview", "updates", "host.sqlite3", "host.sqlite3-wal", "host.sqlite3-shm",
            "host.sqlite3-journal"}

    def walk(folder):
        for entry in folder.iterdir():
            if folder == data and entry.name in skip:
                continue
            yield _checked_directory(entry)
            if entry.is_dir():
                yield from walk(entry)

    yield from walk(data)


def _check_space(base: Path, data: Path, entries):
    # 数据库会同时留一份可恢复备份和一份迁移预检副本，两个目录可能在不同卷。
    database = sum(path.stat().st_size for path in (data / "host.sqlite3", data / "host.sqlite3-wal")
                   if path.is_file())
    backup = database + sum(path.stat().st_size for path in _backup_entries(data) if path.is_file())
    install = database + sum(entry.file_size for entry in entries)
    if base.stat().st_dev == data.stat().st_dev:
        install += backup
    if shutil.disk_usage(base).free <= install or shutil.disk_usage(data).free <= backup:
        raise HostError("update_space", "磁盘空间不足，无法同时准备新版、数据备份和预检副本", 409)


def _install(base, data, current, request):
    # 核对不可变发布记录，用同一文件句柄核验包摘要并解包。
    source = Distribution(base / "app", data)
    item = source.cached("app")
    if not item or any(item[field] != request[field] for field in ("revision", "version", "sha256")):
        raise HostError("update_changed", "发布清单已变化", 409)
    validate_release(item, installed_version(current))
    version = item["version"]
    folder = _checked_directory(base / "versions" / version)
    listing = base / ".aigirl-update" / (version + ".files")
    with package_path(data, item).open("rb") as raw:
        if not matches_payload(raw, item):
            raise HostError("update_integrity", "安装包已变化", 422)
        raw.seek(0)
        with ZipFile(raw) as archive:
            entries = inspect_archive(archive, version, source.settings)
            if listing.exists():
                _remove_version(base, version)
            # 断电可能只留下未登记的空目录。禁止解包到残留用户文件的目录。
            if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
                raise HostError("update_occupied", "目标版本目录含未登记的文件，已保留", 409)
            _check_space(base, data, entries)
            folder.mkdir(parents=True, exist_ok=True)
            save_record(listing, [entry.filename for entry in entries if not entry.is_dir()])
            archive.extractall(folder, members=entries)
    return folder, item, source.settings["update_start_timeout_seconds"]


def _backup(data: Path, destination: Path, operation: str):
    """在独占宿主目录且旧实例退出后备份。浏览器缓存、更新包及锁不属于业务数据。"""
    _checked_directory(destination).mkdir(parents=True)
    try:
        _copy_data(data, destination, operation)
    except Exception:
        # 只清理这次刚创建、未能验证的副本，避免部分备份占满旧版恢复所需的磁盘。
        shutil.rmtree(destination, ignore_errors=True)
        raise


def _copy_data(data: Path, destination: Path, operation: str):
    with (closing(sqlite3.connect((data / "host.sqlite3").as_uri() + "?mode=ro", uri=True)) as db,
          closing(sqlite3.connect(destination / "host.sqlite3")) as copy):
        db.backup(copy)
        if (copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                or copy.execute("SELECT status FROM operations WHERE id=?", (operation,)).fetchone() != ("completed",)):
            raise HostError("update_backup", "数据库备份验证失败", 409)
    for entry in _backup_entries(data):
        target = destination / entry.relative_to(data)
        if entry.is_dir():
            target.mkdir()
        else:
            shutil.copyfile(entry, target)
            with entry.open("rb") as before, target.open("rb") as after:
                if file_digest(before, "sha256").digest() != file_digest(after, "sha256").digest():
                    raise HostError("update_backup", "文件备份验证失败", 409)


def _preflight(session: Path):
    """仅加载候选宿主和数据库副本。预检不启动业务插件、任务、服务器和模型。"""
    from .http import create_app  # noqa: F401
    from .plugin_workers import worker_target
    from .sdk import CAPABILITIES, HOST_API_VERSION
    from .store import Store

    item = load_record(session / "verify.json")
    if (installed_version(PROJECT) != item["version"] or worker_target() != item["worker_target"]
            or item["host_api"] != HOST_API_VERSION or set(item["capabilities"]) != CAPABILITIES):
        raise ValueError("发布清单与运行环境不符")
    Store(session).sessions()


def _desktop(folder, data, session):
    env = dict(os.environ, HARNESS_DATA_ROOT=str(data), HARNESS_PYTHON=str(folder / "python/python.exe"),
               AIGIRL_LAUNCH_DIR=str(session))
    return subprocess.Popen([folder / DESKTOP], cwd=folder, env=env)


def _confirm(process, session, request, timeout):
    deadline = monotonic() + timeout
    while process.poll() is None and monotonic() < deadline and not (session / "abort").exists():
        ready = load_record(session / "ready.json")
        if ready is not None:
            # 原版市场缺失或损坏时，本体更新本身可以恢复随附组件。
            if "market" not in request["running"] and ready["running"].get("market") == ["builtin", None]:
                ready["running"].pop("market")
            if (ready["session"] != session.name or ready["version"] != request["version"]
                    or ready["running"] != request["running"]):
                raise HostError("update_health", "候选版本或运行插件与预期不一致", 409)
            return
        sleep(.1)
    raise HostError("update_start_failed", "候选版本启动失败或未按时就绪", 409)


def _attempt(base, data, current, request, session):
    state = session.parent
    started = monotonic()
    candidate = None
    switched = False
    version = request["version"]

    def report(stage, code, message):
        return dict(operation=request["operation"], version=version, stage=stage, code=code,
                    duration_ms=round(1000 * (monotonic() - started)), message=message)

    try:
        with own_data_root(data):
            folder, item, timeout = _install(base, data, current, request)
            backup = data / "updates/backups" / session.name
            _backup(data, backup, request["operation"])
            with TemporaryDirectory(prefix="probe-", dir=state) as temp:
                probe = Path(temp)
                shutil.copyfile(backup / "host.sqlite3", probe / "host.sqlite3")
                save_record(probe / "verify.json", item)
                subprocess.run([folder / "python/python.exe", "-B", "-m", "harness_host.updater",
                                "--verify", str(probe)], cwd=folder, timeout=timeout, check=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
        save_record(session / "previous.json", installed_version(current))
        save_record(session / "trial.json", request)
        candidate = _desktop(folder, data, session)
        _confirm(candidate, session, request, timeout)
        save_record(session / "result.json", report("app_accepted", "ok", f"已更新至 {version}"))
        save_record(base / "current.txt", version)
        switched = True
        (session / "accepted").touch()
        return candidate, folder
    except Exception as error:
        if candidate:
            with suppress(OSError):
                (session / "abort").touch()
            try:
                candidate.wait(timeout=15)
            except subprocess.TimeoutExpired:
                candidate.terminate()
                candidate.wait()
        if switched:
            (session / "previous.json").replace(base / "current.txt")
        code = getattr(error, "code", type(error).__name__)
        (session / "trial.json").unlink(missing_ok=True)
        # 磁盘写满时，回退回执本身也可能写不进。不能因此拦下旧版或留下一条成功回执。
        result = session / "result.json"
        result.unlink(missing_ok=True)
        try:
            save_record(result, report("app_recovered", code,
                        f"更新 {version} 失败，继续使用 {installed_version(current)}（{code}）"))
        except OSError:
            if sys.stderr:
                with suppress(OSError):
                    print(f"update_recovery_log_failed {request['operation']} {code}", file=sys.stderr)
        return _desktop(current, data, session), current


def _run(base, state, data):
    current = base / "app"
    version = load_record(base / "current.txt")
    if version and version != installed_version(current):
        if not re.fullmatch(RELEASE, version):
            raise ValueError("无效版本")
        current = _checked_directory(base / "versions" / version)
        if installed_version(current) != version:
            raise ValueError("无效的当前安装记录")
    request = None
    while True:
        session = state / uuid4().hex
        session.mkdir()
        try:
            if request:
                process, current = _attempt(base, data, current, request, session)
            else:
                process = _desktop(current, data, session)
            code = process.wait()
            request = load_record(session / "request.json")
            if code or not request or not (session / "stopped").exists():
                return code
        finally:
            shutil.rmtree(session)


def main():
    if sys.argv[1:2] == ["--verify"]:
        _preflight(Path(sys.argv[2]))
        return 0
    base = PROJECT.parent
    if PROJECT.name != "app" or not (base / "AIgirl.exe").is_file() or not (base / "components.ini").is_file():
        raise ValueError("缺少安装记录")
    state = _checked_directory(base / ".aigirl-update")
    with own_data_root(state):
        if sys.argv[1:] != ["--uninstall"]:
            data = Path(os.environ["HARNESS_DATA_ROOT"]).resolve()
            return _run(base, state, data)
        for receipt in state.glob("*.files"):
            _remove_version(base, receipt.stem)
        (base / "current.txt").unlink(missing_ok=True)
    (state / "host.lock").unlink(missing_ok=True)
    for folder in (state, base / "versions"):
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
    return 0


if __name__ == "__main__":
    sys.exit(main())
