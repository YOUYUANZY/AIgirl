"""按发布序号读取日记原话。预览只保留批次边界，执行时在原时间线上定位。"""

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import json
from typing import NamedTuple

from harness_host.sdk import PluginError

from .settings import Instructions
from .vault import journal


def allowed(state, ordinal):
    return any(low < ordinal and (high is None or ordinal <= high) for low, high in state["ranges"])


def _history(ctx, state, *, latest, after=0, anchor=None):
    """倒序分页。已有批次从批尾消息直接读取，游标不依赖消息时间或序号连续性。"""
    zone = timezone(timedelta(minutes=state["offset"]))
    if anchor:
        page = {"items": ctx.history(anchor), "next_cursor": anchor}
    else:
        page = ctx.history_page(limit=100)
    while True:
        for row in reversed(page["items"]):
            ordinal = row["ordinal"]
            if ordinal <= after:
                return
            if latest is not None and ordinal > latest:
                continue
            if not row["created_at"]:
                yield None
                continue
            text = "\n".join(p["content"] for p in row["parts"] if p.get("content"))
            if text.strip():
                local = datetime.fromisoformat(row["created_at"]).astimezone(zone)
                yield {"id": row["id"], "ordinal": ordinal, "time": local.isoformat(),
                       "role": row["role"], "text": text}
        before = page["next_cursor"]
        if not before or page["items"] and page["items"][0]["ordinal"] == after + 1:
            return
        page = ctx.history_page(before=before, limit=100)


def messages(ctx, state, *, day=None, selected=False, after=0, latest=None, keyword=None,
             start="", end_day="", anchor=None):
    for row in _history(ctx, state, latest=latest, after=after, anchor=anchor):
        if row is None or not selected and not allowed(state, row["ordinal"]):
            continue
        stamp = row["time"][:10]
        if (day and stamp != day) or stamp < start or (end_day and stamp > end_day):
            continue
        if keyword and keyword.casefold() not in row["text"].casefold():
            continue
        yield row


def _pending(state, row):
    # 手动授权包含自动启用之前和关闭期间的空档，不能只看自动进度。
    ordinal, day = row["ordinal"], row["time"][:10]
    return ordinal > state.get("selected_through", {}).get(day, 0) and (
        ordinal > state["through"].get(day, 0) or not allowed(state, ordinal))


def capacity(ctx, state, limits):
    """返回已知上限下原话和目录各自可用的 Token，未知时不推断模型容量。"""
    model = ctx.model_use_status("organize")["limits"]
    window = model["context_window_tokens"]
    if window is not None:
        window -= model["max_output_tokens"] or 0
    known = [v for v in (window, model["input_token_budget"]) if v is not None]
    if not known:
        return None, None
    prompt = Instructions().compose("daily", state)
    remaining = min(known) - ctx.estimate_tokens(prompt) - limits.batch_reserve_tokens
    # 回放时文库会增长，固定目录额度让后续批次仍能按原边界读回。
    directory = min(limits.batch_reserve_tokens, max(0, remaining // 8))
    return remaining - directory, directory


class Entry(NamedTuple):
    id: str
    ordinal: int
    tokens: int


def _entry(ctx, row):
    # read_history 的工具结果是 UTF-8 JSON，包含标识、序号、时间和角色。
    tokens = ctx.estimate_tokens(json.dumps(row, ensure_ascii=False))
    return Entry(row["id"], row["ordinal"], tokens)


def _batches(ctx, entries, limit, window):
    """逐条累计，超出偏好值的单条原话可独占一批。已知模型容量始终生效。"""
    base = ctx.estimate_tokens("[") + ctx.estimate_tokens("]")
    separator = ctx.estimate_tokens(", ")
    group, size = [], base
    for entry in entries:
        total = size + (separator if group else 0) + entry.tokens
        if group and (total > limit or window is not None and total > window):
            yield group
            group, total = [], base + entry.tokens
        if window is not None and total > window:
            raise PluginError("memory_message_too_large",
                              f"发布序号 {entry.ordinal} 的原话连同指令和预留空间超过整理模型容量。请缩短指令或换用更大窗口的模型",
                              422)
        group.append(entry)
        size = total
    if group:
        yield group


def plan(ctx, state, latest, start, end, limits, *, rebuild):
    """一次扫描，暂存每条的定位和大小。先按本地日期，再按发布序号分批。"""
    days = defaultdict(list)
    undated = 0
    for row in _history(ctx, state, latest=latest):
        if row is None:
            undated += 1
            continue
        day = row["time"][:10]
        if day >= start and (not end or day <= end) and (rebuild or _pending(state, row)):
            days[day].append(_entry(ctx, row))
    window, _ = capacity(ctx, state, limits)
    tasks = []
    for day in sorted(days):
        entries = days[day]
        target = journal("daily", date.fromisoformat(day))
        for group in _batches(ctx, reversed(entries), limits.batch_tokens, window):
            tasks.append({"kind": "daily", "day": day, "target": target, "auto": False,
                          "latest": latest, "start": start, "end_day": end, "replay": True,
                          "anchor": group[-1].id, "first": group[0].ordinal, "count": len(group),
                          "more": group[-1] != entries[0], "rebuild": rebuild})
    return tasks, undated


def batch(ctx, state, task, limits):
    day, auto = task["day"], task["auto"]
    planned = "anchor" in task
    progress = state["through"] if auto else state.get("selected_through", {})
    after = task["first"] - 1 if planned else progress.get(day, 0)
    if auto:
        after = max(after, state["ranges"][0][0])
    rows = [row for row in messages(ctx, state, day=day, selected=not auto, after=after,
                                    latest=task["latest"], anchor=task.get("anchor"))
            if auto or task.get("rebuild") or _pending(state, row)]
    rows.reverse()
    if planned:
        if (len(rows) != task["count"] or rows[0]["ordinal"] != task["first"]
                or rows[-1]["id"] != task["anchor"]):
            raise PluginError("memory_history_changed", "本批聊天与预览不符，请结束任务并重新预览", 409)
        return rows, task["more"]
    if not rows:
        return [], False
    window, _ = capacity(ctx, state, limits)
    entries = (_entry(ctx, row) for row in rows)
    count = len(next(_batches(ctx, entries, limits.batch_tokens, window)))
    return rows[:count], count < len(rows)
