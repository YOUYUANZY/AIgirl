"""切换当前文库。控制文件原子发布后，才清理被替换的旧版。"""

from datetime import datetime
from uuid import uuid4

from harness_host.sdk import PluginError

from .vault import ORIGINAL, Vault, atomic, empty_progress, guide, safe


def describe(state):
    backup = state.get("backup")
    return {"edition": state.get("edition", ORIGINAL),
            "backup": {key: backup[key] for key in ("edition", "at")} if backup else None}


def toggle(state, enabled: bool, latest: int):
    """关闭期间，两版文库的自动读取范围都要断开。"""
    if backup := state.get("backup"):
        ranges = backup["ranges"]
        if enabled:
            ranges.append([latest, None])
        elif ranges and ranges[-1][1] is None:
            ranges[-1][1] = latest


def progress(state):
    keys = (*empty_progress(), "scanned", "selected_through", "last_replay")
    return {"edition": state.get("edition", ORIGINAL), **{k: state[k] for k in keys if k in state}}


def verify(vault: Vault, edition: str):
    if "README.md" not in vault.listing(vault.directory(edition)):
        raise PluginError("memory_backup", "文库缺少阅读说明，请检查文库目录后重试", 409)


def discard(vault: Vault, edition: str):
    """只删除该版两处目录中能被插件识别的文稿。额外放入的文件保留原位。"""
    files = []
    folders = set()
    roots = vault.directory(edition), vault.directory(edition, previous=True)
    for root in roots:
        if root.exists():
            folders.add(root)
            for path in vault.listing(root).values():
                files.append(path)
                folders.update(parent for parent in path.parents if parent.is_relative_to(root))
    if edition != ORIGINAL:
        folders.add(roots[0].parent)
    for path in files:
        safe(vault.base, path.relative_to(vault.base)).unlink()
    for folder in sorted(folders, key=lambda p: len(p.parts), reverse=True):
        safe(vault.base, folder.relative_to(vault.base)).rmdir()


def create(vault: Vault, updated: dict, latest: int):
    edition = uuid4().hex
    updated.update(empty_progress(), edition=edition, ranges=[[latest, None]])
    root = vault.directory(edition)
    root.parent.mkdir(parents=True)
    try:
        atomic(root / "README.md", guide(updated["offset"]).encode())
        vault.save(updated)
    except Exception:
        try:
            discard(vault, edition)
        except (OSError, PluginError) as exc:
            raise PluginError("memory_recovery", f"切换失败，暂存目录未清理完，请检查 {root.parent}", 500) from exc
        raise


def rotate(vault: Vault, state: dict, latest: int, *, restore: bool = False) -> str | None:
    """在调用方持有 LOCK 时切换。当前设置、指令和额度不随文库回滚。"""
    old = state.get("backup")
    current = progress(state)
    if old and old["edition"] == current["edition"]:
        raise PluginError("memory_backup", "两版文库指向同一位置，请检查文库进度文件", 409)
    revision = state["revision"] + 1
    retained = {k: state[k] for k in ("options", "prompts", "usage", "offset", "replay") if k in state}
    backup = {**current, "at": datetime.now().astimezone().isoformat(timespec="seconds")}
    updated = dict(retained, revision=revision, edition_revision=revision, backup=backup)
    try:
        verify(vault, current["edition"])
        if restore:
            if not old:
                raise PluginError("memory_no_backup", "没有可以恢复的上版", 409)
            verify(vault, old["edition"])
            updated.update(progress(old))
            vault.save(updated)
        else:
            create(vault, updated, latest)
    except OSError as exc:
        raise PluginError("memory_switch", "文库切换失败，原有版本已保留，请检查文件访问权限和可用空间", 500) from exc
    state.clear()
    state.update(updated)
    if old and not restore:
        try:
            discard(vault, old["edition"])
        except (OSError, PluginError):
            location = (f"libraries/{vault.sid}、previous/{vault.sid}" if old["edition"] == ORIGINAL
                        else f"editions/{vault.sid}/{old['edition']}")
            return f"文库已切换。被替换的旧版有文件或目录未清理，请检查 {location}。"
    return None
