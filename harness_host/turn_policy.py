"""原生编排选择、生成参数解析和策略候选校验。"""

from dataclasses import dataclass, replace
from uuid import uuid4
from math import isfinite
from typing import Annotated

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from .errors import HostError
from .models import CompatibleChatFactory
from .providers import ignored_generation
from .prompt_tags import material_input, model_text, preview_row
from .sdk import Context, GENERATION_FIELDS, MaterialUse, PolicyState, PromptMessage, TurnAssembly, TurnInput, TurnSettings
from .store import encode
from .turn_facts import FactDependency, FactRead, bounded_sample


PolicyId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,29}\.[a-z][a-z0-9_]{0,29}$")]
OptionId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
MESSAGE_TYPES = {"system": SystemMessage, "user": HumanMessage, "assistant": AIMessage}


class PolicySelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy: PolicyId | None = None
    option: OptionId | None = None

    @model_validator(mode="after")
    def check_pair(self):
        if (self.policy is None) != (self.option is None):
            raise ValueError("编排策略与选项须同时设置")
        return self


class PolicyPreview(PolicySelection):
    draft: dict | None = None
    inspect: FactRead | None = None
    inspect_binding: dict | None = None

    @model_validator(mode="after")
    def check_draft(self):
        if (self.draft is not None or self.inspect or self.inspect_binding is not None) and self.policy is None:
            raise ValueError("草稿须有负责解析的策略")
        if self.inspect and self.inspect_binding is not None:
            raise ValueError("每次只能选择一项取样")
        return self


@dataclass(frozen=True)
class SelectedPolicy:
    policy: str
    option: str
    settings: TurnSettings
    assemble: object
    context: Context
    draft: bool
    inspect: FactRead | None

    def view(self):
        return {"policy": self.policy, "option": self.option, "title": self.settings.title,
                "revision": self.settings.revision, "status": "ready", "draft": self.draft}


def resolve_policy(host, session, selection, *, operation=None, draft=None, role_id="native", delivery="synchronous",
                   trigger="normal"):
    if not selection or selection["policy"] is None:
        return None
    policy, option = selection["policy"], selection["option"]
    owner, _, name = policy.partition(".")
    plugin = host.plugins.active.get(owner)
    provider = plugin.registry.turn_policies.get(name) if plugin else None
    if provider is None:
        raise HostError("turn_policy_unavailable", "所选编排当前不可用，请切回基础编排或恢复插件", 409)
    if trigger == "event" and ("turn_policy", name) not in plugin.registry.event_extensions:
        raise HostError("event_policy_unsupported", "所选编排未声明支持无新输入的事件回合，请更新或调整编排", 409)
    context = Context(host, plugin, operation, session, None, "turn_policy", readonly=True, trigger=trigger)
    context._fact_scope = (role_id, delivery)
    try:
        settings = provider.resolve(context, option, draft)
        if (not isinstance(settings, TurnSettings) or not isinstance(settings.title, str) or not settings.title.strip()
                or (settings.revision is not None and (type(settings.revision) is not int or settings.revision < 1))
                or (settings.material_use is not None and not isinstance(settings.material_use, MaterialUse))):
            raise TypeError("编排配置的标题或修订无效")
        if settings.context_window_tokens is not None and (type(settings.context_window_tokens) is not int or settings.context_window_tokens <= 0):
            raise ValueError("上下文上限须为正整数")
        if (not isinstance(settings.facts, tuple) or any(not isinstance(dep, FactDependency) for dep in settings.facts)
                or len({dep.id for dep in settings.facts}) != len(settings.facts)):
            raise ValueError("编排事实依赖无效或重复")
        if settings.facts or selection.get("inspect") or selection.get("inspect_binding") is not None:
            context._require_facts()
        context.preview_binding = selection.get("inspect_binding")
        if settings.reply_delivery not in ("auto", "tools"):
            raise ValueError("未知的即时回复交付方式")
        check_generation(settings.generation)
    except HostError:
        raise
    except Exception as error:
        raise HostError("turn_policy_invalid", "所选编排无法解析，请检查预设或切回基础编排", 409) from error
    inspect = FactRead.model_validate(selection["inspect"]) if selection.get("inspect") else None
    return SelectedPolicy(policy, option, settings, provider.assemble, context, draft is not None, inspect)


def reply_delivery(policy, *, can_send_text):
    mode = policy.settings.reply_delivery if policy else "auto"
    if mode == "tools" and not can_send_text:
        raise HostError("reply_delivery_unavailable", "此预设要求通过工具发送，请选择支持工具的模型并启用文字发送工具", 409)
    return mode


def check_generation(values):
    if not isinstance(values, dict) or values.keys() - GENERATION_FIELDS:
        raise ValueError("生成参数含未知字段")
    for key, value in values.items():
        if key == "max_output_tokens":
            if type(value) is not int or value < 1:
                raise ValueError("输出上限须为正整数")
        elif type(value) not in (int, float) or not isfinite(value):
            raise ValueError("生成参数须为有限数值")


def effective_generation(selected, model, reasoning=None):
    if selected is None and reasoning is None:
        return None
    values = dict(selected.settings.generation) if selected is not None else {}
    unsupported = values.keys() - model.generation if model.available else set()
    if unsupported:
        raise HostError("generation_unsupported", "所选模型适配器未开放参数「" + "、".join(sorted(unsupported)) + "」", 409)
    sources = {key: "policy" for key in values}
    cap = model.limits.get("max_output_tokens")
    if cap is not None and cap <= values.get("max_output_tokens", cap):
        values["max_output_tokens"] = cap
        sources["max_output_tokens"] = "model"
    result = {"values": values, "sources": sources}
    if reasoning is not None:
        result["reasoning"] = reasoning
    if isinstance(model.factory, CompatibleChatFactory):
        protocol = model.factory.protocol
        ignored = ignored_generation(protocol, model.factory.settings["name"], reasoning, values)
        if ignored:
            reason = "deepseek_thinking" if protocol == "deepseek" and (not reasoning or reasoning["enabled"]) else protocol + "_unsupported"
            result["ignored"] = {key: {"value": values.pop(key), "source": sources.pop(key),
                                       "reason": reason} for key in sorted(ignored)}
    return result


def list_sources(active, session, role):
    sources = []
    for owner, plugin in active.items():
        for key, spec in plugin.registry.contexts.items():
            source = spec.source
            if not source or not spec.selection.matches(session, role, "chat"):
                continue
            item = {"id": f"{owner}.{key}", "title": source.title, "position": source.position,
                    "preview": spec.preview, "readable": source.readable, "copyable": source.copyable}
            if spec.history_projector is not None:
                item["history_projection"] = True
            if guide := plugin.manifest.material_help.get(key):
                item["help"] = guide
            sources.append(item)
    return sources


def assemble_policy(selected, history, materials, current: TurnInput, *, preview=False, quoted_input=False):
    """将选出的引用和文本变成模型消息，保留可供预览的来源。"""
    pieces = {}
    for entry in history:
        content = "\n".join(part["content"] for part in entry["parts"])
        ref = f"history:{entry['id']}"
        pieces[ref] = (TurnInput(ref, "history", entry["role"], content, "历史"), content)
    for index, item in enumerate(materials):
        ref = f"material:{index}"
        pieces[ref] = (material_input(item, ref), item.get("text"))
    pieces[current.ref] = (current, current.text)
    try:
        result = selected.assemble(selected.context, selected.settings, tuple(item for item, _ in pieces.values()))
        if not isinstance(result, TurnAssembly):
            raise TypeError("策略须返回 TurnAssembly")
        used, messages, rows, origins = set(), [], [], {}
        for candidate in result.items:
            name = None
            message = None
            if isinstance(candidate, PromptMessage):
                refs = candidate.source_refs
                if (candidate.role not in MESSAGE_TYPES or not isinstance(candidate.text, str)
                        or (not candidate.text.strip() and refs != ("input",)) or not isinstance(candidate.title, str)
                        or not isinstance(refs, tuple) or len(refs) != len(set(refs))
                        or any(ref not in pieces or pieces[ref][0].kind not in {"history", "input"} for ref in refs)
                        or ("input" in refs and "input" in used)
                        or (candidate.name is not None and not isinstance(candidate.name, str))):
                    raise ValueError("编排正文条目无效")
                used.update(refs)
                item = TurnInput("", "text", candidate.role, candidate.text, candidate.title)
                content = candidate.text
                name = candidate.name
            else:
                if not isinstance(candidate, str) or candidate not in pieces or candidate in used:
                    raise ValueError("编排含无效或重复的材料引用")
                used.add(candidate)
                item, content = pieces[candidate]
                refs = (candidate,) if item.kind in {"history", "input", "event"} else ()
            if quoted_input and refs == ("input",) and not content.strip():
                content = "（本条消息的正文经编排后为空）"
                item = replace(item, text=content)
            if item.status == "ready" and (content or isinstance(candidate, str)):
                identifier = item.ref.removeprefix("history:") if item.kind == "history" else None
                message_id = identifier or uuid4().hex
                message = MESSAGE_TYPES[item.role](content=model_text(item, content), id=message_id, name=name)
                messages.append(message)
                if refs:
                    origins[message_id] = refs
            if preview:
                row = preview_row(item, message)
                if name:
                    row["name"] = name
                rows.append(row)
        if current.ref not in used:
            raise ValueError("编排须包含一次" + current.title)
        if any(not isinstance(source, str) for source in result.missing_sources):
            raise ValueError("缺失材料须以来源 ID 报告")
        if result.state is not None:
            if (not isinstance(result.state, PolicyState) or not isinstance(result.state.key, str)
                    or not result.state.key or "turn_policy_state" not in selected.context._plugin.manifest.requires):
                raise ValueError("编排写集无效")
            encode([result.state.expected, result.state.value])
        if result.project is not None and (not callable(result.project) or "window_projection" not in selected.context._plugin.manifest.requires):
            raise TypeError("消息位置投影须声明 window_projection 并提供回调")
        if result.sample is not None:
            if not isinstance(result.sample, dict) or set(result.sample) != {"value"}:
                raise TypeError("取样须返回 value")
            encode(result.sample["value"])
        encode(result.diagnostics)
    except HostError:
        raise
    except Exception as error:
        raise HostError("turn_assembly_invalid", "编排含无效或重复引用，或缺少" + current.title, 409) from error
    selection = {"history_ids": [entry["id"] for entry in history if f"history:{entry['id']}" in used],
                 "missing_sources": list(dict.fromkeys(result.missing_sources))}
    if result.diagnostics:
        selection["diagnostics"] = list(result.diagnostics)
    if preview and selected.context.preview_binding is not None:
        if result.sample is None:
            selection["sample"] = {"status": "unavailable", "reason": "binding"}
        else:
            value, truncated = bounded_sample(result.sample["value"], *selected.context._host.fact_sample_limits)
            selection["sample"] = {"status": "ready", "value": value, "truncated": truncated}
    state = (selected.policy.partition(".")[0], result.state) if result.state is not None else None
    return messages, rows, selection, state, origins, result.project
