"""宿主发送和预览共用的选择、材料组装及回合快照。"""

from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, field, replace
import json
from types import MappingProxyType

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool, StructuredTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel, ConfigDict
from uuid import uuid4

from .context_window import MaterialProjector, QuoteTarget, RequestWindow, MESSAGE_OVERHEAD, estimate, message_cost
from .models import CompatibleChatFactory, PUBLIC_HISTORY_PREFIX
from .providers import protocol_rules
from .tool_catalog import bind_selected

from harness import Metering, assemble_messages

from .sdk import Context, TurnInput
from .image_inputs import projected_parts
from .visual_inputs import TurnImages
from .store import encode, now
from .prompt_files import DELIVERY, event_prompt
from .prompt_tags import block, material_input, model_text, preview_row
from .turn_policy import assemble_policy, reply_delivery
from .turn_facts import FactRead, FactSnapshot, available_sources, trigger_fact
from .errors import HostError


MAIN_STEP_RESERVE = 1


class StaySilent(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _stay_silent():
    raise RuntimeError("安静结束须由事件回合处理")


STAY_SILENT = StructuredTool(
    name="stay_silent", args_schema=StaySilent, func=_stay_silent,
    description="本轮还没有发送消息时，单独调用以保持安静并结束本轮。无需参数。",
)


def uses_public_history(model, generation):
    reasoning = (generation or {}).get("reasoning") or {}
    if not isinstance(model.factory, CompatibleChatFactory):
        return False
    rules = protocol_rules(model.factory.protocol)
    if rules.native_api or rules.replay == "signatures":
        return True
    return rules.replay == "required_content" and reasoning.get("enabled") is not False


@dataclass(frozen=True)
class Turn:
    """插件可查询的当前回合有效值。"""

    session_id: str
    operation_id: str | None
    role_id: str
    model_id: str
    mode: str
    input: str | None
    tools: tuple
    _meter: Metering = field(repr=False)
    _step_source: str = field(repr=False)
    _model: object = field(repr=False)
    _generation: dict | None = field(default=None, repr=False)
    now: str = ""
    input_created_at: str | None = None
    trigger: str = "normal"

    @property
    def vision(self):
        return self._model.vision

    @property
    def limits(self):
        return turn_limits(self._meter, self._step_source, self.model_id, self._model, reserve=MAIN_STEP_RESERVE,
                           generation=self._generation)


@dataclass(frozen=True)
class PreparedTurn:
    turn: Turn
    plan: dict
    messages: list[BaseMessage]
    tools: list[BaseTool]
    contexts: dict[str, Context]
    policy_state: tuple | None = None
    window: RequestWindow | None = None
    images: TurnImages | None = None
    reply_instruction: SystemMessage | None = None


def model_limits(step_source, model_id, model):
    fields = {key: model.limits.get(key) if model else None for key in
              ("input_token_budget", "max_output_tokens", "context_window_tokens")}
    source = (model and model.source) or (step_source.partition(":")[0] if model_id == "configured" else model_id)
    sources = {key: source if value is not None else None for key, value in fields.items()}
    if model and isinstance(model.factory, CompatibleChatFactory) and model.factory.settings.get("anthropic_default"):
        sources["max_output_tokens"] = "config.toml:harness_host.anthropic_max_output_tokens"
    return {**fields, "sources": sources}


def turn_limits(meter, step_source, model_id, model, *, reserve=0, generation=None):
    limits = {"steps": {"max": meter.max_model_steps, "used": meter.model_calls,
                      "reserved_for_main": reserve, "source": step_source},
            "model": {"model_id": model_id, **model_limits(step_source, model_id, model)}}
    if generation is not None:
        limits["generation"] = generation
        if "max_output_tokens" in generation["values"]:
            limits["model"]["max_output_tokens"] = generation["values"]["max_output_tokens"]
            if generation["sources"]["max_output_tokens"] == "policy":
                limits["model"]["sources"]["max_output_tokens"] = "policy"
    return limits


def materials_from(value, owner, name, has_history_id, *, source=None):
    if value is None or value == "":
        return []
    if isinstance(value, str):
        value = {"text": value, "position": source.position if source else "before_history"}
    items = [value] if isinstance(value, dict) else value
    materials = []
    item_ids = set()
    for item in items:
        text = item["text"]
        position = item.get("position", source.position if source else None)
        sources = item.get("source_message_ids", [])
        if (not isinstance(text, str) or position not in {"before_history", "before_current_input"}
                or (source is not None and position != source.position)
                or not isinstance(sources, (list, tuple)) or any(not has_history_id(source) for source in sources)):
            raise ValueError("上下文材料的位置、文本或历史出处无效")
        if text:
            material = {"owner": owner, "id": name, "status": "ready", "text": text,
                        "position": position, "source_message_ids": list(sources)}
            if source:
                item_id = item.get("item_id")
                if item_id is not None:
                    if not isinstance(item_id, str) or not item_id.strip() or item_id in item_ids:
                        raise ValueError("公开材料条目标识缺失或重复")
                    item_ids.add(item_id)
                material.update(source=f"{owner}.{name}", title=source.title, item_id=item_id,
                                readable=source.readable, copyable=source.copyable)
            materials.append(material)
    return materials


@contextmanager
def turn_execution(run_model) -> Iterator[Callable[[Context], None]]:
    """每次授权都登记回收，准备阶段尚未返回 PreparedTurn 时也能释放。"""
    with ExitStack() as cleanup:
        def bind_runner(context: Context) -> None:
            cleanup.callback(context._set_model_runner, None)
            context._set_model_runner(run_model)

        yield bind_runner


def prepare_turn(host, session, operation, text, role_id, role, model_id, model, meter, bind_runner, *,
                 preview=False, policy=None, generation=None, active=None, tool_snapshot=None,
                 prompt_view=None, history_upper=None, history_projection=None,
                 input_message=None, delivery="synchronous", input_quote=None, raw_input=None,
                 trigger="normal", allowed_tools=None, allowed_external=None) -> PreparedTurn:
    """为 host 的 session/operation 组装 text、role 和 model；preview 仅调用只读材料提供方。"""
    # 发送和预览用相同选择条件。预览从登记读取描述，执行才构造工具。
    active = dict(host.plugins.active) if active is None else active
    event = trigger == "event"
    if event and (delivery != "interactive" or any(value is not None for value in (text, input_message, input_quote, raw_input))):
        raise HostError("event_input_invalid", "事件回合只能在没有新输入和引用的即时聊天中启动", 422)
    if tool_snapshot is None:
        revision, layers = host.tool_config.read(session)
        rows = host.tool_config.resolve(revision, layers, session, role_id, delivery, model, operation=operation,
                                        history_upper=history_upper, trigger=trigger, allowed_tools=allowed_tools,
                                        allowed_external=allowed_external)
    else:
        revision, rows = tool_snapshot
    selected = [row for row in rows.values() if row["available"]]
    descriptors = [{"tool_id": row["name"], "owner": row["owner"], "description": row["description"]} for row in selected]
    if event:
        descriptors.append({"tool_id": STAY_SILENT.name, "owner": "host", "description": STAY_SILENT.description})
    snapshot_time = now()
    input_time = (None if event else input_message["created_at"] if input_message is not None else
                  snapshot_time if preview else host.store.operation_started_at(operation))
    turn = Turn(session, operation, role_id, model_id, "chat", text,
                tuple(MappingProxyType(item) for item in descriptors), meter, host.step_source, model, generation,
                now=snapshot_time, input_created_at=input_time, trigger=trigger)
    if history_upper is None:
        history_upper = host.store.history_upper(session)
    contexts = {name: Context(host, plugin, operation, session, None, "chat", turn=turn, readonly=preview,
                              history_upper=history_upper, trigger=trigger)
                for name, plugin in active.items()}
    limits = turn.limits["model"]
    full_facts = any("turn_facts" in plugin.manifest.requires and
                     (plugin.registry.tools or plugin.registry.contexts or plugin.registry.transforms)
                     for plugin in active.values())
    direct = uses_public_history(model, generation)
    def lower_cost(row):
        # A quoted, projected or replayed body can change. Only count its guaranteed message overhead.
        if (row.get("reply_to") or row["id"] in (history_projection or {}) or (direct and row["role"] == "assistant")
                or any(part.get("image_ref") for part in row["parts"])):
            return MESSAGE_OVERHEAD
        return MESSAGE_OVERHEAD + estimate("\n".join(part["content"] for part in row["parts"]))

    bounded = policy is None and limits["context_window_tokens"] is not None and not full_facts
    history = host.store.history(session, upper=history_upper, quote_context=True,
                                 suffix_cost=lower_cost if bounded else None,
                                 budget=(limits["context_window_tokens"] or 0) - (limits["max_output_tokens"] or 0))
    for message in history:
        message["parts"] = projected_parts(host, session, message["parts"], model.vision)
    readers = [ctx for owner, ctx in contexts.items() if "turn_facts" in active[owner].manifest.requires]
    if policy and "turn_facts" in policy.context._plugin.manifest.requires:
        readers.append(policy.context)
    if readers or event:
        last_user = next((row for row in reversed(history) if row["role"] == "user"), None)
        if last_user is None and bounded and history:
            # 连续多次无人回话时，最近的用户消息可能在已加载后缀之外。
            with host.store.transaction() as db:
                last_user = db.execute("SELECT created_at FROM messages WHERE session=? AND ordinal<? "
                                       "AND role='user' ORDER BY ordinal DESC LIMIT 1",
                                       (session, history[0]["ordinal"])).fetchone()
        cause = trigger_fact(turn, last_user["created_at"] if last_user else None,
                             history[-1]["created_at"] if history else None)
    if readers:
        def provider_context(plugin):
            reader = Context(host, plugin, operation, session, None, "turn_fact", turn=turn,
                             readonly=True, history_upper=history_upper, trigger=trigger)
            reader._facts = facts
            return reader
        def make_facts():
            snapshot = FactSnapshot(turn, history, available_sources(active, session, role_id, delivery, trigger=trigger),
                                    provider_context, policy.settings.facts if policy else (), cause, input_message)
            if raw_input is not None:
                snapshot.native["host.current_input"]["raw"] = raw_input
            for reader in readers:
                reader._facts = snapshot
            return snapshot

        facts = make_facts()

    images = TurnImages(host, session, model.vision)
    tools = []
    schemas = [row["wire"] for row in selected]
    if event:
        schemas.append(convert_to_openai_tool(STAY_SILENT))
    if not preview:
        def definition_error(definition, error):
            host.failure(operation, definition.owner, "tool_definition_mismatch", error, fields={"tool": definition.name})

        directory = host.tool_config.directory_for(revision)
        tools = bind_selected(directory, selected, contexts, definition_error)
        if (len(tools) != len(selected) and "send_media" in rows and rows["send_media"]["sources"]["enabled"] == "provider"
                and not directory.has_media_source(tool.name for tool in tools)):
            tools = [tool for tool in tools if tool.name != "send_media"]
        if event:
            tools.append(STAY_SILENT.model_copy())
        by_name = {tool.name: tool for tool in tools}
        if "read_chat_image" in by_name:
            by_name["read_chat_image"].func = images.read
        for item in descriptors:
            if item["tool_id"] in by_name:
                item["description"] = by_name[item["tool_id"]].description
        if len(tools) != len(descriptors):
            descriptors = [item for item in descriptors if item["tool_id"] in by_name]
            turn = replace(turn, tools=tuple(MappingProxyType(item) for item in descriptors))
            for context in contexts.values():
                context._turn = turn
            if readers:
                facts = make_facts()
        schemas = [convert_to_openai_tool(tool) for tool in tools]
        host.event(operation, "host", "turn_tools_resolved",
                   {"tool_count": len(tools), "revision": revision, "definitions": schemas})
        for context in contexts.values():
            bind_runner(context)

    if readers and policy:
        for dep in policy.settings.facts:
            result = facts.read(FactRead(id=dep.id, version=dep.version))
            if dep.required and result["status"] != "ready":
                reason = result.get("reason", result.get("code", ""))
                owner = dep.declared_by or policy.settings.title
                detail = {"source": "当前不可用", "version": "版本不符", "fact_provider_failed": "来源读取失败"}.get(reason, reason)
                raise HostError("fact_dependency_unavailable", f"「{owner}」需要 {dep.id} v{dep.version} · {detail}", 409) from facts.failures.get(dep.id)
    material_use = policy.settings.material_use if policy is not None else None
    materials, material_projects = collect_turn_materials(
        host, turn, role.system, history, active, contexts, preview=preview,
        material_use=material_use, history_upper=history_upper)
    if not preview:
        host.event(operation, "host", "turn_materials_collected",
                   {"history_count": host.store.history_count(session, history_upper) if bounded else len(history),
                    "loaded_history_count": len(history), "material_count": len(materials)})

    before = [item for item in materials if item["status"] == "ready" and item.get("position") == "before_history"]
    after = [item for item in materials if item["status"] == "ready" and item.get("position") == "before_current_input"]
    pending = [item for item in materials if item["status"] == "pending"]
    plan = {"history_ids": [entry["id"] for entry in history],
            "materials": [{**item, "order": order, **({"text": None} if not item.get("readable", True) else {})}
                          for order, item in enumerate([*before, *after, *pending])],
            "model": {"id": model_id, "available": model.available}, "tools": descriptors, "limits": turn.limits}
    state = None
    project = None
    if event:
        event_text = event_prompt(cause, history[-1]["role"] if history else None)
        current = TurnInput("event", "event", "system", event_text, "宿主事件", source="host.trigger")
        plan["trigger"] = cause
    else:
        current = TurnInput("input", "input", "user", text, "本轮输入")
    origins = {row["id"]: ("history:" + row["id"],) for row in history}
    if policy is not None:
        policy.context._turn = turn
        policy.context._history_upper = history_upper
        if preview and policy.inspect:
            plan["sample"] = facts.read(policy.inspect, sample_limits=host.fact_sample_limits)
        messages, preview_rows, selection, state, origins, project = assemble_policy(
            policy, history, materials, current, preview=preview,
            quoted_input=bool(input_quote or (input_message and input_message.get("reply_to"))))
        if state is not None:
            policy.context._capability("plugin_storage")
        plan.update(policy=policy.view(), **selection)
        if preview:
            plan["messages"] = preview_rows
    else:
        history_messages = [(HumanMessage if entry["role"] == "user" else AIMessage)(
            id=entry["id"], content="\n".join(part["content"] for part in entry["parts"])) for entry in history]
        current_message = (SystemMessage if event else HumanMessage)(
            id=uuid4().hex, content=model_text(current, current.text))
        origins[current_message.id] = (current.ref,)
        material_rows = {}

        def material_messages(items):
            result = []
            for item in items:
                source = material_input(item)
                message = SystemMessage(id=uuid4().hex, content=model_text(source, item["text"]))
                result.append(message)
                if preview:
                    material_rows[message.id] = preview_row(source, message)
            return result

        messages = assemble_messages(current_message, before_history=material_messages(before),
                                     history=history_messages, before_input=material_messages(after))
        if preview:
            rows = []
            for message in messages[:-1]:
                if message.type == "system":
                    rows.append(material_rows[message.id])
                else:
                    role_name = "user" if message.type == "human" else "assistant"
                    entry = TurnInput(f"history:{message.id}", "history", role_name, message.text, "历史")
                    rows.append(preview_row(entry, message))
            rows.append(preview_row(current, current_message))
            plan["messages"] = rows
    if history_projection:
        for message in messages:
            for part in history_projection.get(message.id, ()):
                origins[part.id] = origins[message.id]
        messages = [part for message in messages for part in history_projection.get(message.id, (message,))]
        if preview:
            rows = []
            for row in plan["messages"]:
                projected = history_projection.get(row["ref"].removeprefix("history:"))
                if not projected:
                    rows.append(row)
                elif len(projected) == 1:
                    rows.append({**row, "_message_id": projected[0].id, "role": "user", "text": projected[0].text, "title": "历史发送"})
                else:
                    call, receipt = projected
                    rows.append({**row, "_message_id": call.id, "text": encode(call.tool_calls[0]), "title": "历史发送"})
                    rows.append(dict(asdict(TurnInput("", "tool_result", "tool", receipt.text, "工具回执")), _message_id=receipt.id))
            plan["messages"] = rows
    if project is not None and (material_use is None or material_use.history_projection is None):
        material_projects = ()
    window = RequestWindow.create(turn.limits["model"], policy.settings.context_window_tokens if policy else None,
                                  schemas, history, origins, project, input_time, trigger=trigger,
                                  material_projects=material_projects)
    reply_instruction = None
    if delivery == "interactive":
        names = {s["function"]["name"] for s in schemas}
        mode = reply_delivery(policy, can_send_text="send_text" in names)
        plan["reply_delivery"] = mode
        if mode == "tools":
            reply_instruction = SystemMessage(content=block("delivery", DELIVERY["event_required" if event else "required"]))
        if prompt_view is not None:
            instruction = host.chat_prompt.for_tools(names, view=prompt_view, reply_delivery=mode)
            messages.insert(0, SystemMessage(id=uuid4().hex, content=instruction))
            if preview:
                plan["messages"].insert(0, dict(asdict(TurnInput("host:interactive_reply", "text", "system",
                                                            instruction, "宿主即时聊天指令")), _message_id=messages[0].id))
                plan["delivery"] = "interactive"
            elif event:
                # 首条消息送达后不再提供静默工具。两种指令都从本轮同一份设置快照生成。
                remaining = [s for s in schemas if s["function"]["name"] != STAY_SILENT.name]
                followup = host.chat_prompt.for_tools(names - {STAY_SILENT.name}, view=prompt_view, reply_delivery=mode)
                window.event_followup = (messages[0].model_copy(update={"content": followup}),
                                         estimate(encode(remaining)) if remaining else 0)
    if event and isinstance(model.factory, CompatibleChatFactory) and model.factory.protocol in ("anthropic", "gemini"):
        window.event_protocol = model.factory.protocol
    window.public_history = bool(schemas) and uses_public_history(model, generation)
    window.offer_quotes = delivery == "interactive" and any(
        fn["function"]["name"] == "send_text" and "reply_to" in fn["function"]["parameters"]["properties"]
        for fn in schemas
    )
    if delivery == "interactive":
        last = next((row for row in reversed(history) if row["role"] == "assistant"), None)
        if last:
            refs = {"history:" + row["id"] for row in history
                    if row["role"] == "assistant" and row["operation"] == last["operation"]}
            window.delivery_ids = {msg.id for msg in messages if msg.type != "tool" and refs.intersection(origins.get(msg.id, ()))}
            if window.delivery_ids:
                replayed = window.delivery_ids == {last["id"]} and last["id"] in (history_projection or {})
                summary = host.interactive.store.delivery_summary(session, last["operation"], history_upper, replayed=replayed)
                if summary:
                    window.delivery_note = SystemMessage(content=block("delivery_record", summary))
    by_ref = {"history:" + row["id"]: row for row in history}
    current_id = input_message["id"] if input_message else None
    if input_message and input_message.get("reply_to"):
        input_quote = host.display_quote(session, input_message["reply_to"], for_model=True, vision=model.vision)
    inline_quotes = {}
    for index, message in enumerate(messages):
        if message.type == "tool":
            continue
        refs = origins.get(message.id, ())
        replay = (history_projection or {}).get(message.id)
        quotes = []
        for ref in refs:
            if ref == "input":
                if input_quote:
                    quotes.append((ref, input_quote))
                if window.offer_quotes and current_id and len(refs) == 1 and message.type == "human" and message.text == text:
                    window.current_input = current_id
                    window.quote_sources[message.id] = (QuoteTarget(current_id, "user", text),)
            elif ref in by_ref:
                row = by_ref[ref]
                if row.get("reply_to"):
                    cited = host.display_quote(session, row["reply_to"], for_model=True, vision=model.vision)
                    quotes.append((ref, cited))
                if window.offer_quotes and len(refs) == 1:
                    body = "\n".join(p["content"] for p in row["parts"])
                    if replay:
                        payload = replay[-1].text.removeprefix(PUBLIC_HISTORY_PREFIX)
                        body = (replay[0].tool_calls[0]["args"]["text"] if len(replay) > 1 and replay[0].tool_calls[0]["name"] == "send_text" else json.loads(payload)["content"])
                    if replay or (message.type in {"human", "ai"} and message.text == body):
                        window.quote_sources[message.id] = (QuoteTarget(row["id"], row["role"], body),)
        if quotes or (window.public_history and message.type == "ai"):
            excerpts = [{**({"来源": ref} if len(refs) > 1 else {}),
                         "role": q["role"], "parts": q["parts"]} for ref, q in quotes]
            updated = window.attach_quotes(message, excerpts, separate=bool(replay))
            if updated is not message:
                messages[index] = updated
                inline_quotes[message.id] = updated
    projected, refs, notices, report = window.fit(messages, suffix=(reply_instruction,) if reply_instruction else ())
    if material_projects and plan.get("missing_sources"):
        used = {source for sides in notices.values() for items in sides.values() for _, _, _, source in items}
        plan["missing_sources"] = [key for key in plan["missing_sources"] if key not in used]
    plan["context_budget"] = report
    kept_history = [row for row in history if "history:" + row["id"] in refs]
    plan["history_ids"] = [row["id"] for row in kept_history]
    report["first_history_id"] = kept_history[0]["id"] if kept_history else None
    report["first_history_at"] = kept_history[0]["created_at"] if kept_history else None
    if preview:
        report["unknown_tool_schemas"] = [r["name"] for r in selected if "parameters" not in r["wire"]["function"]]
        plan["tool_definitions"] = schemas
        plan["tool_config_revision"] = revision
        retained = {msg.id for msg in projected}
        cost_titles = []
        rows = []
        for row in plan["messages"]:
            identifier = row.pop("_message_id", None)
            annotations = notices.get(identifier, {})
            for text, title, role, source in annotations.get("before", ()):
                cost_titles.append(title)
                rows.append(asdict(TurnInput("", "text", role, text, title, source=source)))
            if identifier is None or identifier in retained:
                if row.get("text") is not None and identifier in inline_quotes:
                    updated = inline_quotes[identifier]
                    row.update(text=updated.text, role="user" if updated.type == "human" else "assistant")
                rows.append(row)
                if identifier is not None:
                    cost_titles.append(row.get("title") or row["role"])
            for text, title, role, source in annotations.get("after", ()):
                cost_titles.append(title)
                rows.append(asdict(TurnInput("", "text", role, text, title, source=source)))
        if reply_instruction:
            title = "即时回复发送要求"
            rows.append(asdict(TurnInput("host:reply_delivery", "text", "system", reply_instruction.text, title)))
            cost_titles.append(title)
        plan["messages"] = rows
        costs = {}
        for title, msg in zip(cost_titles, projected, strict=True):
            cost = window.history_costs[msg.id] if msg.id in window.history_costs else message_cost(msg)
            costs[title] = costs.get(title, 0) + cost
        report["message_tokens_by_title"] = costs
        report["tool_tokens_by_name"] = {schema["function"]["name"]: estimate(encode(schema)) for schema in schemas}
    if not preview:
        details = {"message_count": len(projected), "context_budget": report}
        if delivery == "interactive":
            details["reply_delivery"] = mode
        if policy is not None:
            details.update(policy=plan["policy"], history_count=len(plan["history_ids"]),
                           missing_sources=plan["missing_sources"], generation=generation)
        host.event(operation, "host", "turn_messages_assembled", details)
    return PreparedTurn(turn, plan, messages, tools, contexts, state, window, images, reply_instruction)


def collect_turn_materials(host, turn, system, history, active, contexts, *, preview, material_use, history_upper):
    projectors = []
    loaded_ids = {entry["id"] for entry in history}
    def has_history_id(key):
        return isinstance(key, str) and (key in loaded_ids or bool(host.store.history(turn.session_id, key, upper=history_upper)))

    materials = materials_from(system, turn.role_id, "system", has_history_id)
    for material in materials:
        material.update(role_material=True, title="角色指令")
    for owner, plugin in active.items():
        for key, spec in plugin.registry.contexts.items():
            if turn.trigger == "event" and ("context", key) not in plugin.registry.event_extensions:
                continue
            if not spec.selection.matches(turn.session_id, turn.role_id, turn.mode):
                continue
            if material_use is not None:
                source_id = f"{owner}.{key}"
                if spec.source:
                    selected = (source_id in material_use.sources or
                                (source_id not in material_use.excluded_sources and
                                 spec.source.position in material_use.positions))
                else:
                    selected = bool(material_use.positions)
                if not selected:
                    continue
            if preview and not spec.preview:
                pending = {"owner": owner, "id": key, "status": "pending"}
                if spec.source:
                    pending.update(source=f"{owner}.{key}", title=spec.source.title, position=spec.source.position)
                materials.append(pending)
                continue
            if spec.history_projector is not None and (material_use is None or material_use.history_projection is not False):
                reader = Context(host, plugin, turn.operation_id, turn.session_id, None, turn.mode, turn=turn,
                                 readonly=True, history_upper=history_upper, trigger=turn.trigger)
                reader._facts = contexts[owner]._facts
                project = spec.history_projector(reader)
                if project is not None:
                    if not callable(project):
                        raise HostError("turn_projection_invalid", "材料历史标注工厂须返回函数或空值", 422)
                    projectors.append(MaterialProjector(f"{owner}.{key}", spec.source.title, project))
            supplied = materials_from(spec.callback(contexts[owner]), owner, key, has_history_id, source=spec.source)
            materials.extend(supplied)
            if turn.operation_id and supplied:
                host.event(turn.operation_id, owner, "context_added", {"id": key, "count": len(supplied)})
    return materials, tuple(projectors)
