"""组装原生回合、宿主操作、插件事件和费用归属。"""

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from threading import Event, RLock
from time import monotonic
from traceback import extract_tb
from uuid import uuid4
import json

from langchain.agents.middleware import wrap_model_call
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from openai import APIConnectionError, APIStatusError, APITimeoutError, AuthenticationError

from harness import Metering, ModelStepLimitError, PartDraft, PartKind, TEXT_PART_KINDS, collect_parts
from harness.executor import execute_turn

from .chat_models import chat_model_state, ensure_candidate, selected_effort, selected_model
from .errors import HostError as HostError
from .context_window import RequestWindow
from .jobs import SessionJobs
from . import image_inputs
from .interactive import ExecutionSlot, InteractiveReplies, interactive_capability, native_send_tools
from .tool_config import ToolConfiguration
from .logs import native_metadata, runtime_log
from .model_config import BOOT_MODEL, DEFAULT_USE, ModelCatalog, ModelSnapshot
from .model_directory import directory_url, read_directory
from .visual_inputs import candidate_image_request
from .event_turns import EventTurns
from .model_requests import observe_model_requests
from .native_models import NativeChatModel
from .models import CompatibleChatFactory, ReasoningChatOpenAI, apply_delivery_choice, describe_model, reported_model_cost
from .native_settings import ChatPrompt, PacingSettings, SidebarSettings, TranscriptionSettings
from .reasoning import effective_reasoning, is_reasoning_block, reasoning_diagnostic
from .distribution import Distribution
from .plugin_storage import PluginStorage
from .plugins import ActivePlugin, Plugins
from .sdk import Context, GENERATION_FIELDS, MEDIA_TYPES, Model, Role, VisionInput
from .store import Store, encode
from .tool_calls import ToolCalls
from .turns import MAIN_STEP_RESERVE, prepare_turn, turn_execution, turn_limits
from .turn_facts import available_sources, describe
from .turn_policy import effective_generation, list_sources, reply_delivery, resolve_policy


PARTS = {**TEXT_PART_KINDS, "image": PartKind(False, "[图片]"), "audio": PartKind(False, "[音频]")}
NATIVE_ROLE = Role("默认角色")
MODEL_RATE_LIMIT = "模型请求受限（HTTP 429），请检查请求频率和可用额度"
MODEL_SERVICE_UNAVAILABLE = "模型服务暂不可用（HTTP 503），请稍后重试或切换模型"


@dataclass(frozen=True)
class Operation:
    """一次入口操作及其可用于诊断的来源。"""

    id: str
    source: str
    request: int | None
    path: str
    session: str | None


def message_io(message):
    result = {"type": message.type, "content": message.content}
    if isinstance(message, AIMessage):
        if isinstance(message.content, list):
            result["content"] = [block for block in message.content if not is_reasoning_block(block)]
        result["tool_calls"] = message.tool_calls
        if message.additional_kwargs.get("tool_calls"):
            result["raw_tool_calls"] = [
                {key: tool[key] for key in ("id", "type", "function") if key in tool}
                for tool in message.additional_kwargs["tool_calls"] if isinstance(tool, dict)
            ]
    if message.type == "tool":
        result["tool_call_id"] = message.tool_call_id
    return result


def reported_count(value):
    return value if type(value) is int and 0 <= value < 2**63 else None


def validate_completion(message, finish_reason):
    # 先结算已返回的用量，再阻止不完整的正文和工具进入发布、执行与记忆提交。
    if finish_reason == "length":
        raise HostError("reply_output_limit", "模型输出已截断，请检查输出上限与上下文窗口", 502)
    if finish_reason in ("content_filter", "safety", "refusal"):
        raise HostError("model_response_blocked", "模型服务拒绝了本次生成", 502)
    if finish_reason == "network_error":
        raise HostError("model_connection", "模型服务报告网络中断，未取得完整回复", 502)
    ids = [call.get("id") for call in message.tool_calls]
    if (finish_reason not in ("stop", "tool_calls", None)
            or finish_reason == "tool_calls" and not ids
            or any(not isinstance(key, str) or not key.strip() for key in ids)
            or len(set(ids)) != len(ids) or message.invalid_tool_calls):
        raise HostError("model_response_invalid", "模型服务返回了无效响应或工具参数", 502)


class Host:
    """持有本宿主运行实例、公开插件服务和唯一回合入口。"""

    def __init__(self, root, model, max_steps, *, model_ready=True, model_limits=None, step_source="host",
                 project_plugins: Path | None = None, config_root: Path | None = None, fake=False,
                 model_test_max_output_tokens=None, model_tools=False, anthropic_limit=None, fact_sample_limits, chat_pacing, startup_model=None):
        if type(max_steps) is not int or max_steps < 1:
            raise ValueError("模型步骤上限须为正整数")
        self.root = root
        self.store = Store(root)
        self.chat_prompt = ChatPrompt(root)
        self.sidebar = SidebarSettings(root)
        self.transcriptions = TranscriptionSettings(root)
        self.pacing = PacingSettings(root, chat_pacing)
        startup = startup_model or {}
        declared = VisionInput.model_validate(startup["vision"]) if startup.get("vision") else None
        if (isinstance(model, CompatibleChatFactory) and model.protocol == "anthropic"
                and not (model_limits or {}).get("max_output_tokens")):
            model_limits = {**(model_limits or {}), "max_output_tokens": anthropic_limit}
            model.settings = {**model.settings, "max_output_tokens": anthropic_limit, "anthropic_default": True}
        self.model = Model(model, model_ready, model_limits or {},
                           vision=declared and declared.for_endpoint(startup.get("base_url"), startup.get("name")),
                           capabilities=frozenset({"tools"}) if fake or model_tools else frozenset(),
                           generation=GENERATION_FIELDS if fake or isinstance(model, CompatibleChatFactory) else frozenset())
        self.max_steps = max_steps
        self.fact_sample_limits = fact_sample_limits
        self.step_source = step_source
        # LangChain 的同步工具可能在子线程运行，计时等待时可代所属回复让出执行位。
        self._operation_lock = ExecutionSlot()
        self.chat_model_lock = RLock()
        # 停止请求需在发送仍持有操作锁时进入。
        self._cancellation_lock = RLock()
        self._cancel_events = {}
        self._closing = Event()
        self.distribution = Distribution(config_root or Path(__file__).resolve().parents[1], self.root)
        self.plugins = Plugins(root, self.store, self._plugin_failed, self.event,
                               distribution=self.distribution, project_plugins=project_plugins)
        self.models = ModelCatalog(root / "model-config" / "config.toml", config_root or root, self.model,
                                   self.plugins, fake=fake, startup=startup_model, anthropic_limit=anthropic_limit)
        self.model_test_max_output_tokens = model_test_max_output_tokens
        self.interactive = InteractiveReplies(self)
        self.event_turns = EventTurns(self)
        self.plugins.start()
        self.tool_config = ToolConfiguration(self, native_send_tools)
        self.jobs = SessionJobs(self, Operation)

    def event(self, operation, owner, name, details, *, emitter="host", refs=None, tags=()):
        try:
            metadata = native_metadata(name, owner, details, emitter=emitter, refs=refs, tags=tags)
        except (KeyError, TypeError, ValueError):
            return self.reject_log(operation, owner, "log_invalid")
        return self.write_log(operation, owner, name, details, metadata)

    def write_log(self, operation, owner, name, details, metadata):
        try:
            ordinal = self.store.event(operation, owner, name, details, metadata=metadata)
        except (TypeError, ValueError, OverflowError):
            return self.reject_log(operation, owner, "log_invalid", event_type=metadata.type if metadata else None)
        except Exception:
            return self.reject_log(operation, owner, "log_write_failed", event_type=metadata.type if metadata else None)
        return {"recorded": True, "ordinal": ordinal}

    def reject_log(self, operation, owner, code, *, event_type=None):
        runtime_log("ERROR", "LOG_GAP", "诊断事件未记录", component="host.log", operation_id=operation,
                    owner=owner, reason=code, event_type=event_type, tags=["host.log_gap"])
        return {"recorded": False, "code": code}

    def failure(self, operation, owner, name, error, *, refs=None, tags=(), fields=None):
        roots = (Path(__file__).resolve().parent, Path(__file__).resolve().parent.parent / "harness",
                 self.plugins.root, self.plugins.legacy_root)
        if self.plugins.project_plugins is not None:
            roots += (self.plugins.project_plugins,)
        frames = []
        chain = error
        seen = set()
        while chain is not None and id(chain) not in seen:
            seen.add(id(chain))
            trace = []
            for frame in extract_tb(chain.__traceback__):
                source = Path(frame.filename).resolve()
                if any(source.is_relative_to(parent) for parent in roots):
                    trace.append({"file": str(source), "function": frame.name, "line": frame.lineno})
            # SDK 的 code 可能直接来自第三方错误正文。
            cause = {"type": type(chain).__name__, "code": None, "trace": trace}
            if isinstance(chain, APIStatusError):
                cause["provider_http_status"] = chain.status_code
            else:
                cause["code"] = getattr(chain, "code", None)
            frames.append(cause)
            chain = chain.__cause__ or (chain.__context__ if not chain.__suppress_context__ else None)
        self.event(operation, owner, name, {**(fields or {}), "causes": frames}, refs=refs, tags=tags)

    def _plugin_failed(self, plugin, error, phase="activate"):
        operation = uuid4().hex
        source, event, code = {
            "activate": ("plugin_startup", "activation_failed", "plugin_activation"),
            "migrate": ("plugin_startup", "migration_failed", "plugin_migration"),
            "dispose": ("plugin_shutdown", "dispose_failed", "plugin_dispose"),
            "cleanup": ("plugin_cleanup", "cleanup_failed", "plugin_cleanup"),
            "job_check": ("session_job", "operation_failed", "job_check_failed"),
        }[phase]
        self.store.begin(operation, source, None, phase, None)
        self.failure(operation, plugin, event, error)
        detail = getattr(error, "public_reason", type(error).__name__)
        self.store.finish(operation, "failed", 0, {"code": code, "plugin": plugin})
        return f"{detail}，操作 {operation}", operation

    def operate(self, operation, action, *, replay=False, cancellable=False, serial=True):
        """以 operation 串行执行 action，按 replay 和 cancellable 配置重读结果与停止控制。"""
        with self._operation_lock if serial else nullcontext():
            with self._cancellation_lock:
                if cancellable and self._closing.is_set():
                    raise HostError("host_stopping", "宿主正在退出", 503)
                prior = self.store.begin(operation.id, operation.source, operation.request,
                                         operation.path, operation.session)
                if prior is None and cancellable:
                    self._cancel_events[operation.id] = Event()
            if prior is not None:
                if (replay and prior["status"] == "completed" and prior["path"] == operation.path
                        and prior["session"] == operation.session):
                    return json.loads(prior["result"])
                raise HostError("operation_exists", "此操作编号已有记录，请查询原操作", 409)

            started = monotonic()
            self.event(operation.id, "host", "operation_started", {"path": operation.path})
            try:
                result = action()
                # 在写入终态前校验扩展结果能按公开 JSON 契约保存。
                encode(result)
                self._close_cancellation(operation.id)
            except Exception as error:
                self.failure(operation.id, "host", "operation_failed", error)
                code = error.code if isinstance(error, HostError) else "execution_failed"
                status = "cancelled" if code == "operation_cancelled" else "failed"
                failure = {"code": code}
                if operation.source == "session_job" and operation.path.startswith("turn-job/"):
                    failure.update(decision="interrupted", job=operation.path.rpartition(".")[2],
                                   request_id=None, reply_operation_id=None)
                self._finish(operation, status, started, failure)
                if isinstance(error, HostError):
                    raise
                raise HostError(code, "操作执行失败，请查看操作记录", 500) from error

            self._finish(operation, "completed", started, result)
            return result

    def _finish(self, operation, status, started, result):
        duration = round((monotonic() - started) * 1000)
        with self._cancellation_lock:
            self._cancel_events.pop(operation.id, None)
            self.store.finish(operation.id, status, duration, result)
            if status == "completed":
                self.event(operation.id, "host", "operation_completed", {"duration_ms": duration})
            details = {"duration_ms": duration, "status": status}
            self.event(operation.id, "host", "operation_finished", details)
        self.notify(operation, "operation_finished", details)

    def _close_cancellation(self, operation):
        with self._cancellation_lock:
            self._check_cancel(operation)
            self._cancel_events.pop(operation, None)

    def begin_shutdown(self):
        with self._cancellation_lock:
            self._closing.set()
            for control in self._cancel_events.values():
                control.set()
        self.interactive.begin_close()
        self.jobs.changed.set()

    def cancel_requested(self, operation):
        with self._cancellation_lock:
            control = self._cancel_events.get(operation)
            if control is not None:
                return control.is_set()
        row = self.interactive.store.control(operation)
        if row:
            return bool(row["cancel_requested"])
        state = self.store.operation_state(operation)
        return bool(state and state["status"] == "cancelled")

    def _check_cancel(self, operation, detail="操作已停止"):
        if self.cancel_requested(operation):
            raise HostError("operation_cancelled", detail, 409)

    def operation_state(self, operation):
        with self._cancellation_lock:
            state = self.store.operation_state(operation)
            if state is None:
                raise HostError("operation_missing", "操作不存在", 404)
            reply = self.interactive.store.control(operation)
            if reply:
                return {**state, "can_cancel": reply["phase"] in ("queued", "running"),
                        "cancel_requested": bool(reply["cancel_requested"])}
            return {**state, "can_cancel": operation in self._cancel_events,
                    "cancel_requested": self.cancel_requested(operation)}

    def request_cancel(self, operation):
        with self._cancellation_lock:
            changed = self.interactive.request_cancel(operation)
            if changed is not None:
                if changed:
                    self.event(operation, "host", "cancel_requested", {})
                return self.operation_state(operation)
            state = self.operation_state(operation)
            control = self._cancel_events.get(operation)
            if control is None:
                if state["status"] == "cancelled":
                    return state
                raise HostError("operation_not_cancellable", "此操作当前无法请求停止", 409)
            if not control.is_set():
                control.set()
                self.event(operation, "host", "cancel_requested", {})
            return self.operation_state(operation)

    def notify(self, operation, name, payload, *, turn=None):
        self.jobs.notify(operation, name)
        for owner, plugin in self.plugins.active.items():
            general = plugin.registry.listeners.get(name, {})
            legacy = plugin.registry.events if name == "reply_published" else {}
            if not general and not legacy:
                continue
            context = Context(self, plugin, operation.id, operation.session, None, "event", turn=turn,
                              trigger="event" if operation.path == "event_reply" else "normal")
            for key, listener in (*general.items(), *legacy.items()):
                try:
                    event = {"operation_id": operation.id, "session_id": operation.session, **payload}
                    listener(context, {field: payload[field] for field in ("user_id", "assistant_id")}
                             if key in legacy else event)
                except Exception as error:
                    self.failure(operation.id, owner, f"listener_failed.{key}", error)

    def publish_notice(self, operation, identifier, role, ordinal, reply, *, turn=None, diagnostics=None):
        payload = {"reply_operation_id": reply, "message_id": identifier, "role": role, "ordinal": ordinal}
        self.event(operation.id, "host", "message_published", {**payload, **(diagnostics or {})})
        self.notify(operation, "message_published", payload, turn=turn)

    def notify_stored(self, operation, identifier, reply, *, turn=None):
        for message in self.store.history(operation.session, identifier):
            self.publish_notice(operation, identifier, message["role"], message["ordinal"], reply, turn=turn)

    def report_usage(self, operation, owner, call, *, kind, cost_usd, reported, input_tokens, output_tokens,
                     native_result=False, model_call=None, limits=None):
        if not isinstance(call, str) or not call.strip() or kind not in {"chat", "embedding", "external"}:
            raise ValueError("无效的用量调用编号或种类")
        if type(reported) is not bool or any(value is not None and (type(value) is not int or value < 0)
                                            for value in (input_tokens, output_tokens)):
            raise ValueError("用量须为非负整数，费用来源须为布尔值")
        cost = None
        if cost_usd is not None:
            try:
                value = Decimal(str(cost_usd))
            except InvalidOperation as error:
                raise ValueError("费用须为有限非负数") from error
            if not value.is_finite() or value < 0:
                raise ValueError("费用须为有限非负数")
            cost = str(value)
        detail = {
            "kind": kind, "cost_usd": cost, "reported": reported, "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        }
        if model_call is not None:
            detail["model_call"] = model_call
        if limits is not None:
            detail["limits"] = limits
        return self.store.settle(operation, owner, call, detail, native_result=native_result)

    def _run(self, operation, messages, model, tools, meter, owner, model_id, model_spec, *,
             tool_owners=None, reserve=0, use_id=None, generation=None, interactive=None, images=None,
             policy_state=None, request_window=None, stop_at_receipt=False, event_subturn=False):
        execution_id = uuid4().hex
        calls = ToolCalls(self, operation, tool_owners or {}, execution_id, owner, interactive=interactive, images=images)
        previous_step = None
        model_settings = {("max_tokens" if key == "max_output_tokens" else key): value
                          for key, value in (generation or {}).get("values", {}).items() if key in model_spec.generation}
        reasoning = (generation or {}).get("reasoning")
        if reasoning and isinstance(model, (ReasoningChatOpenAI, NativeChatModel)):
            model_settings["reasoning_settings"] = reasoning

        @wrap_model_call
        def observe(request, handler):
            nonlocal previous_step
            self.jobs.yield_to_chat(operation)
            self._check_cancel(operation)
            calls.flush()
            budget = None
            name, base_url = describe_model(request.model)
            after_contact = bool(interactive and interactive.event and interactive.answered is not None)
            if after_contact:
                request = request.override(tools=[tool for tool in request.tools if tool.name != "stay_silent"])
            suffix, choice = interactive.delivery_request() if interactive else ((), None)
            if model_settings:
                request = request.override(model_settings={**request.model_settings, **model_settings})
            request = apply_delivery_choice(request, base_url, choice)
            if request_window is not None:
                fitted, _, _, budget = request_window.fit(request.messages, request.system_message, suffix=suffix,
                                                          after_contact=after_contact)
                if budget["over_by"]:
                    self.event(operation, owner, "context_window_exceeded", budget)
                    raise HostError("context_window_exceeded", "固定输入、工具和输出预留超过上下文窗口，请调整预设或模型", 422)
                request = request.override(messages=fitted)
            if interactive is not None:
                interactive.bind_input(request.messages)
            call = uuid4().hex
            if event_subturn or (interactive and interactive.event):
                self.event_turns.dispatch(operation, model_id, call)
            if previous_step is not None:
                decision = {**previous_step, "decision": "continue"}
                if interactive and interactive.correcting_delivery:
                    decision["reason"] = "reply_delivery_correction"
                self.event(operation, owner, "model_step_finished", decision)
            elif policy_state is not None:
                state_owner, change = policy_state
                if not PluginStorage(self.root, state_owner).compare_set(change.key, change.expected, change.value):
                    raise HostError("turn_state_conflict", "预设变量已变化，请重新发送", 409)
                self.event(operation, state_owner, "turn_state_committed", {})
            previous_step = {"execution_id": execution_id, "call_id": call, "step": meter.model_calls}
            if interactive is not None:
                previous_step["input_ordinal"] = None if interactive.event else interactive.seen
            tool_names = [tool.name for tool in request.tools]
            previews = None
            if interactive is not None:
                previews = interactive.take_previews(request.messages, budget, tool_names=tool_names, suffix_size=len(suffix))
            elif images is not None:
                previews = images.take(request.messages, budget, request_window.origins, tool_names=tool_names)
            inputs = [message_io(item) for item in request.messages]
            if request.system_message is not None:
                inputs.insert(0, message_io(request.system_message))
            self.event(operation, owner, "model_input", {
                **previous_step, **({"candidate_images": len(previews.entries)} if previews else {}), "messages": inputs, "tools": tool_names,
                **({"history_ranges": request_window.history_ranges} if request_window is not None else {}),
            })
            # 执行前登记模型与未知费用，运行中也能查询该条明细。
            limits = turn_limits(meter, self.step_source, model_id, model_spec, reserve=reserve, generation=generation)
            if budget is not None:
                limits["context_budget"] = budget
            if use_id is not None:
                limits["model"]["use_id"] = use_id
            model_call = {"model": name, "base_url": base_url, "requests": []}
            if request.tool_choice:
                model_call["tool_choice"] = request.tool_choice
            self.report_usage(operation, owner, call, kind="chat", cost_usd=None, reported=False,
                              input_tokens=None, output_tokens=None, model_call=model_call, limits=limits)

            def record_request(model_name, url):
                if previews:
                    model_call["candidate_images"] = previews.report()
                if url is not None and images and images.delivery:
                    model_call["photo_delivery"] = images.delivery
                model_call["model"] = model_name
                if url is not None:
                    model_call["requests"].append({"model": model_name, "url": url})
                try:
                    self.store.record_model_call(operation, owner, call, model_call)
                except Exception:
                    runtime_log("ERROR", "LOG_GAP", "模型请求地址未记录", component="host.metering",
                                operation_id=operation, owner=owner, call_id=call, tags=["host.log_gap"])

            try:
                with observe_model_requests(record_request), candidate_image_request(previews):
                    response = handler(request)
            except (APIConnectionError, APIStatusError) as error:
                if not isinstance(model_spec.factory, CompatibleChatFactory) or model_spec.factory.single_request:
                    raise
                if isinstance(error, APITimeoutError):
                    raise HostError("model_timeout", "模型请求超时，远端结果和费用可能未知", 504) from error
                if isinstance(error, APIConnectionError):
                    raise HostError("model_connection", "未收到模型服务响应，请检查连接", 502) from error
                if error.status_code in (401, 403):
                    raise HostError("model_authentication", "请检查模型凭据和访问权限", 502) from error
                if error.status_code == 429:
                    raise HostError("model_rate_limit", MODEL_RATE_LIMIT, 502) from error
                if error.status_code == 503:
                    raise HostError("model_service_unavailable", MODEL_SERVICE_UNAVAILABLE, 502) from error
                raise HostError("model_rejected", f"模型服务拒绝请求（HTTP {error.status_code}）", 502) from error

            # 模型已返回后立即结算，后续工具或发布失败也保留本步用量。
            results = [item for item in response.result if isinstance(item, AIMessage)]
            message = results[-1]
            usage = message.usage_metadata or message.response_metadata.get("partial_usage") or {}
            raw = message.response_metadata.get("token_usage")
            if isinstance(model, ReasoningChatOpenAI) and isinstance(raw, dict):
                # LangChain 将缺报值补为零，账本使用服务商实际给出的字段。
                usage = {**usage, "input_tokens": reported_count(raw.get("prompt_tokens")),
                         "output_tokens": reported_count(raw.get("completion_tokens"))}
            requests = model_call["requests"]
            cost = reported_model_cost(message, requests[-1]["url"] if requests else None)
            model_output = {**previous_step, "messages": [message_io(item) for item in results],
                            "reasoning": reasoning_diagnostic(results)}
            finish_reason = message.response_metadata.get("finish_reason")
            if isinstance(finish_reason, str):
                model_output["finish_reason"] = finish_reason
            reasoning_tokens = (usage.get("output_token_details") or {}).get("reasoning")
            if type(reasoning_tokens) is int and reasoning_tokens >= 0:
                model_call["reasoning_tokens"] = reasoning_tokens
            self.event(operation, owner, "model_output", model_output)
            self.report_usage(operation, owner, call, kind="chat", cost_usd=cost, reported=cost is not None,
                              input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens"),
                              native_result=True, model_call=model_call, limits=limits)
            if isinstance(model, (NativeChatModel, ReasoningChatOpenAI)):
                # 工具子回合把无工具的长度终止交还调用方，以便按自己的事务语义处理。
                if not (stop_at_receipt and finish_reason == "length" and not message.tool_calls
                        and not message.invalid_tool_calls):
                    validate_completion(message, finish_reason)
            calls.requested(call, message)
            if interactive is None:
                self._check_cancel(operation)
            else:
                interactive.observe(message, call)
                response.result = [item.model_copy(update={"id": uuid4().hex}) if isinstance(item, AIMessage)
                                   else item for item in response.result]
            return response

        status, reason = "failed", "execution_error"
        try:
            middleware = [observe, calls.middleware()] if tools else [observe]
            result = execute_turn(messages, model, tools, meter, middleware=middleware,
                                  reserve_steps=reserve, boundaries=interactive.boundaries if interactive else None,
                                  stop_after_tool_at_limit=stop_at_receipt)
        except ModelStepLimitError:
            reason = "step_limit"
            raise
        except HostError as error:
            status = "cancelled" if error.code == "operation_cancelled" else "failed"
            reason = error.code
            raise
        else:
            status, reason = "completed", result.reason
            return result.messages, calls.tool_call_by_receipt_id
        finally:
            calls.flush()
            if previous_step is not None:
                self.event(operation, owner, "model_step_finished", {
                    **previous_step, "decision": "finish" if status == "completed" else "stop", "reason": reason,
                })
            self.event(operation, owner, "turn_execution_finished", {
                "execution_id": execution_id, "status": status, "reason": reason,
            })

    def _session(self, session):
        if not self.store.has_session(session):
            raise HostError("session_missing", "时间线不存在", 404)

    def delete_session(self, operation):
        if not self.interactive.delete_session(operation.session):
            raise HostError("session_missing", "伴侣不存在或已删除", 404)
        self.event(operation.id, "host", "session_deleted", {"session_id": operation.session})
        self.event_turns._desktop("desktop_settings")
        self.notify(operation, "session_deleted", {})
        return {"operation_id": operation.id, "session_id": operation.session, "model_calls": 0}

    def _model_for(self, role_name, snapshot, *, preview=False):
        if role_name == "native":
            return NATIVE_ROLE, *snapshot.resolve(DEFAULT_USE, preview=preview), DEFAULT_USE
        owner, sep, key = role_name.partition(".")
        plugin = self.plugins.active.get(owner)
        if not sep or plugin is None or key not in plugin.registry.roles:
            raise HostError("role_missing", "角色当前不可用", 404)
        role = plugin.registry.roles[key]
        if role.model_use is not None:
            use_id = f"{owner}.{role.model_use}"
            return role, *snapshot.resolve(use_id, preview=preview), use_id
        if role.model in (None, BOOT_MODEL):
            return role, *snapshot.resolve(DEFAULT_USE, preview=preview), DEFAULT_USE
        return role, *self._model_spec(owner, role.model, snapshot, preview=preview), None

    def chat_model(self, session):
        with self.chat_model_lock:
            self._session(session)
            return chat_model_state(self.models.snapshot(), self.store.chat_model_preference(session))

    def select_chat_model(self, operation, selection):
        session = operation.session
        with self.chat_model_lock:
            self._session(session)
            snapshot = self.models.snapshot()
            saved = self.store.chat_model_preference(session)
            if selection.revision != saved["revision"] or selection.catalog_revision != snapshot.saved.revision:
                raise HostError("chat_model_conflict", "模型选择已更新，请重新选择", 409)
            model_id = selection.model_id or snapshot.selected(DEFAULT_USE) or None
            if selection.model_id is not None or selection.effort is not None:
                ensure_candidate(snapshot, model_id)
            effective_reasoning(snapshot.reasoning(model_id), selection.effort)
            preference = {"revision": selection.revision + 1, "model_id": selection.model_id,
                          "effort": selection.effort, "effort_model_id": model_id if selection.effort else None}
            if not self.store.set_chat_model_preference(session, **preference):
                raise HostError("session_missing", "时间线不存在", 404)
            state = chat_model_state(snapshot, preference)
        self.event(operation.id, "host", "chat_model_selected", {"model_id": model_id, "effort": selection.effort})
        return {"operation_id": operation.id, "model_calls": 0, **state}

    def chat_model_for(self, role_name, snapshot, preference, *, preview=False):
        if role_name != "native":
            return (*self._model_for(role_name, snapshot, preview=preview), None)
        model_id = selected_model(snapshot, preference)
        if preference["model_id"] is None:
            _, model_id, spec, use_id = self._model_for(role_name, snapshot, preview=preview)
        else:
            try:
                ensure_candidate(snapshot, model_id)
                spec = snapshot.options[model_id].model
            except HostError:
                if not preview:
                    raise
                spec = Model(snapshot.boot.factory, False)
            use_id = None
        reasoning = effective_reasoning(snapshot.reasoning(model_id), selected_effort(preference, model_id)) if spec.available else None
        return NATIVE_ROLE, model_id, spec, use_id, reasoning

    def _model_spec(self, owner, model_id, snapshot, *, preview=False):
        if model_id in (None, BOOT_MODEL):
            return snapshot.resolve(DEFAULT_USE, preview=preview)
        plugin = self.plugins.active.get(owner)
        key = model_id.removeprefix(owner + ".")
        if plugin is None or key not in plugin.registry.models:
            raise HostError("model_missing", "所选模型当前不可用", 404)
        return f"{owner}.{key}", plugin.registry.models[key]

    def list_models(self, owner):
        _, default = self.models.snapshot().resolve(DEFAULT_USE, preview=True)
        models = [(BOOT_MODEL, default)]
        plugin = self.plugins.active.get(owner)
        if plugin:
            models.extend((f"{owner}.{key}", model) for key, model in plugin.registry.models.items())
        return [{"id": model_id, "available": model.available} for model_id, model in models]

    def interactive_roles(self, roles, snapshot):
        roles = [{"id": "native", "title": NATIVE_ROLE.title}, *roles]
        for role in roles:
            try:
                _, model_id, spec, _ = self._model_for(role["id"], snapshot, preview=True)
                role["interactive"] = interactive_capability(model_id, spec)
                role["model_name"] = (snapshot.options[model_id].name if model_id in snapshot.options else
                                      spec.title or model_id) if spec.available else None
            except HostError as error:
                role["interactive"] = {"available": False, "model_id": None, "reason": error.code}
        return roles

    def change_models(self, operation, change):
        with self.chat_model_lock:
            result = self.models.change(change, self.store.chat_model_references)
        self.event(operation.id, "host", "model_config_saved", {"action": change.action, **result})
        return {"operation_id": operation.id, **result, "model_calls": 0}

    def connection_catalog(self, operation, connection_id, revision, *, test):
        entries = []

        def read():
            nonlocal entries
            started = monotonic()
            connection = self.models.connection(connection_id, revision)
            url = directory_url(connection.base_url)
            self.event(operation.id, "host", "model_catalog_requested", {
                "connection_id": connection_id, "revision": revision, "url": url,
                "mode": "test" if test else "list", "fake": self.models.fake,
            })
            root = self.models.credentials.directory(connection.base_url, connection.api_key_env)
            entries, more = read_directory(root, connection, url, fake=self.models.fake,
                                           instance_key=root != self.models.project)
            return {"operation_id": operation.id, "connection_id": connection_id, "revision": revision,
                    "model_count": len(entries), "has_more": more, "model_calls": 0, "fake": self.models.fake,
                    "duration_ms": round((monotonic() - started) * 1000)}

        receipt = self.operate(operation, read)
        return receipt if test else {**receipt, "models": entries}

    def test_model(self, operation, model_id, revision):
        started = monotonic()
        plan = self.models.test_plan(model_id, revision, self.model_test_max_output_tokens)
        self.event(operation.id, "host", "model_test_started", {
            "model_id": model_id, "revision": revision, "max_output_tokens": plan["max_output_tokens"],
        })
        spec = self.models.test_model(plan)
        meter = Metering(plan["max_calls"])
        try:
            try:
                model = spec.factory()
            except ValueError as error:
                raise HostError("model_configuration", str(error), 409) from error
            output, _ = self._run(operation.id, [HumanMessage(content=plan["text"])], model,
                                  [], meter, "host", model_id, spec,
                                  generation=effective_generation(None, spec, plan.get("reasoning")))
        except AuthenticationError as error:
            raise HostError("model_test_authentication", "服务商拒绝了凭据", 502) from error
        except APITimeoutError as error:
            raise HostError("model_test_timeout", "模型请求超时，远端结果和费用可能未知", 504) from error
        except APIConnectionError as error:
            raise HostError("model_test_connection", "未收到服务商响应，请检查连接", 502) from error
        except APIStatusError as error:
            if error.status_code == 429:
                raise HostError("model_test_rate_limit", MODEL_RATE_LIMIT, 502) from error
            if error.status_code == 503:
                raise HostError("model_test_rejected", MODEL_SERVICE_UNAVAILABLE, 502) from error
            raise HostError("model_test_rejected", "服务商拒绝了模型请求", 502) from error
        finally:
            self.models.release(spec)
        usage = self.store.operation(operation.id)["usage"][-1]
        return {"operation_id": operation.id, "model_id": model_id, "revision": revision,
                "model_calls": meter.model_calls, "has_text": any(item.text.strip() for item in output),
                "cost_usd": usage["cost_usd"], "input_tokens": usage["input_tokens"],
                "output_tokens": usage["output_tokens"], "duration_ms": round((monotonic() - started) * 1000)}

    def _runner(self, operation, meter, snapshot, default_id, default, *, reserve=0, default_use=None):
        instances = {}

        def instance(model_id, spec):
            if not spec.available:
                raise HostError("model_configuration", "所选模型当前不可用", 409)
            if model_id not in instances:
                try:
                    instances[model_id] = spec.factory()
                except ValueError as error:
                    if spec is self.model or spec.source is not None:
                        raise HostError("model_configuration", str(error), 409) from error
                    raise
            return instances[model_id]

        def execute(messages, owner, model_id, *, use=None, tools=None, max_steps=None):
            self._check_cancel(operation.id)
            if meter.model_calls >= meter.max_model_steps - reserve:
                raise HostError("step_limit", "当前回合已无额外模型步骤", 409)
            use_id = None
            if use is not None:
                use_id = f"{owner}.{use}"
                key, spec = snapshot.resolve(use_id)
            elif model_id is None:
                use_id = default_use
                key, spec = default_id, default
            else:
                use_id = DEFAULT_USE if model_id == BOOT_MODEL else None
                key, spec = self._model_spec(owner, model_id, snapshot)
            if operation.path == "event_reply" and key != default_id:
                raise HostError("event_model_forbidden", "事件回合没有授权此模型", 403)
            private = tools or []
            keep = reserve
            window = None
            if max_steps is not None:
                if private and "tools" not in spec.capabilities:
                    raise HostError("tool_capability_required", "所选用途需支持工具", 409)
                if (not all(isinstance(tool, BaseTool) for tool in private)
                        or len(set(tool.name for tool in private)) != len(private)):
                    raise HostError("invalid_subturn_tools", "子回合工具无效或重名", 422)
                keep = max(reserve, meter.max_model_steps - meter.model_calls - max_steps)
                limits = turn_limits(meter, self.step_source, key, spec)["model"]
                window = RequestWindow.create(limits, None, [convert_to_openai_tool(t) for t in private],
                                              [], {}, None, "")
            reasoning = effective_reasoning(snapshot.reasoning(key), None)
            output, _ = self._run(operation.id, messages, instance(key, spec), private, meter, owner, key, spec,
                                  generation=effective_generation(None, spec, reasoning), reserve=keep, use_id=use_id, tool_owners={t.name: owner for t in private},
                                  request_window=window, stop_at_receipt=bool(private), event_subturn=operation.path == "event_reply")
            return output

        execute.snapshot = snapshot
        return instance, execute

    def turn_policy(self, session):
        self._session(session)
        saved = self.store.turn_policy(session)
        if saved is None:
            return {"policy": None, "option": None, "title": "基础编排", "status": "base"}
        try:
            return resolve_policy(self, session, saved).view()
        except HostError as error:
            return {**saved, "title": None, "status": "unavailable", "code": error.code}

    def select_turn_policy(self, operation, selection):
        self._session(operation.session)
        selected = resolve_policy(self, operation.session, selection.model_dump(), operation=operation.id)
        if not self.store.set_turn_policy(operation.session, selection.policy, selection.option):
            raise HostError("session_missing", "时间线不存在", 404)
        details = {"policy": selection.policy, "option": selection.option}
        self.event(operation.id, "host", "turn_policy_selected", details)
        return {"operation_id": operation.id, "model_calls": 0, **details,
                "title": selected.settings.title if selected else "基础编排"}

    def turn_catalog(self, session, role, delivery):
        active = dict(self.plugins.active)
        generation = None
        if session:
            self._session(session)
            with self.chat_model_lock:
                snapshot = self.models.snapshot()
                preference = self.store.chat_model_preference(session)
                _, _, model, _, _ = self.chat_model_for(role, snapshot, preference, preview=True)
                generation = sorted(model.generation) if model.available else None
        return {"facts": describe(available_sources(active, session, role, delivery)),
                "materials": list_sources(active, session, role), "generation": generation, "delivery": delivery}

    def material_sources(self, session, role):
        self._session(session)
        return list_sources(dict(self.plugins.active), session, role)

    def read_plugin_page(self, name, session, resource=None):
        if session is not None:
            self._session(session)
        plugin = self.plugins.active.get(name)
        reader = plugin.registry.page_readers.get("resource" if resource is not None else "read") if plugin else None
        if reader is None:
            raise HostError("page_data_missing", "页面的只读数据当前不可用", 404)
        try:
            context = Context(self, plugin, None, session, None, "page_data", readonly=True)
            result = reader(context, resource) if resource is not None else reader(context)
            encode(result)
        except HostError:
            raise
        except Exception as error:
            raise HostError("page_data_failed", "插件页面数据读取失败", 500) from error
        return result

    def quote_target(self, session, target, vision=None):
        if target is None:
            return None
        if not self.plugins.quote_action():
            raise HostError("quote_unavailable", "引用功能未启用", 409)
        rows = self.store.history(session, target)
        if not rows:
            raise HostError("quote_target_missing", "引用的消息不存在", 404)
        row = rows[0]
        return self.display_quote(session, row, for_model=True, vision=vision)

    def display_quote(self, session, target, *, for_model=False, vision=None):
        message = {**target, "session": session}
        parts = self.render_parts(message, "display")
        if for_model:
            parts = image_inputs.projected_parts(self, session, parts, vision)
        return {"id": target["id"], "role": target["role"],
                "parts": [{"kind": p["kind"], "content": p["content"]} for p in parts]}

    def preview(self, session, text, role_name, assembly=None, delivery="synchronous", *, reply_to=None, image_ref=None):
        self._session(session)
        raw_input = text
        image = image_inputs.resolve(self, session, image_ref)
        if delivery == "interactive":
            config = self.interactive.configuration(session, role_name, preview=True, assembly=assembly)
            text = image_inputs.model_input(self, session, text, image, config.model.vision)
            input_quote = self.quote_target(session, reply_to, config.model.vision)
            plan = self.interactive.prepare(session, None, text, config, Metering(self.max_steps), None,
                                            preview=True, input_quote=input_quote, raw_input=raw_input).plan
            if config.use_id is not None:
                plan["model"].update(use_id=config.use_id, status=config.snapshot.status(config.use_id))
            return plan
        with self.chat_model_lock:
            snapshot = self.models.snapshot()
            preference = self.store.chat_model_preference(session)
            role, model_id, spec, use_id, reasoning = self.chat_model_for(role_name, snapshot, preference, preview=True)
        text = image_inputs.model_input(self, session, text, image, spec.vision)
        input_quote = self.quote_target(session, reply_to, spec.vision)
        selection = self.store.turn_policy(session) if assembly is None else assembly.model_dump()
        selected = resolve_policy(self, session, selection, draft=assembly.draft if assembly else None, role_id=role_name)
        generation = effective_generation(selected, spec, reasoning)
        prepared = prepare_turn(
            self, session, None, text, role_name, role, model_id, spec, Metering(self.max_steps), None,
            preview=True, policy=selected, generation=generation, input_quote=input_quote, raw_input=raw_input)
        if use_id is not None:
            prepared.plan["model"]["use_id"] = use_id
            prepared.plan["model"]["status"] = snapshot.status(use_id)
        return prepared.plan

    def send_synchronous(self, operation, text, role_name, *, expect_basic=False, reply_to=None, image_ref=None):
        if self._closing.is_set():
            raise HostError("host_stopping", "宿主正在退出", 503)
        prior = self.interactive.store.claim_synchronous(operation.session, operation.id, operation.path, reply_to, image_inputs.identity(image_ref), text)
        if isinstance(prior, str):
            with self.interactive._lock, self.chat_model_lock:
                snapshot = self.models.snapshot()
                preference = self.store.chat_model_preference(operation.session)
                _, model_id, spec, _, _ = self.chat_model_for(role_name, snapshot, preference)
                if expect_basic and interactive_capability(model_id, spec)["available"]:
                    raise HostError("chat_delivery_changed", "聊天模式已更新，请重发这条消息", 409)
                image = image_inputs.resolve(self, operation.session, image_ref)
                image_inputs.model_input(self, operation.session, text, image, spec.vision)
                self.quote_target(operation.session, reply_to, spec.vision)
                selected = resolve_policy(self, operation.session, self.store.turn_policy(operation.session),
                                          role_id=role_name)
                if expect_basic:
                    reply_delivery(selected, can_send_text=False)
                interrupted = prior
                prior = self.interactive.store.claim_synchronous(operation.session, operation.id, operation.path,
                            reply_to, image_inputs.identity(image_ref), text, preflight=True)
                if not prior:
                    self.interactive.wake_cancelled(interrupted)
        if prior is not None:
            return prior
        try:
            return self.operate(operation, lambda: self.send(operation, text, role_name, expect_basic=expect_basic,
                                                             reply_to=reply_to, image_ref=image_ref), cancellable=True)
        finally:
            self.interactive.store.release_synchronous(operation.session, operation.id)
            self.interactive.clear_model(operation.id)

    def send(self, operation, text, role_name, *, expect_basic=False, reply_to=None, image_ref=None):
        self._session(operation.session)
        image = image_inputs.resolve(self, operation.session, image_ref)
        self._check_cancel(operation.id)
        with self.chat_model_lock:
            snapshot = self.models.snapshot()
            preference = self.store.chat_model_preference(operation.session)
            role, model_id, spec, use_id, reasoning = self.chat_model_for(role_name, snapshot, preference)
            if expect_basic and interactive_capability(model_id, spec)["available"]:
                raise HostError("chat_delivery_changed", "聊天模式已更新，请重发这条消息", 409)
        model_text = image_inputs.model_input(self, operation.session, text, image, spec.vision)
        input_quote = self.quote_target(operation.session, reply_to, spec.vision)
        self.interactive.bind_model(operation.id, snapshot.chat_option(model_id), reasoning)
        self.event(operation.id, "host", "turn_input_accepted", {"session_id": operation.session,
                   **({"reply_to_message_id": reply_to} if reply_to else {})})
        selected = resolve_policy(self, operation.session, self.store.turn_policy(operation.session),
                                  operation=operation.id, role_id=role_name)
        if expect_basic:
            reply_delivery(selected, can_send_text=False)
        generation = effective_generation(selected, spec, reasoning)
        meter = Metering(self.max_steps)
        instance, subturn = self._runner(operation, meter, snapshot, model_id, spec, reserve=MAIN_STEP_RESERVE,
                                         default_use=use_id)
        model = instance(model_id, spec)
        self.event(operation.id, "host", "turn_model_bound", {"role_id": role_name, "model_id": model_id, "use_id": use_id})

        with turn_execution(subturn) as bind_runner:
            prepared = prepare_turn(
                self, operation.session, operation.id, model_text, role_name, role, model_id, spec, meter, bind_runner,
                policy=selected, generation=generation, input_quote=input_quote, raw_input=text)
            if image:
                media_id = image.payload["media_id"]
                prepared.images.current[media_id] = image.payload["bytes"]
                prepared.images.queue(image_inputs.user_parts(text, image), "input")
            if reply_to and spec.vision and spec.vision.mode == "user":
                quoted = self.store.history(operation.session, reply_to)[0]
                prepared.images.queue(quoted["parts"], "input", quoted=True)
            owners = {item["tool_id"]: item["owner"] for item in prepared.plan["tools"]}
            self.event(operation.id, "host", "turn_started", {"role": role_name, "tool_count": len(prepared.tools)})
            output, tool_call_by_receipt_id = self._run(
                operation.id, prepared.messages, model, prepared.tools, meter, "host", model_id, spec, tool_owners=owners,
                use_id=use_id, generation=generation, images=prepared.images, policy_state=prepared.policy_state, request_window=prepared.window)
        original = "\n".join(message.text for message in output if isinstance(message, AIMessage))

        tool_media = {}

        def collect_media(part, index, receipt):
            image_inputs.validate_source(part, owners.get(receipt.name))
            call = tool_call_by_receipt_id.get(receipt.id)
            if call is not None and part.kind in MEDIA_TYPES:
                tool_media.setdefault(call, []).append(index)

        parts = collect_parts(output, kinds=PARTS, on_part=collect_media)
        self._validate_parts(parts)
        parts = [PartDraft("text", self.transform("before_store", part.content, prepared.contexts))
                 if part.kind == "text" else part for part in parts]
        if not parts or not any(part.content.strip() for part in parts):
            if reasoning and reasoning["enabled"] and output and output[-1].response_metadata.get("finish_reason") == "length":
                raise HostError("reply_output_limit", "达到输出上限，模型未返回可发布内容", 502)
            raise HostError("empty_reply", "模型没有返回可发布内容", 502)

        # 提交成功后才发发布通知，停止窗口在提交开始前关闭。
        self._close_cancellation(operation.id)
        published = self.store.publish(operation.id, operation.session, text, original, parts,
                                       tool_media=tool_media.items(), reply_to=reply_to, image=image)
        for identifier in (published["user_id"], published["assistant_id"]):
            self.notify_stored(operation, identifier, operation.id, turn=prepared.turn)
        self.event(operation.id, "host", "reply_published", published)
        self.notify(operation, "reply_published", {**published, "user_ids": [published["user_id"]],
                                                   "assistant_ids": [published["assistant_id"]]}, turn=prepared.turn)
        return {"operation_id": operation.id, **published}

    def _validate_parts(self, parts):
        for part in parts:
            if not isinstance(part, PartDraft) or part.kind not in PARTS or not isinstance(part.content, str):
                raise HostError("invalid_publication", "发布部件无效")
            if part.kind in MEDIA_TYPES:
                payload = part.payload
                if (not part.content.strip() or payload.get("mime") not in MEDIA_TYPES[part.kind]
                        or not isinstance(payload.get("bytes"), bytes) or not payload["bytes"]):
                    raise HostError("invalid_publication", "发布媒体无效")

    def transform(self, stage, text, contexts, *, interactive=False):
        for owner, context in contexts.items():
            for key, (when, handler, live) in context._plugin.registry.transforms.items():
                if context.trigger == "event" and ("transform", key) not in context._plugin.registry.event_extensions:
                    continue
                if stage != when or (interactive and not live):
                    continue
                try:
                    candidate = handler(context, text)
                    if not isinstance(candidate, str):
                        raise TypeError("正文转换须返回字符串")
                except Exception as error:
                    if stage == "before_store":
                        if interactive:
                            self.failure(context.operation_id, owner, f"transform_failed.{key}", error)
                            raise HostError("publication_transform_failed", "逐泡正文转换失败") from error
                        raise
                    self.failure(context.operation_id, owner, f"transform_failed.{key}", error,
                                 tags=("host.fallback", "host.degraded"))
                else:
                    text = candidate
        return text

    def display_messages(self, messages):
        rows = [self.render(message, "display") for message in messages]
        photos = {part["media_id"]: row for row in rows if row["role"] == "user"
                  for part in row["parts"] if part["kind"] == "image"
                  and part.get("media_id") and not part.get("image_ref")}
        if photos:
            for media, receipt in self.store.photo_deliveries(photos).items():
                photos[media]["photo_delivery"] = receipt
        return rows

    def render(self, message, stage):
        """为已保存的 message 计算 stage 的文本副本，保留持久原文和引用。"""
        result = {**message, "parts": self.render_parts(message, stage)}
        if stage == "display" and "reply_to" in message:
            result["reply_to"] = self.display_quote(message["session"], message["reply_to"])
        return result

    def render_parts(self, message, stage):
        contexts = {owner: Context(self, plugin, message["operation"], message["session"], None, stage,
                                   message_id=message["id"], readonly=True)
                    for owner, plugin in self.plugins.active.items()}
        return [
            {**part, "content": self.transform(stage, part["content"], contexts)}
            if part["kind"] == "text" else part for part in message["parts"]
        ]

    def tool_page(self, **filters):
        page = self.store.tool_page(**filters)
        for entry in page["items"]:
            plugin = self.plugins.active.get(entry["owner"])
            tool_id = entry["tool"].removeprefix(entry["owner"] + "__")
            callbacks = plugin.registry.tool_views.get(tool_id) if plugin and tool_id in plugin.registry.tools else None
            generic = {"title": entry["tool"], "summary": (entry["result"] or {}).get("summary")}
            entry["call_view"] = {"title": entry["tool"], "summary": None}
            entry["view"] = generic
            if not callbacks:
                continue
            snapshot = encode({key: value for key, value in entry.items() if key not in {"view", "call_view"}})
            pending = entry["status"] in {"requested", "running"}
            stages = [("call_view", callbacks[0])]
            if not pending:
                stages.append(("view", callbacks[1]))
            for key, handler in stages:
                try:
                    candidate = handler(json.loads(snapshot))
                    if not isinstance(candidate, dict):
                        raise TypeError("工具展示须返回 JSON 对象")
                    encode(candidate)
                    entry[key].update(candidate)
                except Exception as error:
                    runtime_log("WARN", "TOOL_VIEW_FALLBACK", "使用通用工具视图", component="host.tool_view",
                                operation_id=entry["operation_id"], owner=entry["owner"], tool_call_id=entry["id"],
                                error_type=type(error).__name__, tags=["host.fallback"])
            if pending:
                entry["view"] = entry["call_view"]
        return page

    def rename_session(self, operation, name):
        session = self.store.rename_session(operation.session, name)
        if session is None:
            raise HostError("session_missing", "时间线不存在", 404)
        self.event(operation.id, "host", "session_renamed", {"session_id": operation.session, "name": name})
        return {"operation_id": operation.id, **session}

    @contextmanager
    def plugin_execution(self, operation: Operation, plugin: ActivePlugin, mode: str, *,
                         message_id: str | None = None, snapshot: ModelSnapshot | None = None) -> Iterator[Context]:
        """为一次独立回调绑定模型和用量，回调结束即收回执行入口。"""
        if snapshot is None:
            snapshot = self.models.snapshot()
        _, runner = self._runner(operation, Metering(self.max_steps), snapshot,
                                 *snapshot.resolve(DEFAULT_USE, preview=True), default_use=DEFAULT_USE)
        context = Context(self, plugin, operation.id, operation.session, runner, mode, message_id=message_id)
        try:
            yield context
        finally:
            context._set_model_runner(None)

    def action(self, operation, name, message):
        self._session(operation.session)
        self._target_message(operation.session, message)
        owner, sep, key = name.partition(".")
        plugin = self.plugins.active.get(owner)
        if not sep or plugin is None or key not in plugin.registry.actions:
            raise HostError("action_missing", "插件动作当前不可用", 404)
        with self.plugin_execution(operation, plugin, "action", message_id=message) as context:
            result = plugin.registry.actions[key].invoke(context, message)
        return {"operation_id": operation.id, "result": result}

    def _target_message(self, session, message):
        if not self.store.history(session, message):
            raise HostError("message_missing", "消息已删除或不属于该时间线", 404)

    def transcriber(self, provider):
        owner, _, name = provider.partition(".")
        plugin = self.plugins.active.get(owner)
        spec = plugin.registry.transcribers.get(name) if plugin else None
        if spec is None:
            raise HostError("transcriber_missing", "语音转写插件当前不可用", 404)
        return plugin, spec

    def transcribe(self, operation, provider, audio, mime, *, upload_target=None, confirm_upload=False):
        self._session(operation.session)
        plugin, spec = self.transcriber(provider)
        details = {"provider": provider, "mime": mime, "bytes": len(audio)}
        if upload_target is not None and upload_target != spec.upload_target:
            raise HostError("transcription_target_changed", "接收方已变化，请刷新后重新选择", 409)
        if spec.upload_target:
            if not upload_target or (not confirm_upload and self.transcriptions.read().get(provider) != spec.upload_target):
                raise HostError("transcription_confirmation_required", "请确认向所选服务发送本段录音", 409)
            details.update(upload_target=spec.upload_target, authorization="once" if confirm_upload else "persistent")
        with self.plugin_execution(operation, plugin, "transcription") as context:
            self._check_cancel(operation.id)
            self.event(operation.id, plugin.id, "transcription_received", details)
            text = spec.handler(context, audio, mime)
        if not isinstance(text, str) or not text.strip():
            raise HostError("speech_not_recognized", "没有识别到文字", 422)
        self._session(operation.session)
        return {"operation_id": operation.id, "text": text.strip()}

    def command(self, operation, name, arguments, message, *, confirm_basis=False):
        owner, sep, key = name.partition(".")
        plugin = self.plugins.active.get(owner)
        spec = plugin.registry.commands.get(key) if sep and plugin else None
        if spec is None:
            raise HostError("command_missing", "插件命令当前不可用", 404)
        if ((spec.scope == "global") != (operation.session is None)
                or (spec.scope == "message") != (message is not None)):
            raise HostError("command_target_invalid", "命令需要与登记范围匹配的目标")
        if operation.session:
            self._session(operation.session)
        if message:
            self._target_message(operation.session, message)
        if spec.validator and not spec.validator.is_valid(arguments):
            raise HostError("command_arguments_invalid", "参数不符合插件登记的命令 schema", 422)
        self._check_cancel(operation.id)
        if spec.control:
            context = Context(self, plugin, operation.id, operation.session, None, "control")
            context._confirmed_basis = confirm_basis
            execution = nullcontext(context)
        else:
            execution = self.plugin_execution(operation, plugin, "command", message_id=message)
        with execution as context:
            self.event(operation.id, owner, "command_invoked", {"command": key, "scope": spec.scope,
                                                                "message_id": message})
            try:
                result = spec.handler(context, arguments)
            finally:
                if spec.control:
                    context._confirmed_basis = False
                    context._readonly = True
        self._check_cancel(operation.id)

        if isinstance(result, dict) and "publish" in result:
            if spec.control:
                raise HostError("control_publication_forbidden", "控制命令不能发布消息", 403)
            payload = result["publish"]
            if not operation.session or not isinstance(payload, dict) or not isinstance(payload.get("parts"), (list, tuple)):
                raise HostError("invalid_publication", "发布须指定当前会话及部件")
            parts = payload["parts"]
            self._validate_parts(parts)
            for part in parts:
                image_inputs.validate_source(part, owner)
            result = {key: value for key, value in result.items() if key != "publish"}
            encode(result)
            original = "\n".join(part.content for part in parts if part.kind == "text")
            if not parts or not any(part.content.strip() for part in parts):
                raise HostError("invalid_publication", "发布须包含可读内容")
            self._close_cancellation(operation.id)
            published = self.store.publish(operation.id, operation.session, None, original, parts,
                                           command_result=result)
            result["publish"] = published
            self.notify_stored(operation, published["message_id"], None)
            self.event(operation.id, owner, "command_published", published)
        return {"operation_id": operation.id, "result": result}

    def page_state(self, name, session):
        plugin = self.plugins.active.get(name)
        if plugin is None or not plugin.manifest.frontend:
            raise HostError("page_missing", "插件页面当前不可用", 404)
        self._session(session)
        data = None
        if "plugin_storage" in plugin.manifest.requires:
            data = PluginStorage(self.root, plugin.id, readonly=True).get(f"page:{session}")
        return {"session_id": session, "data": data}
