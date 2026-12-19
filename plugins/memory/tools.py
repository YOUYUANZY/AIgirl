"""记忆 Agent 单次工作的工具。所有权限在 Python 侧按任务构造。"""

from datetime import date
from itertools import islice
import json
from threading import RLock

from langchain_core.tools import tool
from harness_host.sdk import PluginError

from .history import capacity, messages
from .vault import CURRENT, RESIDENT, period


def inputs(kind, target, files):
    if kind in ("daily", "resident", "request"):
        return files
    _, start, end = period(target)
    allowed = {"weekly": ("daily",), "monthly": ("daily", "weekly"), "yearly": ("monthly",)}
    sources = []
    for name in files:
        if name.startswith("journal/"):
            level, first, last = period(name)
            if level in allowed[kind] and start <= last and first <= end:
                sources.append(name)
    return sources


class Work:
    def __init__(self, ctx, vault, limits, state, task, rows):
        self.ctx, self.vault, self.limits = ctx, vault, limits
        self.state, self.task, self.rows = state, task, rows
        self.kind = task["kind"]
        target = task.get("target")
        self.writable = {target} if target else set()
        if self.kind in ("request", "daily"):
            self.writable.update(CURRENT)
        if self.kind == "request":
            self.writable.add(RESIDENT)
        self.files = inputs(self.kind, target, vault.files())
        self.changes = {}
        self.expected = {}
        self.read_paths = set()
        self.history_read = False
        self.lock = RLock()

    @property
    def read_sources(self):
        # 已有回顾也能先读后改，但读过目标本身不能替代核对下级材料。
        return self.read_paths.intersection(self.files)

    def available(self):
        names = self.files[:self.limits.page_size]
        if self.kind != "daily":
            return names
        _, budget = capacity(self.ctx, self.state, self.limits)
        if budget is None:
            return names
        for index, name in enumerate(names):
            budget -= self.ctx.estimate_tokens(json.dumps(name, ensure_ascii=False) + ", ")
            if budget < 0:
                return names[:index]
        return names

    def history(self, **filters):
        if self.task.get("replay"):
            filters.update(selected=True, start=self.task["start"], end_day=self.task["end_day"])
        return messages(self.ctx, self.state, latest=self.task["latest"], **filters)

    def read(self, name):
        if name not in self.files and name not in self.writable:
            raise PluginError("memory_scope", "不在本次阅读范围", 403)
        doc = self.vault.read(name)
        self.expected.setdefault(name, doc["revision"])
        return self.changes.get(name, doc["text"]), doc["exists"] or name in self.changes

    def check(self, path, text):
        if self.ctx.cancel_requested:
            return {"error": "已请求停止"}
        if not text.strip():
            return {"error": "不能清空整份文稿"}
        if path == RESIDENT and self.ctx.estimate_tokens(text) > self.limits.resident_tokens:
            return {"error": "常驻超出预算，请缩短"}
        self.changes[path] = text
        return {"draft": path, "characters": len(text), "committed": False}

    def tools(self):
        @tool
        def list_files(prefix: str = "", offset: int = 0):
            """按目录前缀列出本次可读文稿，offset 为已看条数。"""
            names = [p for p in self.files if p.startswith(prefix)]
            return {"total": len(names), "paths": names[offset:offset + self.limits.page_size]}

        @tool
        def read_file(path: str, offset: int = 0):
            """按相对路径阅读已有文稿或暂存稿。offset 为字符数。"""
            with self.lock:
                try:
                    text, exists = self.read(path)
                except PluginError as exc:
                    return {"error": str(exc)}
                self.read_paths.add(path)
                return {"path": path, "exists": exists,
                        "length": len(text), "text": text[offset:offset + self.limits.read_chars]}

        @tool
        def search_files(keyword: str):
            """在可读文件原文、日期和路径中查找短摘录。"""
            return self.vault.search(keyword, self.limits.search_results, names=self.files)

        @tool
        def read_history(day: str = ""):
            """按发布顺序读本批日记输入。指定 YYYY-MM-DD 可核对该日已获准的对话。"""
            if self.kind == "daily" and (not day or day == self.task["day"]):
                self.history_read = True
                return self.rows
            try:
                day = date.fromisoformat(day).isoformat()
            except ValueError:
                return {"error": "请指定日期 YYYY-MM-DD"}
            return list(reversed(list(islice(self.history(day=day), self.limits.page_size))))

        @tool
        def search_history(keyword: str):
            """从本伴侣授权期内的已发布对话查找原话，最新优先。"""
            if not keyword.strip():
                return {"error": "请填写关键词"}
            rows = self.history(keyword=keyword)
            return list(islice(rows, self.limits.search_results))

        @tool
        def create_file(path: str, text: str):
            """为本次可写范围内不存在的文件暂存 UTF-8 Markdown。"""
            with self.lock:
                if path not in self.writable:
                    return {"error": "超出本次可写范围"}
                _, exists = self.read(path)
                if exists:
                    return {"error": "文件已存在，请先读再局部编辑"}
                return self.check(path, text)

        @tool
        def edit_file(path: str, old: str, new: str):
            """用唯一的原文片段替换或追加，编辑前先 read_file。"""
            with self.lock:
                if path not in self.writable or (path not in self.read_paths and path not in self.changes):
                    return {"error": "无权编辑或尚未读取"}
                current, _ = self.read(path)
                if not old or current.count(old) != 1 or old == new:
                    return {"error": "请选择唯一且有变化的原文片段"}
                return self.check(path, current.replace(old, new, 1))

        tools = [list_files, read_file, search_files, create_file, edit_file]
        if self.kind in ("daily", "request", "resident"):
            tools.extend([read_history, search_history])
        return tools
