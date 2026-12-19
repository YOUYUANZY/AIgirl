"""聊天模型的推理能力及服务商请求参数。"""

from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

from .errors import HostError


Protocol = Literal["auto", "compatible", "deepseek", "openrouter"]
Effort = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]
Choice = Effort | None
OPENROUTER_LEVELS = ("max", "xhigh", "high", "medium", "low", "minimal")
DEEPSEEK_LEVELS = frozenset({"low", "high", "max"})


class ReasoningCapability(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["unavailable", "optional", "required"]
    levels: list[Effort] = Field(default_factory=list, max_length=32)
    default_effort: Effort | None = None
    provider_default_effort: Effort | None = None
    source: Literal["manual", "directory"] = "manual"

    @model_validator(mode="after")
    def validate_levels(self):
        if (len(set(self.levels)) != len(self.levels) or "off" in self.levels or "none" in self.levels
                or (self.mode == "unavailable" and self.levels)
                or any(level is not None and level not in self.levels
                       for level in (self.default_effort, self.provider_default_effort))):
            raise ValueError("默认强度须为所登记的有效档位")
        return self


def reasoning_protocol(base_url, protocol="auto"):
    if protocol != "auto":
        return protocol
    address = urlsplit(base_url or "")
    if address.scheme == "https":
        if address.hostname == "api.deepseek.com":
            return "deepseek"
        if address.hostname in {"openrouter.ai", "us.openrouter.ai", "eu.openrouter.ai"}:
            return "openrouter"
    return "compatible"


def catalog_reasoning(entry, protocol):
    if protocol == "deepseek" and isinstance(data := entry.get("effort"), dict):
        levels = data.get("supported_levels")
        default = data.get("default_level")
        mode = "optional"
    elif protocol == "openrouter" and isinstance(data := entry.get("reasoning"), dict):
        levels = data.get("supported_efforts")
        if "supported_efforts" in data and levels is None:
            levels = OPENROUTER_LEVELS
        default = data.get("default_effort")
        mode = "required" if data.get("mandatory") is True else "optional"
    else:
        return None
    published = levels if isinstance(levels, (list, tuple)) else []
    levels = list(dict.fromkeys(value for value in published if isinstance(value, str) and value not in {"none", "off"}))
    if protocol == "deepseek":
        levels = [level for level in levels if level in DEEPSEEK_LEVELS]
    try:
        return ReasoningCapability(mode=mode, levels=levels, source="directory",
                                   provider_default_effort=default if default in levels else None).model_dump()
    except ValidationError:
        return None


def reasoning_view(capability, protocol):
    if capability is None or capability.mode == "unavailable":
        return {"status": "unsupported" if capability else "unknown"}
    allowed = {"deepseek": DEEPSEEK_LEVELS, "openrouter": OPENROUTER_LEVELS}.get(protocol)
    if allowed is None or set(capability.levels).difference(allowed):
        return {"status": "unadapted"}
    return {"status": "ready", "protocol": protocol, **capability.model_dump()}


def effective_reasoning(view, choice):
    if choice is None and view["status"] != "ready":
        return None
    if view["status"] != "ready" or (choice == "off" and view["mode"] != "optional") or (
            choice not in (None, "off") and choice not in view["levels"]):
        raise HostError("chat_reasoning_unavailable", "所选思考强度已不可用，请重新选择", 409)
    if choice == "off":
        return {"enabled": False, "effort": None, "source": "companion", "protocol": view["protocol"]}
    default = view["default_effort"]
    return {"enabled": True, "effort": choice or default or view["provider_default_effort"],
            "source": "companion" if choice else "registration" if default else "provider", "protocol": view["protocol"]}


def request_reasoning(settings):
    enabled, effort = settings["enabled"], settings["effort"]
    if settings["protocol"] == "deepseek":
        return {"thinking": {"type": "enabled" if enabled else "disabled"},
                **({"reasoning_effort": effort} if enabled and effort else {})}
    return {"reasoning": {"effort": effort} if enabled and effort else {"enabled": enabled}}


def is_reasoning_block(block):
    return isinstance(block, dict) and block.get("type") in (
        "reasoning", "reasoning.text", "reasoning.summary", "reasoning.encrypted")


def readable_reasoning(item):
    if item["type"] == "reasoning.text":
        yield "text", item.get("text")
    elif item["type"] == "reasoning.summary":
        yield "summary", item.get("summary")
    elif item["type"] == "reasoning":
        yield "text", item.get("reasoning")
        for key, part_type, kind in (("summary", "summary_text", "summary"), ("content", "reasoning_text", "text")):
            parts = item.get(key)
            if isinstance(parts, list):
                for part in parts:
                    if isinstance(part, dict) and part.get("type") == part_type:
                        yield kind, part.get("text")


def reasoning_diagnostic(messages):
    """优先用结构化字段，同一内容的适配器副本只记录一次。"""
    blocks, encrypted = [], False
    for message in messages:
        extra = message.additional_kwargs
        seen = set()
        for source in (extra.get("reasoning_details"), message.content):
            if not isinstance(source, list):
                continue
            new = []
            for item in source:
                if not is_reasoning_block(item):
                    continue
                encrypted |= item["type"] == "reasoning.encrypted" or bool(item.get("encrypted_content"))
                new.extend((kind, text) for kind, text in readable_reasoning(item)
                           if isinstance(text, str) and text.strip() and (kind, text) not in seen)
            blocks.extend({"kind": kind, "text": text} for kind, text in new)
            seen.update(new)
        if not any(kind == "text" for kind, _ in seen):
            for key in ("reasoning_content", "reasoning"):
                text = extra.get(key)
                if isinstance(text, str) and text.strip():
                    if ("summary", text) not in seen:
                        blocks.append({"kind": "text", "text": text})
                    break
    return {"blocks": blocks, "encrypted": encrypted}
