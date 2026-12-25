"""按插件 ID 隔离设置、持久数据与可重建缓存，不依赖宿主聊天库。"""

from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
import json
from pathlib import Path, PureWindowsPath
import sqlite3
from urllib.parse import quote

from .sdk import identifier


def plugin_directory_name(owner: str) -> str:
    """合法 ID 不能以下划线开头，转义 Windows 设备名不会与其他插件重名。"""
    identifier(owner)
    return "_" + owner if PureWindowsPath(owner).is_reserved() else owner


def _encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _key(key: str) -> str:
    if not isinstance(key, str) or not key:
        raise ValueError("插件设置键须为非空字符串")
    return key


class PluginStorage:
    """小型 JSON 存放在本插件的设置库。其余数据格式由插件自行管理。"""

    __slots__ = ("_root", "_readonly")

    def __init__(self, root: Path, owner: str, *, readonly: bool = False):
        self._root = root / "plugin_files" / plugin_directory_name(owner)
        self._readonly = readonly

    @property
    def readonly(self) -> bool:
        return self._readonly

    def _directory(self, name: str) -> Path:
        path = self._root / name
        if not self.readonly:
            path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def data_dir(self) -> Path:
        return self._directory("data")

    @property
    def cache_dir(self) -> Path:
        return self._directory("cache")

    def get(self, key: str):
        return self.get_many([key])[key]

    def get_many(self, keys: Iterable[str]) -> dict:
        """一次查询取得同一快照，缺失的键返回 None。"""
        if isinstance(keys, (str, bytes)):
            raise ValueError("请提供插件设置键的集合")
        values = dict.fromkeys(_key(key) for key in keys)
        path = self._root / "settings.sqlite3"
        if not values or not path.is_file():
            return values
        # 设备路径与 UNC 前缀必须保留在文件名中，不能作为 URI 的主机名。
        source = "file:" + quote(str(path), safe="/:") + "?mode=ro"
        with closing(sqlite3.connect(source, uri=True)) as db:
            db.execute("BEGIN")
            # 首次写入创建了文件但尚未提交表时，读者仍应看到之前的空快照。
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'").fetchone():
                return values
            rows = db.execute("SELECT key,value FROM settings WHERE key IN (SELECT value FROM json_each(?))",
                              (_encode(list(values)),))
            values.update((key, json.loads(value)) for key, value in rows)
        return values

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        if self.readonly:
            raise PermissionError("当前插件回调只允许查询")
        self._root.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self._root / "settings.sqlite3")) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            yield db

    def set(self, key: str, value) -> None:
        key, encoded = _key(key), _encode(value)
        with self._write() as db:
            db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, encoded))

    def compare_set(self, key: str, expected, value) -> bool:
        """在同一写事务内比较并写入，避免并发修改相互覆盖。"""
        key, before, after = _key(key), _encode(expected), _encode(value)
        with self._write() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            if (row[0] if row else "null") != before:
                return False
            db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, after))
            return True
