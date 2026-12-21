"""可信插件包内的 Python 组件。只在工作进程中加载组件的私有库。"""

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from importlib.machinery import EXTENSION_SUFFIXES, ExtensionFileLoader, FileFinder, SourceFileLoader
import keyword
import os
from pathlib import Path, PureWindowsPath
import subprocess
import sys
import sysconfig
from threading import Lock

from .errors import HostError


@dataclass(frozen=True)
class WorkerSpec:
    name: str
    target: str
    imports: tuple[str, ...]


def parse_worker(name: str, raw: object) -> WorkerSpec:
    if (not isinstance(raw, dict) or set(raw) != {"target", "imports"}
            or not isinstance(raw["target"], str) or not raw["target"]
            or PureWindowsPath(name).is_reserved()):
        raise ValueError("无效的 Python 组件声明")
    imports = raw["imports"]
    if (not isinstance(imports, list) or not imports
            or not all(isinstance(item, str) and item.isidentifier() and not keyword.iskeyword(item)
                       and item not in sys.stdlib_module_names and not PureWindowsPath(item).is_reserved()
                       for item in imports)
            or len({item.casefold() for item in imports}) != len(imports)):
        raise ValueError("imports 须为不重复的私有顶层模块名")
    return WorkerSpec(name, raw["target"], tuple(imports))


def worker_target() -> str:
    abi = "cp%d%d" % sys.version_info[:2]
    if sysconfig.get_config_var("Py_GIL_DISABLED"):
        abi += "t"
    return abi + "-" + sysconfig.get_platform().replace("-", "_")


def _file(path: Path) -> bool:
    return path.is_file() and path.resolve() == path


def validate_workers(root: Path, specs: tuple[WorkerSpec, ...], backend: str | None, frontend: str | None) -> None:
    if not specs:
        return
    root = root.resolve()
    workers = root / "workers"
    for entry in (backend, frontend):
        if entry is None:
            continue
        path = PureWindowsPath(entry)
        if (path.anchor or path.as_posix() != entry or ".." in path.parts or ":" in entry
                or any(part.endswith((" ", ".")) for part in path.parts) or not _file(root / path)):
            raise ValueError("组件包入口缺失或路径无效")
    if frontend:
        page = (root / frontend).resolve()
        if (not page.is_relative_to(root) or workers.is_relative_to(page.parent)
                or page.is_relative_to(workers)):
            raise ValueError("插件页面和 Python 组件目录须分开")
    for spec in specs:
        if sys.implementation.name != "cpython" or os.name != "nt" or spec.target != worker_target():
            raise ValueError(f"组件 {spec.name} 与当前 Python 运行目标 {worker_target()} 不匹配")
        directory = workers / spec.name
        dependencies = directory / "dependencies"
        if not _file(directory / "main.py") or dependencies.resolve() != dependencies:
            raise ValueError(f"组件 {spec.name} 的入口缺失或路径重定向")
        # 按 CPython 的文件名大小写和扩展后缀查找，不执行包代码。
        finder = FileFinder(str(dependencies), (ExtensionFileLoader, EXTENSION_SUFFIXES),
                            (SourceFileLoader, [".py"]))
        for name in spec.imports:
            module = finder.find_spec(name)
            if not module or not module.origin or not _file(Path(module.origin)):
                raise ValueError(f"组件 {spec.name} 缺少私有模块 {name}")


# 先等宿主将进程加入作业，再让插件接管余下的二进制管道。
# 重新限定搜索路径，避免嵌入式 Python 的 ._pth 顺带引入宿主依赖。
_BOOTSTRAP = """
import sys
if sys.stdin.buffer.read(1) != b'1':
    sys.exit(1)
sys.path[:] = sys.argv[1:]
import runpy
sys.argv[:] = ['main.py']
runpy.run_path('main.py', run_name='__main__')
"""


def _search_path(directory: Path) -> list[str]:
    base = Path(sys.base_prefix)
    version = "%d%d" % sys.version_info[:2]
    paths = [base / f"python{version}.zip", base / "DLLs", base / "Lib"]
    if (base / "_socket.pyd").is_file():  # Windows 嵌入式发行包的标准扩展位于解释器旁。
        paths.append(base)
    return [str(path) for path in (*paths, directory / "dependencies", directory)]


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", ctypes.c_uint64 * 6),
        ("MemoryLimits", ctypes.c_size_t * 4),
    ]


def _check(success):
    if not success:
        raise ctypes.WinError(ctypes.get_last_error())
    return success


def _bind_job(process: subprocess.Popen) -> int:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    job = _check(kernel.CreateJobObjectW(None, None))
    try:
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        _check(kernel.SetInformationJobObject(wintypes.HANDLE(job), 9, ctypes.byref(limits), ctypes.sizeof(limits)))
        kernel.OpenProcess.restype = wintypes.HANDLE
        handle = _check(kernel.OpenProcess(0x0101, False, process.pid))  # SET_QUOTA | TERMINATE
        try:
            _check(kernel.AssignProcessToJobObject(wintypes.HANDLE(job), wintypes.HANDLE(handle)))
        finally:
            kernel.CloseHandle(wintypes.HANDLE(handle))
        return job
    except BaseException:
        kernel.CloseHandle(wintypes.HANDLE(job))
        raise


class PythonWorker:
    """独占一个组件进程。插件约定通信格式，负责业务读写同步和超时。"""

    def __init__(self, directory: Path):
        self._directory = directory
        self._lock = Lock()
        self._process: subprocess.Popen[bytes] | None = None
        self._job: int | None = None
        self._closed = False

    def start(self) -> subprocess.Popen[bytes]:
        with self._lock:
            if self._closed:
                raise HostError("worker_closed", "插件已经释放", 409)
            if self._process is not None and self._process.poll() is None:
                return self._process
            self._stop()
            env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "TEMP", "TMP") if key in os.environ}
            try:
                self._process = subprocess.Popen(
                    [sys.executable, "-I", "-S", "-B", "-u", "-X", "utf8", "-c", _BOOTSTRAP,
                     *_search_path(self._directory)],
                    cwd=self._directory, env=env, creationflags=subprocess.CREATE_NO_WINDOW,
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
                )
                self._job = _bind_job(self._process)
                self._process.stdin.write(b"1")
                return self._process
            except (OSError, ValueError) as error:
                self._stop()
                raise HostError("worker_start_failed", "插件工作进程启动失败", 503) from error

    def stop(self) -> None:
        with self._lock:
            self._stop()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._stop()

    def _stop(self) -> None:
        process = self._process
        if process is None:
            return
        # 先终止作业，解除可能阻塞的管道读写，再关闭本端句柄。
        bound = self._job is not None
        try:
            if bound:
                _check(ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(wintypes.HANDLE(self._job)))
                self._job = None
        finally:
            if not bound or self._job is not None:
                process.kill()
            process.wait()
            process.stdin.close()
            process.stdout.close()
            self._process = None
