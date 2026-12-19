"""可迁移的伴侣文库。文稿是原件，控制文件只保存授权与进度。"""

from datetime import date, datetime, timedelta
from hashlib import sha256
import json
from os import scandir
from pathlib import Path
import re
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISDIR, S_ISREG
from tempfile import NamedTemporaryFile
from threading import RLock

from harness_host.sdk import PluginError

from .settings import Choices


CURRENT = {
    "user/preferences.md": "当前偏好", "user/profile.md": "生活背景",
    "relationship/understanding.md": "我们的相处", "relationship/promises.md": "约定与后续",
    "self/personality.md": "我怎样看自己", "self/goals.md": "我的愿望",
    "knowledge/people.md": "熟悉的人", "knowledge/places.md": "有意义的地方",
}
RESIDENT = "resident.md"
PAGES = {RESIDENT: "常驻记忆", **CURRENT, "README.md": "阅读说明"}
JOURNAL = re.compile(r"journal/(\d{4})/(?:(daily|weekly|monthly)/(\d{4}-(?:W\d\d|\d\d(?:-\d\d)?))|yearly)\.md")
LOCK = RLock()  # 仅覆盖本地读写，模型运行期间不持有。
ORIGINAL = "original"


def empty_progress():
    return {"ranges": [], "through": {}, "pending": [], "completed": [], "dirty": False, "checked": None}


def journal(kind, day):
    if kind == "weekly":
        year, week, _ = day.isocalendar()
        return f"journal/{year:04}/weekly/{year:04}-W{week:02}.md"
    if kind == "yearly":
        return f"journal/{day.year:04}/yearly.md"
    key = day.isoformat() if kind == "daily" else day.isoformat()[:7]
    return f"journal/{day.year:04}/{kind}/{key}.md"


def period(name):
    """返回归属区间，末日也包含在内。仅承认唯一的规范相对路径。"""
    match = JOURNAL.fullmatch(name)
    if match:
        year, kind, key = match.groups()
        try:
            if kind == "daily":
                first = last = date.fromisoformat(key)
            elif kind == "weekly":
                first = date.fromisoformat(key + "-1")
                last = first + timedelta(days=6)
            elif kind == "monthly":
                first = date.fromisoformat(key + "-01")
                last = (first + timedelta(days=31)).replace(day=1) - timedelta(days=1)
            else:
                kind = "yearly"
                first, last = date(int(year), 1, 1), date(int(year), 12, 31)
            if journal(kind, first) == name:
                return kind, first, last
        except (ValueError, OverflowError):
            pass
    raise PluginError("memory_path", "请选择文库里的有效文稿", 422)


def order(name):
    if name in PAGES:
        return 1, date.max, name
    _, _, end = period(name)
    return 0, end, name


def title(name):
    if name in PAGES:
        return PAGES[name]
    kind, first, _ = period(name)
    label = {"daily": "日记", "weekly": "周记", "monthly": "月记", "yearly": "年记"}[kind]
    return label + " · " + (str(first.year) if kind == "yearly" else Path(name).stem)


def revision(state, raw):
    digest = sha256(raw).hexdigest() if raw is not None else ""
    # 每次切换都换代，避免恢复同一版后误存之前的草稿，包括尚不存在的文稿。
    return f"{state['edition_revision']}:{digest}" if "edition_revision" in state else digest


def atomic(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(handle.name)
    try:
        with handle:
            handle.write(raw)
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def safe(base, name):
    relative = Path(name)
    if relative.anchor or ".." in relative.parts:
        raise PluginError("memory_path", "请选择文库内的路径", 422)
    target = base
    for part in relative.parts:
        target = target / part
        try:
            info = target.lstat()
        except FileNotFoundError:
            break
        if (getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT
                or not (S_ISDIR(info.st_mode) or S_ISREG(info.st_mode) and info.st_nlink == 1)):
            raise PluginError("memory_link", "文库路径不能重定向到其他位置", 403)
    return base / relative


def document(root, name):
    if name not in PAGES:
        period(name)
    return safe(root, name)


class Vault:
    def __init__(self, ctx):
        self.sid = ctx.session_id
        if not self.sid or not re.fullmatch(r"[a-zA-Z0-9_-]+", self.sid):
            raise PluginError("memory_path", "无效的伴侣标识", 422)
        self.base = ctx.paths.data_dir.resolve()

    @property
    def control(self):
        return safe(self.base, "progress/" + self.sid + ".json")

    def directory(self, edition, *, previous=False):
        if edition == ORIGINAL:
            return safe(self.base, ("previous/" if previous else "libraries/") + self.sid)
        if not isinstance(edition, str) or not re.fullmatch(r"[0-9a-f]{32}", edition):
            raise PluginError("memory_path", "无效的文库版本", 422)
        folder = "previous" if previous else "library"
        return safe(self.base, f"editions/{self.sid}/{edition}/{folder}")

    @property
    def root(self):
        return self.directory(self.state().get("edition", ORIGINAL))

    def path(self, name):
        return document(self.root, name)

    def state(self):
        with LOCK:
            control = self.control
            if control.exists():
                return json.loads(control.read_text("utf-8"))
            return {"options": Choices().model_dump(), "revision": 0, "usage": {}, **empty_progress()}

    def save(self, state):
        atomic(self.control, json.dumps(state, ensure_ascii=False, indent=2).encode())

    def read(self, name):
        with LOCK:
            state = self.state()
            path = document(self.directory(state.get("edition", ORIGINAL)), name)
            raw = path.read_bytes() if path.exists() else None
            return {"path": name, "text": raw.decode("utf-8-sig") if raw is not None else "",
                    "revision": revision(state, raw), "exists": raw is not None}

    @staticmethod
    def listing(root):
        # 只枚举约定的文稿路径。切换与清理也遵循同一份清单。
        found = {}
        for name in PAGES:
            path = safe(root, name)
            if path.is_file():
                found[name] = path
        folder = safe(root, "journal")
        if folder.is_dir():
            for entry in folder.iterdir():
                if not re.fullmatch(r"[0-9]{4}", entry.name):
                    continue
                year = safe(folder, entry.name)
                if not year.is_dir():
                    continue
                for directory in (year, safe(year, "daily"), safe(year, "weekly"), safe(year, "monthly")):
                    if not directory.is_dir():
                        continue
                    with scandir(directory) as entries:
                        for item in entries:
                            if not item.name.endswith(".md"):
                                continue
                            path = Path(item.path)
                            name = path.relative_to(root).as_posix()
                            try:
                                period(name)
                            except PluginError:
                                continue
                            if safe(directory, item.name).is_file():
                                found[name] = path
        return found

    def files(self):
        with LOCK:
            return sorted(self.listing(self.root), key=order, reverse=True)

    def search(self, keyword, count, *, names=None):
        with LOCK:
            return self._search(keyword, count, names)

    def _search(self, keyword, count, names):
        key = keyword.strip().casefold()
        hits = []
        listing = self.listing(self.root)
        candidates = sorted(listing, key=order, reverse=True) if names is None else names
        for name in candidates:
            if name not in listing:
                continue
            try:
                text = listing[name].read_text("utf-8-sig")
            except (FileNotFoundError, UnicodeDecodeError):
                continue
            at = text.casefold().find(key)
            if at < 0 and key not in name.casefold():
                continue
            hits.append({"path": name, "title": title(name), "excerpt": text[max(0, at - 100):at + 220]})
            if len(hits) == count:
                break
        return hits

    def commit(self, changes, expected, state):
        """先校验整批所依据的版本。最后写进度，失败还原已替换的文稿。"""
        with LOCK:
            originals = {}
            edition = state.get("edition", ORIGINAL)
            root = self.directory(edition)
            for name, digest in expected.items():
                path = document(root, name)
                raw = path.read_bytes() if path.exists() else None
                if revision(state, raw) != digest:
                    raise PluginError("memory_conflict", title(name) + " 已被修改。请重新读取后再保存", 409)
                originals[name] = raw
            replaced = []
            try:
                for name, text in changes.items():
                    if originals[name] is not None:
                        atomic(document(self.directory(edition, previous=True), name), originals[name])
                    atomic(document(root, name), text.encode())
                    replaced.append(name)
                # 手动改稿不一定改变整理进度，但之前的文库切换预览已失效。
                if changes:
                    state["content_revision"] = state.get("content_revision", 0) + 1
                self.save(state)
            except Exception as exc:
                failed = []
                for name in reversed(replaced):
                    try:
                        if originals[name] is None:
                            document(root, name).unlink()
                        else:
                            atomic(document(root, name), originals[name])
                    except (OSError, PluginError):
                        failed.append(name)
                if failed:
                    raise PluginError("memory_recovery", "请检查原稿与 previous 备份 " + "、".join(failed), 500) from exc
                raise


def guide(offset):
    today = datetime.now().date().isoformat()
    return f"""# 我的记忆

从 {today} 起使用本库。日历沿用初次启用时的 UTC 偏移 {offset:+d} 分钟，以当地午夜为界。
常驻短稿见 [resident.md](resident.md)。先读 self、user、relationship 和 knowledge 里的现状，再按日期读 journal。
同一件事以最近明确更新为准，保留适用条件。旧日记记录当时所知，后来的澄清另看新日期。

journal 按年份保存日记、ISO 周记、自然月记和年记。年记从月记选取珍贵经历，必要时沿日期找回原话。
所有文稿均为 UTF-8 Markdown。可复制整个文库到新环境，在那里重新确认起点和授权。原话标识和媒体只在原实例可定位。
"""
