"""单个任务从领取、模型调用到最后一次文件提交。"""

import json

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from harness_host.sdk import PluginError

from . import replay, schedule
from .tools import Work
from .vault import LOCK, Vault


def ready(ctx):
    return ctx.model_use_status("organize")["status"] == "ready"


def outcome(work, output):
    if not output:
        raise PluginError("memory_no_result", "整理器未给出处理结果", 409)
    last = output[-1]
    if isinstance(last, ToolMessage):
        if work.task["auto"]:
            hint = "请调整步数，在整理记录核对后解除暂停，等待自动续做"
        elif work.task.get("source") and not work.task.get("message_id"):
            hint = "聊天委托与主回复共享步骤，可选中原消息后手动整理"
        else:
            hint = "请调整步数，在整理记录核对后解除暂停，再次提交"
        raise PluginError("memory_step_limit", "可用模型步数已用完，未保存。" + hint, 409)
    if last.response_metadata.get("finish_reason") == "length":
        raise PluginError("memory_output_limit", "模型输出被截断，未保存。请检查整理模型的输出上限", 409)
    summary = last.text.strip()
    if summary.startswith("ASK"):
        return {"status": "clarify", "detail": summary[3:].strip()[:240]}, {}
    if not summary or summary.startswith("FAILED"):
        raise PluginError("memory_incomplete", "本次任务未完成，暂存稿没有提交", 409)
    if work.kind == "daily" and not work.history_read:
        raise PluginError("memory_unread", "未读本批对话，保留进度", 409)
    if work.kind in ("weekly", "monthly", "yearly") and not work.read_sources:
        raise PluginError("memory_unread", "未读取下级记录，保留进度", 409)
    if summary.startswith("SKIP"):
        return {"status": "no_change", "detail": summary[4:].strip()[:240]}, {}
    if not work.changes or work.task.get("target") and work.task["target"] not in work.changes:
        raise PluginError("memory_unconfirmed", "没有目标文稿的修改回执，未保存", 409)
    return {"status": "saved", "files": sorted(work.changes),
            "refresh": "REFRESH" in summary.splitlines()}, work.changes


class Organizer:
    def __init__(self, limits, instructions):
        self.limits = limits
        self.instructions = instructions
        self.active = set()

    def next_due(self, ctx, now):
        state = Vault(ctx).state()
        if not state["options"]["enabled"]:
            return None
        due = schedule.due(state, schedule.clock(state, now), self.limits.for_session(state))
        if due and (state.get("replay") or ready(ctx)):
            return due
        return None

    def run(self, ctx):
        return self.execute(ctx, None)

    def execute(self, ctx, source):
        vault = Vault(ctx)
        inline = source is not None
        with LOCK:
            state = vault.state()
            options = state["options"]
            model = ctx.model_use_status("organize")
            if not options["enabled"] or model["status"] != "ready" and not state.get("replay"):
                return {"status": "disabled"}
            limits = self.limits.for_session(state)
            now = schedule.clock(state)
            if inline:
                if not options["delegate"] or state.get("replay"):
                    return {"status": "disabled"}
                prior = state.get("delegation", {})
                if prior.get("message_id") == source["message_id"]:
                    return prior
                task = {"kind": "request", "auto": False, "source": source}
            else:
                due = schedule.due(state, now, limits)
                if due is None or due > now:
                    return {"status": "idle"}
                if state.get("replay"):
                    task = replay.claim(state, model)
                    if not task:
                        vault.save(state)
                        return {"status": "paused"}
                else:
                    if not state.get("queue") and state["checked"] != now.date().isoformat():
                        schedule.discover(ctx, state, now)
                        vault.save(state)
                    task = state.pop("queue", None) or schedule.candidate(state, now, limits)
                if not task:
                    return {"status": "idle"}
            if "latest" not in task:
                task["latest"] = schedule.last_ordinal(ctx)
            if task.get("message_id"):
                row = ctx.history(task["message_id"])[0]
                task["source"] = {"message_id": row["id"], "created_at": row["created_at"],
                                  "role": row["role"], "text": "\n".join(p["content"] for p in row["parts"])}
            stamp = {"kind": task["kind"], "auto": task["auto"], "target": task.get("target"),
                     "job_steps": min(limits.job_steps, model["max_steps"]),
                     "operation": ctx.operation_id, "at": now.isoformat(timespec="seconds")}
            if inline:
                stamp["message_id"] = source["message_id"]
                if prior.get("operation") == ctx.operation_id:
                    # 插话后的新委托与上一次共用操作号。按宿主有序账本切出这一项。
                    stamp["usage_start"] = len(ctx.operation(ctx.operation_id)["usage"])
            key = "delegation" if inline else "running"
            state[key] = {**stamp, "status": "running"}
            vault.save(state)
            self.active.add(ctx.operation_id)

        try:
            return self.process(ctx, vault, state, task, stamp, inline, now, limits)
        except Exception as exc:
            code = getattr(exc, "code", "memory_failed")
            detail = str(exc) if isinstance(exc, PluginError) else "整理未完成，请检查操作记录"
            if code == "context_window_exceeded":
                detail = "输入超出上下文窗口，未保存。请缩短 Prompt、任务技能或调整整理模型"
            elif code == "step_limit":
                detail = "当前回合没有剩余整理步骤，未保存。可在记忆页手动整理"
            result = {**stamp, "status": "failed", "code": code, "detail": detail}
            with LOCK:
                current = vault.state()
                if inline:
                    current["delegation"] = result
                else:
                    if task["auto"] and code == "context_window_exceeded":
                        # 自动任务逐个领取。首步超窗发生在宿主登记调用之前，退回本次预留。
                        operation = ctx.operation(ctx.operation_id)
                        if operation and not operation["usage"]:
                            current["usage"] = state["usage"]
                    current.pop("running", None)
                    current.update(last=result, blocked=not task.get("replay"))
                    if task.get("replay"):
                        current["replay"].update(paused=True, reason=detail)
                vault.save(current)
            if inline:
                return result
            raise
        finally:
            with LOCK:
                self.active.discard(ctx.operation_id)

    def process(self, ctx, vault, snapshot, task, stamp, inline, now, limits):
        kind = task["kind"]
        rows, more = schedule.batch(ctx, snapshot, task, limits) if kind == "daily" else ([], False)
        if rows:
            task.update(end=rows[-1]["ordinal"], more=more)
        work = Work(ctx, vault, limits, snapshot, task, rows)
        empty = (kind == "daily" and not rows or kind in ("weekly", "monthly", "yearly") and not work.files
                 or task.get("replay") and kind == "resident" and not set(work.files) - {"README.md"})
        if empty:
            result, changes = {"status": "no_change", "detail": "该时段没有待处理的材料"}, {}
        else:
            with LOCK:
                current = vault.state()
                self.validate(ctx, current, task, inline)
                schedule.reserve(current, task, now, limits)
                vault.save(current)
            info = {"date": now.date().isoformat(), "kind": kind, "target": task.get("target"),
                    "writable": sorted(work.writable), "resident_token_limit": limits.resident_tokens,
                    "source": task.get("source"), "history_count": len(rows), "more": more,
                    "available": work.available()}
            output = ctx.run_model([SystemMessage(content=self.instructions.compose(kind, snapshot)),
                                    HumanMessage(content=json.dumps(info, ensure_ascii=False))],
                                   use="organize", tools=work.tools(), max_steps=stamp["job_steps"])
            result, changes = outcome(work, output)
        with LOCK:
            state = vault.state()
            self.validate(ctx, state, task, inline)
            result = {**stamp, **result, "more": more}
            if result["status"] != "clarify":
                schedule.completed(state, task, changes, refresh=result.pop("refresh", False))
            if inline:
                state["delegation"] = result
            else:
                state.pop("running", None)
                state.update(last=result, blocked=result["status"] == "clarify" and not task.get("replay"))
                if task.get("replay"):
                    replay.advance(state, task, result, now.date())
            vault.commit(changes, work.expected, state)
        return result

    @staticmethod
    def validate(ctx, state, task, inline):
        options = state["options"]
        if (ctx.cancel_requested or not options["enabled"] or not ctx.companion_name
                or task.get("replay") and state["replay"]["paused"]
                or inline and not options["delegate"] or task["auto"] and not options["automatic"]):
            raise PluginError("operation_cancelled", "任务已停止。已经发出的请求仍可能计费", 409)
