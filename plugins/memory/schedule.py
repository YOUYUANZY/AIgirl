"""本地日历、时间线范围和每日自动调用额度。调度器只需要知道下次到期时刻。"""

from datetime import date, datetime, time, timedelta, timezone

from .history import batch, messages
from .vault import CURRENT, RESIDENT, journal, period

DAY = timedelta(days=1)


def clock(state, now=None):
    zone = timezone(timedelta(minutes=state["offset"]))
    return now.astimezone(zone) if now else datetime.now(zone)


def last_ordinal(ctx):
    rows = ctx.history_page(limit=1)["items"]
    return rows[-1]["ordinal"] if rows else 0


def discover(ctx, state, now):
    """每天扫描一次新增的已结束日期，不补空白日。"""
    days = set(state["pending"])
    cutoff = now.date().isoformat()
    scanned = state.get("scanned", state["ranges"][0][0])
    for row in messages(ctx, state, after=scanned, latest=last_ordinal(ctx)):
        day = row["time"][:10]
        if day >= cutoff:
            continue
        if row["ordinal"] > state["through"].get(day, 0):
            days.add(journal("daily", date.fromisoformat(day)))
        scanned = max(scanned, row["ordinal"])
    state.update(checked=cutoff, scanned=scanned, pending=sorted(days))


def account(state, now):
    usage = state["usage"]
    if usage.get("day") != now.date().isoformat():
        return {"day": now.date().isoformat(), "jobs": 0, "slots": []}
    return usage


def window(state, now, limits):
    slots = limits.resident_hours[:state["options"]["frequency"]]
    return max((hour for hour in slots if hour <= now.hour), default=None)


def due(state, now, limits):
    if not state["options"]["enabled"] or state.get("running") or state.get("blocked"):
        return None
    if replay := state.get("replay"):
        return None if replay.get("paused") else now
    if state.get("queue"):
        return now
    if not state["options"]["automatic"]:
        return None
    today = now.date()
    start = datetime.combine(today, time(limits.diary_hour), now.tzinfo)
    used = account(state, now)
    if used["jobs"] >= limits.daily_jobs:
        return start + DAY
    if now < start:
        return start
    if state["checked"] != today.isoformat() or candidate(state, now, limits):
        return now
    if state["dirty"]:
        for hour in limits.resident_hours[:state["options"]["frequency"]]:
            if hour > now.hour:
                return start.replace(hour=hour)
    return start + DAY


def candidate(state, now, limits):
    eligible = []
    for name in state["pending"]:
        kind, begin, end = period(name)
        if end < now.date():
            rank = ("daily", "weekly", "monthly", "yearly").index(kind)
            eligible.append((end, rank, name, kind, begin.isoformat()))
    if eligible:
        _, _, name, kind, day = min(eligible)
        return {"kind": kind, "day": day, "target": name, "auto": True}
    slot = window(state, now, limits)
    if state["dirty"] and slot is not None and slot not in account(state, now)["slots"]:
        return {"kind": "resident", "target": RESIDENT, "auto": True}
    return None


def reserve(state, task, now, limits):
    if task["auto"]:
        usage = account(state, now)
        usage["jobs"] += 1
        if task["kind"] == "resident":
            usage["slots"].append(window(state, now, limits))
        state["usage"] = usage


def completed(state, task, changes, *, refresh=False):
    """成功或实际跳过后推进。旧日期的认识变化不回写历史回顾。"""
    kind, target = task["kind"], task.get("target")
    pending = set(state["pending"])
    if kind == "daily":
        day = task["day"]
        if task.get("end"):
            state["through"][day] = max(task["end"], state["through"].get(day, 0))
            if not task["auto"]:
                state.setdefault("selected_through", {})[day] = task["end"]
        if task.get("more"):
            if task["auto"]:
                pending.add(target)
        else:
            pending.discard(target)
    elif kind in ("weekly", "monthly", "yearly"):
        pending.discard(target)
        if target not in state["completed"]:
            state["completed"].append(target)
    if task.get("replay"):
        # 历史任务已按预览选择独立安排上级回顾和常驻。
        state["pending"] = sorted(pending)
        if kind == "resident":
            state["dirty"] = False
        return
    for name in changes:
        if name in CURRENT or name == RESIDENT:
            continue
        source, first, _ = period(name)
        levels = {"daily": ("weekly", "monthly"), "monthly": ("yearly",)}
        for level in levels.get(source, ()):
            next_name = journal(level, first)
            if next_name not in state["completed"]:
                pending.add(next_name)
    state["pending"] = sorted(pending)
    if kind == "resident" or (kind == "manual" and RESIDENT in changes):
        state["dirty"] = False
    elif refresh or (any(name in CURRENT for name in changes) and RESIDENT not in changes):
        state["dirty"] = True
