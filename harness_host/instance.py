"""同一数据根在任意时刻只允许一个宿主执行启动恢复和写入。"""

from contextlib import contextmanager
import errno
import os


class InstanceInUse(Exception):
    pass


@contextmanager
def own_data_root(root):
    root.mkdir(parents=True, exist_ok=True)
    # 互斥的是打开句柄上的锁。退出后保留空文件，让后来者始终锁定同一个文件。
    with (root / "host.lock").open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EAGAIN):
                raise
            raise InstanceInUse from error
        yield
