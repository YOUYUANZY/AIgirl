"""宿主后台即时回复和逐泡发送工具。"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from threading import Condition, Thread
from time import monotonic
from uuid import uuid4
import regex

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr, ValidationError, model_validator

from harness import Metering, ModelStepLimitError, PartDraft
from harness.executor import StepDecision, TurnBoundaries

from .errors import HostError
from .context_window import AmbiguousQuote, QuoteTarget
from . import image_inputs
from .models import PUBLIC_HISTORY_PREFIX
from .prompt_files import DELIVERY
from .prompt_tags import block
from .visual_inputs import READ_IMAGE
from .reply_store import ReplyStore
from .sdk import Context, ImageCandidate, MEDIA_TYPES
from .store import encode
from .tool_calls import terminating_receipt
from .turn_policy import effective_generation, reply_delivery, resolve_policy
from .turns import MAIN_STEP_RESERVE, prepare_turn, turn_execution, uses_public_history


SEND_TEXT_FORMAT = '单独调用 send_text。发一条用 {"text":"到家了。"}，一次发多条用 {"messages":["到家了。","你呢？"]}。'


def delivery_notice(text: str) -> SystemMessage:
    return SystemMessage(content=block("delivery", text))


class SendText(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: StrictStr = Field(default_factory=str, description="单条正文，换行只分段。")
    messages: list[StrictStr] = Field(default_factory=list, min_length=1,
                                      description="按顺序发送，每项一个独立气泡。与 text 二选一。")
    finish: StrictBool = True

    @model_validator(mode="after")
    def validate_body(self):
        if len(self.model_fields_set & {"text", "messages"}) != 1:
            raise ValueError("请在 text 和 messages 中选一项")
        if self.text.strip():
            return self
        if self.messages and all(text.strip() for text in self.messages):
            return self
        raise ValueError("每条文字都须有内容")


def model_receipt(receipt, name, arguments):
    if name == "send_text" and arguments.get("text") == receipt["content"]:
        return {key: value for key, value in receipt.items() if key != "content"}
    return receipt


class QuotedSendText(SendText):
    reply_to: StrictStr | None = Field(default=None, description=(
        "分条时仅首条带引用。current 指当前输入，text:原文片段 须本步唯一，歧义按提示选 pick:组:序号。"
        "id:标识 可引用本轮发送回执中的任一消息。"
    ))


class SendMedia(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: StrictStr
    finish: StrictBool = True


def native_send():
    raise RuntimeError("即时发送需要宿主登记的工具调用")


SEND_TOOLS = {
    "send_text": StructuredTool(
        name="send_text", args_schema=SendText, func=native_send, metadata={"title": "发送文字"},
        description=(SEND_TEXT_FORMAT + "对方接话即停发余下消息。默认结束本轮，继续时设 finish=false。"
                     "工具调用附带的正文只记日志。"),
    ),
    "send_media": StructuredTool(
        name="send_media", args_schema=SendMedia, func=native_send, metadata={"title": "发送媒体"},
        description="单独调用，立即发送一张图或一段语音。ref 取自本轮媒体回执，只能发一次。"
                    "默认结束本轮，想继续则填 finish=false 并等回执。",
    ),
}


def native_send_tools(quote_enabled):
    tools = {**SEND_TOOLS, READ_IMAGE.name: READ_IMAGE}
    if quote_enabled:
        tools["send_text"] = tools["send_text"].model_copy(update={"args_schema": QuotedSendText})
    return tools


@dataclass(frozen=True)
class ReplyConfiguration:
    snapshot: object
    role_id: str
    role: object
    model_id: str
    model: object
    use_id: str | None
    active: dict
    policy: object
    generation: dict | None
    preference_revision: int
    prompt_view: dict | None
    tool_snapshot: tuple
    trigger: str = "normal"


def interactive_capability(model_id, spec):
    reason = None if spec.available and "tools" in spec.capabilities else (
        "tool_capability_required" if spec.available else "model_configuration")
    return {"available": reason is None, "model_id": model_id, "reason": reason}


class ExecutionSlot:
    """宿主串行执行实际工作；已就绪的操作按截止时刻和登记顺序进入。"""

    def __init__(self):
        self.changed = Condition()
        self.waiting = {}
        self.busy = False

    def acquire_when(self, deadline):
        ticket = object()
        with self.changed:
            self.waiting[ticket] = deadline
            try:
                while True:
                    remaining = deadline() - monotonic()
                    if remaining <= 0 and not self.busy and ticket is min(
                            self.waiting, key=lambda item: self.waiting[item]()):
                        self.busy = True
                        return
                    self.changed.wait(remaining if remaining > 0 and not self.busy else None)
            finally:
                del self.waiting[ticket]

    def release(self):
        with self.changed:
            self.busy = False
            self.changed.notify_all()

    def __enter__(self):
        ready = monotonic()
        self.acquire_when(lambda: ready)

    def __exit__(self, *_):
        self.release()


class ReplyPacing:
    """只在计时期间交还执行位，回复自己的工具回执、媒体与执行栈继续保留。"""

    def __init__(self, host):
        self.settings = host.pacing.current
        self.slot = host._operation_lock
        self.changed = self.slot.changed
        self.input_due = 0.
        self.latest = None
        self.last_bubble_at = 0.
        self.sent_for = None
        self.cancelled = False

    def accepted(self, ordinal):
        self.latest = ordinal
        self.input_due = monotonic() + self.settings.input_wait_ms / 1000
        self.changed.notify_all()

    def next_request(self):
        if self.cancelled:
            return 0.
        if self.sent_for is not None and self.sent_for == self.latest:
            return self.last_bubble_at + self.settings.continue_wait_ms / 1000
        return self.input_due

    def when_ready(self, deadline, action):
        with self.changed:
            if not self.cancelled and deadline() > monotonic():
                self.slot.release()
                self.slot.acquire_when(lambda: 0. if self.cancelled else deadline())
            return action()

    def typing_seconds(self, text: str) -> float:
        count = sum(not match.isspace() for match in regex.findall(r"\X", text))
        return min(count / self.settings.characters_per_second, self.settings.max_typing_ms / 1000)

    def before_text(self, text: str, seen: int, *, between_items: bool) -> float:
        """首泡决定本条的发布时间，返回同条余下气泡占用的展示时长。"""
        first = text
        tail = 0.
        if self.settings.simulate_typing and self.settings.split_lines:
            lines = (line for line in regex.split(r"[\r\n]+", text) if line.strip())
            first = next(lines)
            tail = sum(self.typing_seconds(line) for line in lines)
        if self.sent_for == seen:
            delay = self.settings.continue_wait_ms / 1000 if between_items else 0.
            if self.settings.simulate_typing:
                delay = max(delay, self.typing_seconds(first))
            if delay:
                self.when_ready(lambda: self.last_bubble_at + delay if self.latest == seen else 0., lambda: None)
        return tail


class InteractiveReplies:
    def __init__(self, host):
        self.host = host
        self.store = ReplyStore(host.store)
        self._lock = host._operation_lock.changed
        self._applied = {}
        self._workers = {}
        self._pacing = {}
        self._notices = ThreadPoolExecutor(max_workers=1, thread_name_prefix="harness-notices")
        self._closed = False

    def configuration(self, session, role_id, *, preview=False, assembly=None, allow_text=False, expect_interactive=False,
                      trigger="normal", allowed_tools=None, allowed_external=None, providers=None):
        host = self.host
        with host.chat_model_lock:
            snapshot = host.models.snapshot()
            preference = host.store.chat_model_preference(session)
            role, model_id, model, use_id, reasoning = host.chat_model_for(role_id, snapshot, preference, preview=preview)
        capability = interactive_capability(model_id, model)
        if not capability["available"] and not allow_text:
            if expect_interactive and capability["reason"] == "tool_capability_required":
                raise HostError("chat_delivery_changed", "聊天模式已更新，请重发这条消息", 409)
            raise HostError(capability["reason"], "请为所选角色配置声明支持工具的聊天模型", 409)
        selection = host.store.turn_policy(session) if assembly is None else assembly.model_dump()
        active = dict(host.plugins.active)
        if trigger == "event":
            live = {row["id"]: row["desired"] for row in host.store.plugin_rows() if row["enabled"]}
            active = {name: plugin for name, plugin in active.items() if live.get(name) == plugin.slot
                      and (providers is None or providers.get(name) == plugin.slot)}
            option = snapshot.options.get(model_id)
            if (option and option.source == "plugin" and model_id.partition(".")[0] not in active
                    or selection and selection.get("policy") and selection["policy"].partition(".")[0] not in active
                    or role_id != "native" and role_id.partition(".")[0] not in active):
                raise HostError("event_provider_unavailable", "本次授权的模型、角色或预设来源已变更", 409)
        policy = resolve_policy(host, session, selection, draft=assembly.draft if assembly else None,
                                role_id=role_id, delivery="interactive", trigger=trigger)
        revision, layers = host.tool_config.read(session)
        if trigger == "event":
            names = {key for key, spec in host.tool_config.directory_for(revision).definitions.items()
                     if spec.owner == "host" or spec.owner in active}
            allowed_tools = names if allowed_tools is None else names & allowed_tools
        rows = host.tool_config.resolve(revision, layers, session, role_id, "interactive", model,
                                        trigger=trigger, allowed_tools=allowed_tools, allowed_external=allowed_external)
        reply_delivery(policy, can_send_text=rows.get("send_text", {}).get("available", False))
        prompt_view = host.chat_prompt.view() if capability["available"] else None
        return ReplyConfiguration(snapshot, role_id, role, model_id, model, use_id, active,
                                  policy, effective_generation(policy, model, reasoning), preference["revision"],
                                  prompt_view, (revision, rows), trigger)

    def bind_model(self, operation, option, reasoning):
        with self._lock:
            self._applied[operation] = {"operation_id": operation, "id": option["id"], "name": option["name"],
                                        "interactive": option["interactive"], "reasoning": reasoning}

    def bind_reply_model(self, operation, config):
        option = config.snapshot.chat_option(config.model_id)
        option["interactive"] = "tools" in config.model.capabilities
        self.bind_model(operation, option, (config.generation or {}).get("reasoning"))

    def clear_model(self, operation):
        with self._lock:
            self._applied.pop(operation, None)

    def state(self, session):
        with self._lock:
            state = self.store.state(session)
            operation = state["synchronous_operation_id"]
            if state["phase"] == "running":
                operation = state["reply_operation_id"]
            return {**state, "active_model": self._applied.get(operation)}

    def accept(self, operation, *, text=None, role=None, previous=None, expect_interactive=False, reply_to=None, image_ref=None):
        config = None
        while True:
            with self._lock, self.host.chat_model_lock:
                if self._closed:
                    raise HostError("host_stopping", "宿主正在退出", 503)
                if config is not None and (config.snapshot.saved.revision != self.host.models.snapshot().saved.revision
                        or config.preference_revision != self.host.store.chat_model_preference(operation.session)["revision"]
                        or config.tool_snapshot[0] != self.host.tool_config.read(operation.session)[0]):
                    config = None
                accepted = self.store.accept(operation, text=text, role=role, previous=previous, reply_to=reply_to,
                                             image_ref=image_inputs.identity(image_ref), resolve_image=lambda: image_inputs.resolve(
                                                 self.host, operation.session, image_ref),
                                             quote_enabled=bool(self.host.plugins.quote_action()) if reply_to else False,
                                             prepared_role=config.role_id if config else None)
                if not isinstance(accepted, str):
                    receipt, fresh, starts_reply = accepted
                    if fresh:
                        if starts_reply:
                            for key in self._workers:
                                row = self.store.control(key)
                                if row and row["cancel_requested"] and row["session"] == operation.session:
                                    self.wake_cancelled(key)
                            self.bind_reply_model(receipt["reply_operation_id"], config)
                            self._start(receipt["reply_operation_id"], config)
                        if "message_id" in receipt:
                            self._pacing[receipt["reply_operation_id"]].accepted(receipt["ordinal"])
                            self._notices.submit(self.host.publish_notice, operation, receipt["message_id"],
                                                 "user", receipt["ordinal"], receipt["reply_operation_id"])
                    break
            config = self.configuration(operation.session, accepted, allow_text=previous is not None,
                                        expect_interactive=expect_interactive)
        if fresh:
            self.host.event(operation.id, "host", "operation_started", {"path": operation.path})
            if "message_id" in receipt:
                self.host.event(operation.id, "host", "turn_input_accepted", receipt)
            self.host.event(operation.id, "host", "operation_finished", {"duration_ms": 0, "status": "completed"})
            # 监听器运行在独立线程中，接收回执只等待输入事务。
            with self._lock:
                if not self._closed:
                    self._notices.submit(self.host.notify, operation, "operation_finished",
                                         {"duration_ms": 0, "status": "completed"})
        return receipt

    def _start(self, identifier, config):
        if config is not None:
            self.host.models.hold_reply(identifier, config.snapshot)
        timing = ReplyPacing(self.host)
        worker = Thread(target=self._work, args=(identifier, config, timing), name="harness-reply", daemon=True)
        self._pacing[identifier] = timing
        self._workers[identifier] = worker
        try:
            worker.start()
        except Exception:
            self._workers.pop(identifier)
            self._pacing.pop(identifier)
            self._applied.pop(identifier, None)
            self.host.models.release_reply(identifier)
            self.store.fail(identifier, "thread_start_failed", 0)
            raise

    def _work(self, identifier, config, timing):
        try:
            self.host._operation_lock.acquire_when(timing.next_request)
            try:
                row = timing.when_ready(timing.next_request, lambda: self.store.claim(identifier))
                if row is not None:
                    self._execute(row, config, timing)
            finally:
                self.host._operation_lock.release()
        finally:
            with self.host.chat_model_lock:
                self.host.models.release_reply(identifier)
            with self._lock:
                self._applied.pop(identifier, None)
                self._workers.pop(identifier)
                self._pacing.pop(identifier)
            self.host.jobs.changed.set()

    def _execute(self, row, config, timing):
        from .service import Operation

        host = self.host
        identifier, session = row["id"], row["session"]
        event = config is not None and config.trigger == "event"
        operation = (Operation(identifier, "native_event", None, "event_reply", session) if event else
                     Operation(identifier, "native_interactive", None, "interactive_reply", session))
        started = monotonic()
        turn = None
        host.event(identifier, "host", "operation_started", {"path": operation.path, ("job_operation_id" if event else "start_message_id"): row["start_id"],
                   "chat_pacing": timing.settings.model_dump(exclude={"timeline_gap_minutes"})})
        try:
            host._check_cancel(identifier)
            if config is None:
                config = self.configuration(session, row["role"], allow_text=True)
                with host.chat_model_lock:
                    host.models.hold_reply(identifier, config.snapshot)
                self.bind_reply_model(identifier, config)
            initial, past = (None, []) if event else self.store.initial(row)
            meter = Metering(host.max_steps)
            instance, subturn = host._runner(operation, meter, config.snapshot, config.model_id, config.model,
                                              reserve=MAIN_STEP_RESERVE, default_use=config.use_id)
            model = instance(config.model_id, config.model)
            host.event(identifier, "host", "turn_model_bound", {"role_id": config.role_id, "model_id": config.model_id,
                                                               "use_id": config.use_id})
            initial_text = None if event else "\n".join(p["content"] for p in image_inputs.projected_parts(host, session, initial["parts"], config.model.vision))
            with turn_execution(subturn) as bind_runner:
                prepared = self.prepare(session, identifier, initial_text, config, meter, bind_runner,
                                        history_upper=row["seen"] if event else initial["ordinal"],
                                        input_message=initial, raw_input=None if event else initial["original"])
                turn = prepared.turn
                run = ReplyRun(self, operation, prepared, initial, past, row, started, timing)
                owners = {item["tool_id"]: item["owner"] for item in prepared.plan["tools"]}
                host.event(identifier, "host", "turn_started", {"role": config.role_id, "tool_count": len(prepared.tools)})
                host._run(identifier, prepared.messages, model, prepared.tools, meter, "host", config.model_id,
                          config.model, tool_owners=owners, use_id=config.use_id, generation=config.generation,
                          interactive=run, images=prepared.images, policy_state=prepared.policy_state, request_window=prepared.window)
        except Exception as error:
            if isinstance(error, ModelStepLimitError):
                code = "step_limit"
            else:
                code = error.code if isinstance(error, HostError) else "execution_failed"
            host.failure(identifier, "host", "operation_failed", error)
            with self._lock:
                result = self.store.fail(identifier, code, round((monotonic() - started) * 1000))
                successor = result.get("successor_reply_operation_id") if result else None
                if successor:
                    self._start(successor, None)
                    self._pacing[successor].input_due = timing.input_due
                    self._pacing[successor].latest = timing.latest
        state = host.store.operation_state(identifier)
        if state is None or state["status"] == "pending":
            return
        result = state["result"]
        if state["status"] == "completed":
            if not event and result["assistant_ids"]:
                host.event(identifier, "host", "reply_published", result)
                host.notify(operation, "reply_published", result, turn=turn)
            host.event(identifier, "host", "operation_completed", {"duration_ms": round((monotonic() - started) * 1000)})
        details = {"duration_ms": round((monotonic() - started) * 1000), "status": state["status"]}
        host.event(identifier, "host", "operation_finished", details)
        host.notify(operation, "operation_finished", details, turn=turn)

    def prepare(self, session, operation, text, config, meter, bind_runner, *, preview=False, history_upper=None,
                input_message=None, input_quote=None, raw_input=None):
        if preview:
            history_upper = self.host.store.history_upper(session)
        policy = config.policy
        if policy is not None:
            context = Context(self.host, policy.context._plugin, operation, session, None, "turn_policy",
                              readonly=True, history_upper=history_upper, trigger=config.trigger)
            context._fact_scope = policy.context._fact_scope
            context.preview_binding = policy.context.preview_binding
            policy = replace(policy, context=context)
        tools = "tools" in config.model.capabilities
        history_projection = self.history_projection(session, history_upper, config) if tools else {}
        return prepare_turn(self.host, session, operation, text, config.role_id, config.role, config.model_id,
                            config.model, meter, bind_runner, policy=policy, generation=config.generation,
                            active=config.active, tool_snapshot=config.tool_snapshot, prompt_view=config.prompt_view,
                            preview=preview, history_upper=history_upper, history_projection=history_projection,
                            input_message=input_message, delivery="interactive", trigger=config.trigger,
                             input_quote=input_quote, raw_input=raw_input)

    def history_projection(self, session, upper, config):
        quote = uses_public_history(config.model, config.generation)
        projected = {}
        for message_id, (call, name, raw, receipt) in self.store.history_sends(session, upper).items():
            tool = SEND_TOOLS.get(name)
            if tool is None:
                continue
            try:
                schema = QuotedSendText if name == "send_text" else tool.args_schema
                args = schema.model_validate(raw).model_dump(exclude_none=True, exclude_unset=True)
            except ValidationError:
                continue
            if "reply_to" in args:
                # Historical tool arguments refer to their original step. Replay the durable identity.
                args.pop("reply_to")
                if config.tool_snapshot[0]["catalog"] == self.host.tool_config.quoted.revision:
                    args["reply_to"] = "id:" + receipt["reply_to_message_id"]
            if quote:
                history = {"role": "assistant", "content": receipt["content"],
                           "delivery": {"tool": name, "finish": args["finish"]}}
                projected[message_id] = [HumanMessage(id=message_id,
                    content=PUBLIC_HISTORY_PREFIX + encode(history))]
                continue
            if name == "send_text":
                args["text"] = receipt["content"]
            call_id = "call_" + call
            projected[message_id] = [
                AIMessage(id=message_id, content="", tool_calls=[{"id": call_id, "name": name, "args": args}]),
                ToolMessage(id=call, tool_call_id=call_id, content=encode(model_receipt(receipt, name, args))),
            ]
        return projected

    def wake_cancelled(self, identifier):
        timing = self._pacing.get(identifier)
        if timing:
            timing.cancelled = True
            timing.changed.notify_all()

    def request_cancel(self, identifier):
        with self._lock:
            changed = self.store.request_cancel(identifier)
            if changed:
                self.wake_cancelled(identifier)
            return changed

    def delete_session(self, session):
        with self._lock:
            deleted = self.store.delete_session(session)
            if deleted:
                for identifier in self._pacing:
                    if self.store.control(identifier) is None:
                        self.wake_cancelled(identifier)
            return deleted

    def begin_close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self.store.cancel_all()
            for identifier in self._pacing:
                self.wake_cancelled(identifier)

    def close(self):
        self.begin_close()
        with self._lock:
            workers = list(self._workers.values())
        for worker in workers:
            worker.join()
        self._notices.shutdown()


class ReplyRun:
    """执行图的一次后台回复快照及其临时媒体。"""

    def __init__(self, replies, operation, prepared, initial, past, row, started, timing):
        self.replies = replies
        self.host = replies.host
        self.store = replies.store
        self.operation = operation
        self.prepared = prepared
        self.started = started
        self.timing = timing
        self.media = {}
        self.preview_receipts = {}
        self.event = initial is None
        self.seen = row["seen"] if self.event else initial["ordinal"]
        self.initial_ordinal = self.seen
        self.latest_user = initial
        self.input_source = None
        self.through = row["resume_through"] or self.seen
        self.pending = []
        if row["previous"]:
            tools = self.store.recovery_context(row)
            bubbles = [item["id"] for item in past if item["role"] == "assistant"]
            recovery = ("对方选择继续上一次回复。根据下方记录接着聊，已经送达的气泡无需重发。"
                        "已发布的消息和此前工具的执行状态如下。\n"
                        + encode({"message_ids": bubbles, "tools": tools}))
            self.pending.append(SystemMessage(content=block("delivery_record", recovery)))
        last_answer = max((item["ordinal"] for item in past if item["role"] == "assistant"), default=0)
        if initial and initial["ordinal"] > last_answer:
            self.queue_images(initial, "input")
        for item in past:
            if item["ordinal"] > last_answer:
                self.queue_images(item, item["id"])
        self.add_step_sources(past)
        for item in past:
            self.pending.append(self.history_message(item))
            if item["role"] == "user":
                self.seen = item["ordinal"]
                self.latest_user = item
        self.send_tools = {tool.name: tool.args_schema for tool in prepared.tools if tool.name in SEND_TOOLS}
        self.missed_delivery_at = None
        self.unsent_draft: str | None = None
        self.answered = row["answered"]
        self.mixed = False
        self.model_call = None
        self.discard_tool_step = False

    @property
    def boundaries(self):
        return TurnBoundaries(self.before_request, self.after_step)

    def duration(self):
        return round((monotonic() - self.started) * 1000)

    def history_message(self, item):
        cls = HumanMessage if item["role"] == "user" else AIMessage
        parts = image_inputs.projected_parts(self.host, self.operation.session, item["parts"], self.prepared.turn.vision)
        body = "\n".join(part["content"] for part in parts)
        message = cls(id=item["id"], content=body)
        window = self.prepared.window
        if window.offer_quotes:
            window.quote_sources[message.id] = (QuoteTarget(message.id, item["role"], body),)
            if item["role"] == "user":
                window.current_input = message.id
        if item.get("reply_to"):
            quote = self.host.display_quote(self.operation.session, item["reply_to"], for_model=True, vision=self.prepared.turn.vision)
            return window.attach_quotes(message, [{"role": quote["role"], "parts": quote["parts"]}])
        return window.attach_quotes(message, [])

    def add_step_sources(self, rows):
        window = self.prepared.window
        if not window.project or not rows:
            return
        stamps = self.host.store.preceding_times(self.operation.session, rows)
        for row, previous in zip(rows, stamps, strict=True):
            ref = "live:" + row["id"]
            window.origins[row["id"]] = (ref,)
            window.sources[ref] = {"role": row["role"], "created_at": row["created_at"], "previous_at": previous}

    def queue_images(self, item, origin):
        if item["role"] == "user":
            self.prepared.images.queue(item["parts"], origin)
            if item.get("reply_to"):
                self.prepared.images.queue(item["reply_to"]["parts"], origin, quoted=True)

    def before_request(self):
        def collect():
            rows, self.seen, self.answered = self.store.request_messages(self.operation.id, self.through, self.seen)
            if self.timing.latest is None:
                self.timing.latest = self.seen
            return rows
        rows = self.timing.when_ready(self.timing.next_request, collect)
        self.add_step_sources(rows)
        if rows:
            for item in rows:
                if item["role"] == "user":
                    self.latest_user = item
                self.queue_images(item, item["id"])
            self.preview_receipts.clear()
            self.prepared.images.receipts.clear()
            self.through = rows[-1]["ordinal"]
        messages, self.pending = self.pending, []
        return [*messages, *(self.history_message(item) for item in rows)]

    def bind_input(self, messages):
        row = self.latest_user
        self.input_source = None
        if row is None:
            return
        for msg in reversed(messages):
            if msg.type != "human":
                continue
            refs = self.prepared.window.origins.get(msg.id, ())
            if msg.id == row["id"] or ("input" in refs and row["ordinal"] == self.initial_ordinal):
                self.input_source = {"message_id": row["id"], "ordinal": row["ordinal"],
                                     "text": row["original"], "created_at": row["created_at"],
                                     "reply_to_message_id": (row.get("reply_to") or {}).get("id")}
                break

    @property
    def correcting_delivery(self):
        return self.unsent_draft is not None and self.missed_delivery_at == self.seen

    def delivery_request(self):
        reminder = self.prepared.reply_instruction
        if reminder is None:
            return (), None
        if self.correcting_delivery:
            draft = self.unsent_draft
            if self.event:
                text = DELIVERY["event_correction"] + "\n未发草稿（JSON）：" + encode(draft)
                return (delivery_notice(text),), "required"
            correction = delivery_notice(DELIVERY["correction"])
            if draft.strip():
                # The discarded model output is data for this request only.
                return (HumanMessage(content="未发送的回复草稿（JSON）：" + encode(draft)), correction), "send_text"
            return (correction,), "required"
        return (reminder,), "required" if self.answered != self.seen else None

    def take_previews(self, messages, budget, *, tool_names, suffix_size):
        pending, self.preview_receipts = self.preview_receipts, {}
        entries = [(msg.tool_call_id, ref, owner, candidate)
                   for msg in messages if isinstance(msg, ToolMessage)
                   for ref, owner, candidate in pending.get(msg.id, ())]
        return self.prepared.images.take(messages, budget, self.prepared.window.origins, entries,
                                         tool_names=tool_names, suffix_size=suffix_size)

    def observe(self, message, call):
        self.model_call = call
        calls = [*message.tool_calls, *message.invalid_tool_calls]
        invalid_text = any(item["name"] == "send_text" for item in message.invalid_tool_calls)
        sequence = any(item["name"] == "send_text" and "messages" in item["args"] for item in message.tool_calls)
        self.mixed = len(calls) > 1 and (invalid_text or sequence or any(item["name"] in self.send_tools or (self.event and item["name"] == "stay_silent") for item in calls))
        if (invalid_text or sequence) and "send_text" not in self.send_tools:
            self.discard_tool_step = True
            self.pending.append(delivery_notice("本步未执行。send_text 当前不可用（tool_unavailable）。"))
        elif invalid_text:
            self.discard_tool_step = True
            self.pending.append(delivery_notice("文字发送参数无法解析，本步未发送。" + SEND_TEXT_FORMAT))

    def after_step(self, step) -> StepDecision:
        self.unsent_draft = None
        messages = [item for item in step if isinstance(item, AIMessage)]
        if any(item.tool_calls or item.invalid_tool_calls for item in messages):
            proceed = self.store.boundary(self.operation.id, False, self.duration())
            if self.discard_tool_step:
                self.discard_tool_step = False
                if proceed:
                    return "discard"
            return proceed

        message = messages[-1]
        reason = message.response_metadata.get("finish_reason") or message.response_metadata.get("stop_reason")
        completed = reason in (None, "stop", "end_turn", "stop_sequence", "completed")
        final_text = message.text if completed else ""
        if self.prepared.reply_instruction is not None and completed:
            decision = self.store.missing_delivery(self.operation.id, self.seen, self.duration(),
                                                   has_text=bool(final_text.strip()), corrected=self.missed_delivery_at == self.seen)
            if decision == "correct":
                self.missed_delivery_at = self.seen
                self.unsent_draft = final_text
            return False if decision == "finish" else "discard"
        if final_text.strip():
            try:
                self.store.check_publication(self.operation.id, self.seen)
                self.publish_bubble(final_text, self.text_part(final_text))
            except HostError as error:
                if error.code != "input_advanced":
                    raise
                self.host.event(self.operation.id, "host", "model_output_superseded",
                                {"call_id": self.model_call, "input_ordinal": self.seen, "reason": error.code})
                return "discard"
            return False

        generation = self.prepared.turn.limits.get("generation", {})
        output_limit = reason == "length" and (generation.get("reasoning") or {}).get("enabled", False)
        return "discard" if self.store.boundary(self.operation.id, True, self.duration(),
                                                 output_limit=output_limit) else False

    def rejected(self, item, error):
        result = {"code": error.code, "detail": str(error)}
        if isinstance(error, AmbiguousQuote):
            result["choices"] = error.choices
        return ToolMessage(content=encode(result),
                           tool_call_id=item["id"], status="error")

    def delivery_receipt(self, receipt, call, item):
        window = self.prepared.window
        if window.offer_quotes:
            target = receipt["message_id"]
            window.quote_sources[call] = (QuoteTarget(target, "assistant", receipt["content"]),)
            window.offered_ids.add(target)
        payload = model_receipt(receipt, item["name"], item["args"])
        return ToolMessage(id=call, content=encode(payload), tool_call_id=item["id"]), receipt.get("media_id")

    def dispatch(self, item, call, handler, *, on_dispatch):
        name = item["name"]
        sequence = name == "send_text" and "messages" in item["args"]
        try:
            if sequence:
                prior = self.store.sequence_receipt(self.operation.id, call)
                if prior is not None:
                    if prior["status"] == "running":
                        raise HostError("sequence_in_progress", "这一组文字正在发送", 409)
                    return self.sequence_response(prior, call, item), None
            elif name in SEND_TOOLS:
                prior = self.store.send_receipt(self.operation.id, call)
                if prior is not None:
                    return self.delivery_receipt(prior, call, item)
            self.store.dispatch(self.operation.id, call, self.seen, mixed=self.mixed)
            on_dispatch()
            if name == "stay_silent" and self.event:
                if item["args"]:
                    raise HostError("invalid_tool_arguments", "保持安静不接收参数", 422)
                self.store.silence(self.operation.id, self.duration())
                return ToolMessage(content="本轮保持安静", tool_call_id=item["id"]), None
            if sequence:
                return self.send_sequence(item, call), None
            if name in SEND_TOOLS:
                receipt = self.send(name, item["args"], call)
                return self.delivery_receipt(receipt, call, item)
        except HostError as error:
            if error.code in {"input_advanced", "operation_cancelled", "mixed_send_actions",
                              "invalid_tool_arguments", "media_ref_missing", "quote_target_unavailable", "quote_target_ambiguous"}:
                error.receipt = self.rejected(item, error)
                if self.correcting_delivery and error.code == "input_advanced" and name in SEND_TOOLS:
                    self.discard_tool_step = True
                if sequence:
                    self.discard_tool_step = True
                    if error.code == "invalid_tool_arguments":
                        self.pending.append(delivery_notice(f"本步未发送（{error.code}）。{error}"))
                    elif error.code not in {"input_advanced", "operation_cancelled"}:
                        self.pending.append(delivery_notice("本步连续发送未执行。" + error.receipt.text))
                    drafts = item["args"]["messages"]
                    if not getattr(error, "publication", None) and isinstance(drafts, list):
                        error.publication = self.sequence_summary(0, len(drafts), error.code)
            raise
        response = handler()
        receipt = terminating_receipt(response, item["id"])
        if receipt is None or receipt.status == "error" or not receipt.artifact:
            return response, None
        candidates = [receipt.artifact] if isinstance(receipt.artifact, (PartDraft, ImageCandidate)) else receipt.artifact
        if not isinstance(candidates, (list, tuple)):
            return response, None
        owner = name.partition("__")[0]
        refs, previews = [], []
        for part in candidates:
            ref = uuid4().hex
            if isinstance(part, ImageCandidate):
                if "candidate_images" not in self.prepared.contexts[owner]._plugin.manifest.requires:
                    raise HostError("invalid_image_candidate", "插件须声明 candidate_images")
                if not part.asset_id or not part.content or not callable(part.resolve):
                    raise HostError("invalid_image_candidate", "工具返回的图片候选无效")
                kind = "image"
                if part.preview:
                    previews.append((ref, owner, part))
            elif isinstance(part, PartDraft) and part.kind in MEDIA_TYPES:
                self.host._validate_parts([part])
                image_inputs.validate_source(part, owner)
                kind = part.kind
            else:
                continue
            self.media[ref] = (call, owner, part)
            refs.append({"ref": ref, "kind": kind, "content": part.content})
        if refs:
            receipt.content = encode({"result": receipt.content, "media": refs})
        if previews:
            receipt.id = receipt.id or uuid4().hex
            self.preview_receipts[receipt.id] = previews
        receipt.artifact = None
        return response, None

    def send_sequence(self, item, call):
        args = self.validate_send(item["name"], item["args"])
        reply_to = self.quote_target(args)
        reply = self.operation.id
        if self.store.begin_sequence(reply, call, self.seen, len(args.messages), args.finish):
            try:
                for position, original in enumerate(args.messages):
                    self.store.check_publication(reply, self.seen)
                    self.publish_bubble(original, self.text_part(original), call=call, position=position,
                                        reply_to=reply_to if position == 0 else None)
            except Exception as error:
                reason = getattr(error, "code", "publication_failed")
                self.store.close_sequence(reply, call, reason)
                if reason != "input_advanced":
                    group = self.store.sequence_receipt(reply, call)
                    if group:
                        error.publication = self.sequence_summary(len(group["items"]), group["total"], group["status"])
                    raise
        group = self.store.sequence_receipt(reply, call)
        if group is None:
            raise HostError("operation_cancelled", "时间线已删除", 409)
        return self.sequence_response(group, call, item)

    @staticmethod
    def sequence_summary(sent, total, status):
        return {"sent": sent, "total": total, "delivery_status": status,
                "summary": f"实际发布 {sent}/{total} 条"}

    def sequence_response(self, group, call, item):
        rows = group["items"]
        summary = self.sequence_summary(len(rows), group["total"], group["status"])
        if group["status"] != "completed":
            self.discard_tool_step = True
            self.add_step_sources(rows)
            self.pending.extend(self.history_message(row) for row in rows)
            error = HostError(group["status"], "该组文字已停止发送", 409)
            error.receipt = self.rejected(item, error)
            error.publication = summary
            raise error
        targets = tuple(QuoteTarget(row["id"], "assistant", row["parts"][0]["content"]) for row in rows)
        if self.prepared.window.offer_quotes:
            self.prepared.window.quote_sources[call] = targets
            self.prepared.window.offered_ids.update(target.id for target in targets)
        payload = {"message_ids": [target.id for target in targets]}
        changed = {target.id: target.text for row, target in zip(rows, targets) if row["original"] != target.text}
        if changed:
            payload["changed"] = changed
        return ToolMessage(id=call, tool_call_id=item["id"], content=encode(payload), response_metadata={"publication": summary})

    def validate_send(self, name, raw):
        try:
            return self.send_tools[name].model_validate(raw)
        except ValidationError as error:
            detail = SEND_TEXT_FORMAT if name == "send_text" else "请按工具定义填写"
            raise HostError("invalid_tool_arguments", "发送参数无效。" + detail) from error

    def quote_target(self, args):
        if isinstance(args, QuotedSendText) and args.reply_to is not None:
            return self.prepared.window.resolve_quote(args.reply_to)

    def send(self, name, raw, call):
        args = self.validate_send(name, raw)
        source = None
        reply_to = self.quote_target(args)
        if isinstance(args, SendText):
            original = args.text
            part = self.text_part(original)
        else:
            if args.ref not in self.media:
                raise HostError("media_ref_missing", "媒体引用不可用或已发送")
            source, owner, part = self.media[args.ref]
            if isinstance(part, ImageCandidate):
                part = part.resolve()
                if part is None:
                    self.media.pop(args.ref, None)
                    raise HostError("media_ref_missing", "候选图已移除或发送权限已改变，请重新找图", 409)
                if part.kind != "image":
                    raise HostError("invalid_image_candidate", "候选图解析结果无效")
                self.host._validate_parts([part])
                image_inputs.validate_source(part, owner)
            original = part.content
        receipt = self.publish_bubble(original, part, call=call, final=args.finish, source=source, reply_to=reply_to)
        if source is not None:
            self.media.pop(args.ref, None)
        return receipt

    def text_part(self, original):
        contexts = {owner: Context(self.host, item._plugin, self.operation.id, self.operation.session,
                                   None, "before_store", turn=self.prepared.turn, trigger="event" if self.event else "normal")
                    for owner, item in self.prepared.contexts.items()}
        content = self.host.transform("before_store", original, contexts, interactive=True)
        if not content.strip():
            raise HostError("publication_transform_failed", "逐泡转换后的正文为空")
        return PartDraft("text", content)

    def publish_bubble(self, original, part, *, call=None, final=True, source=None, reply_to=None, position=None):
        tail = 0.
        if part.kind == "text":
            tail = self.timing.before_text(part.content, self.seen, between_items=bool(position))
        receipt, ordinal = self.store.publish(self.operation.id, self.seen, original, part, self.duration(),
                                              call=call, final=final, source=source, reply_to=reply_to, position=position)
        if ordinal is not None:
            if self.event:
                self.host.event_turns.published(self.operation.session, receipt["message_id"], self.timing.sent_for is None)
            self.timing.last_bubble_at = monotonic() + tail
            self.timing.sent_for = self.seen
            self.host.publish_notice(self.operation, receipt["message_id"], "assistant", ordinal, self.operation.id,
                                     turn=self.prepared.turn, diagnostics={"input_ordinal": None if self.event else self.seen,
                                         "call_id": self.model_call, "tool_call_id": call,
                                         "media_id": receipt.get("media_id"),
                                         **({"reply_to_message_id": reply_to} if reply_to else {})})
        return receipt
