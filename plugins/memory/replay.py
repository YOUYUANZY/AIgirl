"""历史整理的范围、预览确认与持久化进度。一次宿主作业只领取其中一项。"""

from datetime import date
from hashlib import sha256
import json
from typing import Literal
from uuid import uuid4

from harness_host.sdk import PluginError

from . import history, schedule, versions
from .settings import Record
from .vault import LOCK, RESIDENT, Vault, journal, period


class Plan(Record):
    action: Literal["reset", "restore", "fill", "rebuild", "continue"]
    start: str = ""
    end: str = ""
    repeat: bool = False
    weekly: bool = True
    monthly: bool = True
    yearly: bool = True
    resident: bool = True


class Ticket(Record):
    token: str


class Start(Record):
    confirmation: Ticket


class Control(Record):
    id: str
    action: Literal["pause", "continue", "finish"]
    revision: int
    model_id: str | None
    confirmation: Ticket | None = None


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def policy(state, model):
    return fingerprint([state["revision"], model])


def changed():
    return PluginError("memory_approval_changed", "文库、设置或模型已变化，请重新预览", 409)


def busy():
    return PluginError("memory_busy", "请先结束或核对当前整理任务", 409)


def active(state, agent):
    return state.get("running", {}).get("operation") in agent.active


def available(state, agent):
    if not state["options"]["enabled"]:
        raise PluginError("memory_disabled", "请先为这位伴侣启用记忆", 409)
    if (state.get("queue") or state.get("running") or state.get("replay") or state.get("blocked")
            or state.get("delegation", {}).get("operation") in agent.active):
        raise busy()


def selected(ctx, state, request):
    if request.repeat:
        previous = state.get("last_replay")
        if request.action != "rebuild" or not previous:
            raise PluginError("memory_range", "还没有可复用的整理范围", 409)
        return {key: previous[key] for key in ("start", "end_day", "latest")}
    if request.start or request.end:
        try:
            start, end = date.fromisoformat(request.start), date.fromisoformat(request.end)
            if not start <= end <= schedule.clock(state).date():
                raise ValueError
        except ValueError as exc:
            raise PluginError("memory_range", "请选择完整的起止日期，结束日期最晚为今天", 422) from exc
        return {"start": start.isoformat(), "end_day": end.isoformat(), "latest": schedule.last_ordinal(ctx)}
    return {"start": "", "end_day": "", "latest": schedule.last_ordinal(ctx)}


def reviews(tasks, request):
    days = sorted({date.fromisoformat(task["day"]) for task in tasks})
    for kind in ("weekly", "monthly", "yearly"):
        if getattr(request, kind):
            for target in dict.fromkeys(journal(kind, day) for day in days):
                yield {"kind": kind, "target": target, "auto": False}
    if days and request.resident:
        yield {"kind": "resident", "target": RESIDENT, "auto": False}


def prepare(ctx, state, request, limits):
    selection = selected(ctx, state, request)
    batches, undated = history.plan(ctx, state, selection["latest"], selection["start"],
                                   selection["end_day"], limits, rebuild=request.action == "rebuild")
    items = batches + list(reviews(batches, request))
    return {**selection, "id": uuid4().hex, "action": request.action, "paused": False,
            "done": 0, "total": len(items), "items": items, "undated": undated,
            "messages": sum(batch["count"] for batch in batches), "batches": len(batches),
            "first_day": batches[0]["day"] if batches else "",
            "last_day": batches[-1]["day"] if batches else ""}


def public(job):
    return {k: v for k, v in job.items() if k not in ("items", "policy")}


def view(state, model, interrupted):
    job = state.get("replay")
    if not job:
        return None
    paused = interrupted or job["paused"] or job["policy"] != policy(state, model)
    item = job["items"][job["done"]]
    return {**public(job), "paused": paused, "target": item["target"], "kind": item["kind"]}


def claim(state, model):
    job = state["replay"]
    if job["policy"] != policy(state, model):
        job.update(paused=True, reason="记忆设置或整理模型已改变，请重新核对")
        return None
    return {**job["items"][job["done"]], "replay": job["id"], "latest": job["latest"],
            "start": job["start"], "end_day": job["end_day"]}


def finish(state, status):
    job = state.pop("replay")
    state["last_replay"] = {**public(job), "status": status, "paused": False}
    state["blocked"] = False


def advance(state, task, result, today):
    job = state["replay"]
    if result["status"] == "clarify":
        job.update(paused=True, reason=result["detail"] or "需要确认")
        return
    if task["kind"] in ("weekly", "monthly", "yearly"):
        target = task["target"]
        # 手动生成的本期回顾在周期结束时仍可更新。
        if period(target)[2] >= today:
            state["completed"] = [name for name in state["completed"] if name != target]
            if target not in state["pending"]:
                state["pending"].append(target)
    job["done"] += 1
    if job["done"] == job["total"]:
        finish(state, "completed")


def reviewable(state, agent):
    job = state.get("replay")
    if not job or active(state, agent):
        raise busy()
    return job


def needs_review(state, model):
    job = state["replay"]
    return job["paused"] or state.get("running") or job["policy"] != policy(state, model)


class Planner:
    """每位伴侣仅保留最新的待确认计划。预览不写磁盘，确认后才可调度。"""

    def __init__(self, agent):
        self.agent = agent
        self.previews = {}

    def plan(self, ctx, request):
        state = Vault(ctx).state()
        action = request.action
        model = ctx.model_use_status("organize")
        limits = self.agent.limits.for_session(state)
        job = None
        if action == "continue":
            job = reviewable(state, self.agent)
            if not needs_review(state, model):
                raise busy()
            if not state["options"]["enabled"]:
                raise PluginError("memory_disabled", "请重新启用记忆", 409)
            # 如果改了预算或模型，仅将尚未提交的日记重新分批。
            if job["policy"] != policy(state, model) and job["done"] < job["batches"]:
                batches, _ = history.plan(ctx, state, job["latest"], job["start"], job["end_day"],
                                          limits, rebuild=False)
                job = dict(job, items=job["items"][:job["done"]] + batches + job["items"][job["batches"]:],
                           batches=job["done"] + len(batches))
                job["total"] = len(job["items"])
        else:
            available(state, self.agent)
            if action == "restore" and not state.get("backup"):
                raise PluginError("memory_no_backup", "没有可以恢复的上版", 409)
            if action in ("fill", "rebuild"):
                job = prepare(ctx, state, request, limits)
        if job and model["status"] != "ready":
            raise PluginError("memory_unavailable", "请先绑定可用的记忆整理模型", 409)
        steps = min(limits.job_steps, model["max_steps"])
        info = public(job) if job else {"total": 0, "done": 0, "messages": 0, "batches": 0, "undated": 0}
        count = info["total"] - info["done"]
        token = uuid4().hex
        with LOCK:
            self.previews[ctx.session_id] = (token, action, fingerprint([state, model]), job)
        return {**info, **versions.describe(state), "action": action, "confirmation": {"token": token},
                "model": model, "job_steps": steps, "max_calls": count * steps, "model_calls": 0,
                "levels": {kind: sum(task["kind"] == kind for task in job["items"][job["done"]:])
                           for kind in ("daily", "weekly", "monthly", "yearly", "resident")} if job else {}}

    def confirmed(self, ctx, state, model, ticket):
        saved = self.previews.get(ctx.session_id)
        if not saved or saved[0] != ticket.token or saved[2] != fingerprint([state, model]):
            raise changed()
        self.previews.pop(ctx.session_id)
        return saved[1], saved[3]

    def start(self, ctx, request):
        with LOCK:
            vault = Vault(ctx)
            state = vault.state()
            model = ctx.model_use_status("organize")
            action, job = self.confirmed(ctx, state, model, request.confirmation)
            available(state, self.agent)
            if job and not job["total"]:
                raise PluginError("memory_empty", "所选范围没有待整理的原话，文库保持原样", 409)
            if job:
                state.update(replay=job, blocked=False)
            warning = None
            if action in ("reset", "restore", "rebuild"):
                if job:
                    # 原子切换文库时 revision 与任务一并生效。
                    job["policy"] = policy({"revision": state["revision"] + 1}, model)
                warning = versions.rotate(vault, state, schedule.last_ordinal(ctx), restore=action == "restore")
            else:
                job["policy"] = policy(state, model)
                vault.save(state)
            return {"status": "queued" if job else action, "warning": warning, "model_calls": 0}

    def control(self, ctx, request):
        with LOCK:
            vault = Vault(ctx)
            state = vault.state()
            job = state.get("replay")
            if not job or job["id"] != request.id:
                raise changed()
            if request.action == "pause":
                job.update(paused=True, reason="已暂停")
                vault.save(state)
                if active(state, self.agent):
                    ctx.cancel_job("maintain", state["running"]["operation"])
                return {"status": "paused"}
            reviewable(state, self.agent)
            model = ctx.model_use_status("organize")
            if not needs_review(state, model):
                raise busy()
            if request.action == "continue":
                if not state["options"]["enabled"] or model["status"] != "ready":
                    raise PluginError("memory_unavailable", "请启用记忆并检查模型", 409)
                if state["revision"] != request.revision or model["model_id"] != request.model_id:
                    raise changed()
                if request.confirmation:
                    action, job = self.confirmed(ctx, state, model, request.confirmation)
                    if action != "continue" or job["id"] != request.id:
                        raise changed()
                elif job["policy"] != policy(state, model):
                    raise changed()
                job.pop("reason", None)
                job.update(paused=False, policy=policy(state, model))
                state.update(replay=job, blocked=False)
            else:
                finish(state, "stopped")
            if current := state.pop("running", None):
                state["last"] = {**current, "status": "interrupted", "detail": "已核对中断的工作"}
            vault.save(state)
            return {"status": "queued" if request.action == "continue" else "stopped", "model_calls": 0}
