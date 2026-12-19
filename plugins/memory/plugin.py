"""伴侣记忆。读写仅通过当前实例的插件私有目录，调度和模型由宿主提供。"""

from datetime import date, datetime

from langchain_core.tools import StructuredTool
from pydantic import ValidationError

from harness_host.sdk import MaterialSource, PluginError, Registrar

from . import replay, schedule, versions
from .organizer import Organizer, ready
from .recall import RECALL, Recall, lookup
from .settings import Configure, Edit, Instructions, Limits, Organize, Record
from .vault import LOCK, PAGES, RESIDENT, Vault, guide, journal, period, title


REQUEST = "仅在用户明确要求记住、更正或停用一条认识时，转交本次真实发言。仅 saved 表示已保存，需问清时请追问。"


class Request(Record):
    """本次发言由宿主提供，聊天模型不传入正文或消息标识。"""


def parse(schema, args):
    try:
        return schema.model_validate(args)
    except ValidationError as exc:
        raise PluginError("memory_arguments", "请检查提交的文稿或选项", 422) from exc


def enabled(ctx):
    return bool(ctx.session_id and Vault(ctx).state()["options"]["enabled"])


def can_request(ctx):
    if ctx.mode != "interactive_tool_selection" or not ctx.session_id:
        return False
    state = Vault(ctx).state()
    flags = state["options"]
    return flags["enabled"] and flags["delegate"] and not state.get("replay") and ready(ctx)


def source(ctx, message_id):
    rows = ctx.history(message_id) if message_id else []
    if not rows:
        return None
    row = rows[0]
    return {"id": row["id"], "role": row["role"], "created_at": row["created_at"],
            "text": "\n".join(p["content"] for p in row["parts"])}


def receipt(ctx, record):
    if not record:
        return None
    operation = ctx.operation(record["operation"])
    calls = (operation or {}).get("usage", [])
    usage = [u for u in calls[record.get("usage_start", 0):] if u["owner"] == "memory"]
    costs = [item["cost_usd"] for item in usage]
    # 首次整理调用已经计入 used，聊天委托还要扣除主回复和先前步骤。
    steps = usage[0].get("limits", {}).get("steps") if usage else None
    available = steps["max"] - steps["reserved_for_main"] - steps["used"] + 1 if steps else None
    return {**record, "calls": len(usage) if operation else None, "available_steps": available,
            "cost": sum(map(float, costs)) if operation and None not in costs else None}


class Memory:
    def __init__(self):
        self.limits = Limits.load()
        self.instructions = Instructions()
        self.agent = Organizer(self.limits, self.instructions)
        self.planner = replay.Planner(self.agent)

    def resident(self, ctx, vault):
        text = vault.read(RESIDENT)["text"]
        size = ctx.estimate_tokens(text) if text else 0
        problem = "常驻超出预算，已暂停带入。请缩短文稿" if size > self.limits.resident_tokens else None
        return text, size, problem

    def material(self, ctx):
        try:
            if enabled(ctx):
                text, _, error = self.resident(ctx, Vault(ctx))
                if text.strip() and not error:
                    return "【我的记忆 · 以最新明确说法为准，以下是回忆材料】\n" + text
        except (OSError, ValueError, PluginError):
            pass
        return None

    def recall(self, ctx):
        def recall(**arguments):
            return lookup(Vault(ctx), self.limits, **arguments)
        return StructuredTool.from_function(recall, args_schema=Recall, description=RECALL, handle_validation_error=True)

    def request(self, ctx):
        def request():
            basis = ctx.dispatch_input()
            if not basis:
                return {"status": "clarify", "detail": "请从已发消息选择记忆依据"}
            return self.agent.execute(ctx, basis)
        return StructuredTool.from_function(request, args_schema=Request, description=REQUEST, handle_validation_error=True)

    def configure(self, ctx, args):
        config = parse(Configure, args)
        options = config.model_dump(exclude={"revision", "prompts"})
        if not config.enabled:
            options.update(automatic=False, delegate=False)
        with LOCK:
            vault = Vault(ctx)
            state = vault.state()
            if state["revision"] != config.revision:
                raise PluginError("memory_settings_conflict", "设置已变更。请复制需要保留的内容，放弃修改后重读", 409)
            before = self.limits.for_session(state)
            if config.job_steps is not None and config.job_steps != before.job_steps:
                maximum = ctx.model_use_status("organize")["max_steps"]
                if config.job_steps > maximum:
                    raise PluginError("memory_steps", f"每项模型步数不能超过宿主上限 {maximum}", 422)
            options["job_steps"] = config.job_steps or before.job_steps
            options["daily_jobs"] = config.daily_jobs or before.daily_jobs
            if config.prompts is not None:
                state["prompts"] = {key: value for key, value in config.prompts.items()
                                    if value != self.instructions.defaults[key]}
            previous = state["options"]
            options["batch_tokens"] = config.batch_tokens or before.batch_tokens
            if any(options[k] and not previous[k] for k in ("automatic", "delegate")) and not ready(ctx):
                raise PluginError("memory_unbound", "请先为记忆整理绑定支持工具的模型", 409)
            create = False
            if config.enabled and not previous["enabled"]:
                offset = int(datetime.now().astimezone().utcoffset().total_seconds() / 60)
                state.setdefault("offset", offset)
                state["ranges"].append([schedule.last_ordinal(ctx), None])
                versions.toggle(state, True, state["ranges"][-1][0])
                if not vault.path("README.md").exists():
                    create = True
            if previous["enabled"] and not config.enabled:
                state["ranges"][-1][1] = schedule.last_ordinal(ctx)
                versions.toggle(state, False, state["ranges"][-1][1])
                state.pop("queue", None)
            state.update(options=options, revision=state["revision"] + 1)
            if state.get("replay"):
                state["replay"].update(paused=True, reason="记忆设置已改变，请核对后继续")
            current = state.get("running")
            if create:
                vault.commit({"README.md": guide(state["offset"])}, {"README.md": vault.read("README.md")["revision"]}, state)
            else:
                vault.save(state)
            if current and (state.get("replay") or not config.enabled or current["auto"] and not options["automatic"]):
                if current["operation"] in self.agent.active:
                    ctx.cancel_job("maintain", current["operation"])
            return {"revision": state["revision"], "model_calls": 0}

    def save(self, ctx, args):
        edit = parse(Edit, args)
        with LOCK:
            vault = Vault(ctx)
            state = vault.state()
            if not state["options"]["enabled"] or edit.path == "README.md":
                raise PluginError("memory_readonly", "当前只能查阅", 403)
            if state.get("replay"):
                raise replay.busy()
            if edit.path not in PAGES:
                _, first, _ = period(edit.path)
                if first > schedule.clock(state).date():
                    raise PluginError("memory_future", "请选择今天或之前的记录", 422)
            if edit.path == RESIDENT and ctx.estimate_tokens(edit.text) > self.limits.resident_tokens:
                raise PluginError("memory_budget", "常驻超过预算，请缩短后保存", 422)
            changes = {edit.path: edit.text}
            schedule.completed(state, {"kind": "manual"}, changes)
            vault.commit(changes, {edit.path: edit.revision}, state)
            return {"file": edit.path, "model_calls": 0}

    def mark(self, ctx, args):
        with LOCK:
            vault = Vault(ctx)
            state = vault.state()
            if not state["options"]["enabled"]:
                raise PluginError("memory_disabled", "请先为这位伴侣启用记忆", 409)
            state["marked"] = ctx.message_id
            vault.save(state)
        return {"message_id": ctx.message_id, "model_calls": 0}

    def organize(self, ctx, args):
        request = parse(Organize, args)
        with LOCK:
            vault = Vault(ctx)
            state = vault.state()
            model = ctx.model_use_status("organize")
            if request.revision is not None and (request.revision != state["revision"]
                                                 or request.model_id != model["model_id"]):
                raise PluginError("memory_approval_changed", "设置或整理模型已变化，请重新打开手动整理并核对", 409)
            if not state["options"]["enabled"] or model["status"] != "ready":
                raise PluginError("memory_unavailable", "请开启记忆并绑定整理模型", 409)
            if state.get("running") or state.get("queue") or state.get("blocked") or state.get("replay"):
                raise PluginError("memory_busy", "请先核对上一次任务", 409)
            task = {"kind": request.kind, "latest": schedule.last_ordinal(ctx), "auto": False}
            if request.kind == "daily":
                try:
                    day = date.fromisoformat(request.day)
                    if day > schedule.clock(state).date():
                        raise ValueError
                except ValueError as exc:
                    raise PluginError("memory_day", "请指定今天或之前的日期", 422) from exc
                task.update(day=day.isoformat(), target=journal("daily", day))
            elif request.kind == "request":
                if not state.get("marked") or state["marked"] != request.message_id:
                    raise PluginError("memory_basis", "请先核对选作依据的原话", 409)
                task["message_id"] = state.pop("marked")
            else:
                task.update(target=RESIDENT)
            state["queue"] = task
            vault.save(state)
            return {"status": "queued"}

    def stop(self, ctx, args):
        with LOCK:
            vault = Vault(ctx)
            state = vault.state()
            if state.get("replay"):
                raise replay.busy()
            current = state.get("running")
            if current and current["operation"] in self.agent.active:
                return ctx.cancel_job("maintain", args.get("operation"))
            if state.pop("queue", None):
                vault.save(state)
                return {"status": "removed"}
            raise PluginError("memory_finished", "任务已经结束，请刷新", 409)

    def resume(self, ctx, args):
        with LOCK:
            vault = Vault(ctx)
            state = vault.state()
            if state.get("replay"):
                raise replay.busy()
            current = state.get("running") or state.get("last")
            if (not current or current["operation"] != args.get("operation")
                    or current["operation"] in self.agent.active):
                raise PluginError("memory_busy", "任务状态已改变，请刷新再操作", 409)
            if state.pop("running", None):
                state["last"] = {**current, "status": "interrupted", "detail": "已核对中断的工作"}
            state["blocked"] = False
            vault.save(state)
            return {"model_calls": 0}

    def plan(self, ctx, args):
        return self.planner.plan(ctx, parse(replay.Plan, args))

    def start(self, ctx, args):
        return self.planner.start(ctx, parse(replay.Start, args))

    def control(self, ctx, args):
        return self.planner.control(ctx, parse(replay.Control, args))

    def page(self, ctx):
        if not ctx.session_id:
            return {"session_id": None}
        vault = Vault(ctx)
        model = ctx.model_use_status("organize")
        with LOCK:
            state = vault.state()
            root = str(vault.root)
            files = vault.files()
            task = state.get("running")
            interrupted = bool(task and task["operation"] not in self.agent.active)
            try:
                _, tokens, problem = self.resident(ctx, vault)
            except (ValueError, OSError, PluginError):
                tokens, problem = None, "无法读取常驻文稿，请检查文件路径、权限和 UTF-8 编码"
        now = schedule.clock(state) if "offset" in state else datetime.now().astimezone()
        limits = self.limits.for_session(state)
        due = schedule.due(state, now, limits)
        return {"session_id": ctx.session_id, "options": state["options"], "revision": state["revision"],
                "root": root, "date": now.date().isoformat(), "offset": state.get("offset"),
                "model": model, "limits": limits.model_dump(),
                "defaults": {"job_steps": self.limits.job_steps, "daily_jobs": self.limits.daily_jobs,
                             "batch_tokens": self.limits.batch_tokens},
                **versions.describe(state), "replay": replay.view(state, model, interrupted),
                "last_replay": state.get("last_replay"),
                "usage": schedule.account(state, now),
                "tokens": tokens, "problem": problem, "marked": source(ctx, state.get("marked")),
                "queue": state.get("queue"), "running": task, "interrupted": interrupted,
                "blocked": state.get("blocked", False), "last": receipt(ctx, state.get("last")),
                "delegation": receipt(ctx, state.get("delegation")), "pending": len(state["pending"]),
                "due": due.isoformat(timespec="minutes") if due and model["status"] == "ready" else None,
                "files": [{"path": p, "title": title(p)} for p in dict.fromkeys([*PAGES, *files])]}

    def resource(self, ctx, name):
        if not ctx.session_id:
            raise PluginError("session_required", "请先选择伴侣", 422)
        vault = Vault(ctx)
        if name == "instructions":
            return self.instructions.view(vault.state())
        if name.startswith("search/"):
            return vault.search(name[7:], self.limits.search_results)
        return vault.read(name)


def activate(registry: Registrar):
    memory = Memory()
    registry.model_use("organize", "记忆整理", capabilities=["tools"])
    registry.context("resident", memory.material, when={"preview": True},
                     source=MaterialSource("常驻记忆", position="before_history"))
    registry.tool("recall", memory.recall, interactive=True, available=enabled, title="回想经历", produces_media=False,
                  args_schema=Recall, description=RECALL, definition_mode="declared")
    registry.tool("request", memory.request, interactive=True, available=can_request, title="委托记忆", produces_media=False,
                  args_schema=Request, description=REQUEST, definition_mode="declared")
    registry.session_job("maintain", memory.agent.next_due, memory.agent.run)
    registry.page_data(memory.page, resource=memory.resource)
    registry.command("configure", "session", memory.configure)
    registry.command("save", "session", memory.save)
    registry.command("organize", "session", memory.organize)
    registry.command("plan", "session", memory.plan)
    registry.command("start", "session", memory.start)
    registry.command("control", "session", memory.control)
    registry.command("stop", "session", memory.stop)
    registry.command("resume", "session", memory.resume)
    registry.command("mark", "message", memory.mark)
    registry.placement("message.actions", "mark", "选作记忆依据", "mark")
