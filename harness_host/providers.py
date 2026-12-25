"""连接地址识别、认证和聊天模型的协议规则。"""

from collections.abc import Callable
from dataclasses import dataclass
import re
from types import ModuleType
from typing import Literal
from urllib.parse import urlsplit

from . import anthropic_api, gemini_api, responses_api


Protocol = Literal["auto", "compatible", "deepseek", "openrouter", "openai", "openai_responses", "glm", "kimi", "qwen",
                   "anthropic", "gemini", "gemini_openai"]
DASHSCOPE = {"dashscope.aliyuncs.com", "dashscope-intl.aliyuncs.com", "dashscope-us.aliyuncs.com",
             "cn-hongkong.dashscope.aliyuncs.com"}
OFFICIAL = {
    "api.openai.com": "openai", "api.deepseek.com": "deepseek", "api.anthropic.com": "anthropic",
    "api.moonshot.cn": "kimi", "api.moonshot.ai": "kimi",
    "open.bigmodel.cn": "glm", "api.z.ai": "glm",
    "openrouter.ai": "openrouter", "us.openrouter.ai": "openrouter", "eu.openrouter.ai": "openrouter",
}


# 仅为已知的通用文本/视觉及推理型号选用 Responses。音频、搜索和 chat-latest 等别名不推断。
RESPONSES_MODELS = {
    "gpt-4o", "gpt-4o-mini", "gpt-4.1", "gpt-4.1-mini", "gpt-4.1-nano",
    "o1", "o1-pro", "o3", "o3-mini", "o3-pro", "o4-mini",
    "gpt-5", "gpt-5-mini", "gpt-5-nano", "gpt-5-pro", "gpt-5-codex",
    "gpt-5.1", "gpt-5.1-codex", "gpt-5.1-codex-mini", "gpt-5.1-codex-max",
    "gpt-5.2", "gpt-5.2-pro", "gpt-5.2-codex", "gpt-5.3-codex",
    "gpt-5.4", "gpt-5.4-mini", "gpt-5.4-nano", "gpt-5.4-pro", "gpt-5.5", "gpt-5.5-pro",
    "gpt-5.6-terra", "gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.3-astra",
}


def reasoning_protocol(base_url: str | None, protocol: Protocol = "auto", model: str = "") -> Protocol:
    if protocol != "auto":
        return protocol
    address = urlsplit(base_url or "")
    if address.scheme != "https":
        return "compatible"
    host = address.hostname or ""
    path = address.path.rstrip("/")
    if (address.netloc.lower() in ("api.openai.com", "api.openai.com:443") and path == "/v1"
            and not address.query and not address.fragment
            and re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model) in RESPONSES_MODELS):
        return "openai_responses"
    if host == "generativelanguage.googleapis.com":
        return "gemini_openai" if path.endswith("/openai") else "gemini"
    if path.endswith("/compatible-mode/v1") and (
        host in DASHSCOPE or re.fullmatch(r"[a-z0-9-]+\.[a-z0-9-]+\.maas\.aliyuncs\.com", host)
    ):
        return "qwen"
    return OFFICIAL.get(host, "compatible")


OPENROUTER_LEVELS = ("max", "xhigh", "high", "medium", "low", "minimal")
DEEPSEEK_LEVELS = ("low", "high", "max")
GEMINI_LEVELS = ("minimal", "low", "medium", "high")
GEMINI_FIXED = ("gemini-3", "gemini-2.5-pro")
PENALTIES = {"frequency_penalty", "presence_penalty"}
SAMPLING = {"temperature", "top_p"}


def _qwen_legacy_limit(name):
    # 百炼旧版 Qwen 仅定义了可见回答上限。新一代接口的上限覆盖思考和回答。
    return name.startswith("qwen") and not re.match(
        r"qwen(?:[4-9]|3\.(?:[5-9]-(?:flash|plus)|[7-9]-max))", name)


def _openai_ignored(name, thinking, values):
    if not (re.match(r"^o\d", name) or name.startswith(("gpt-5", "gpt-6"))):
        return set()
    return PENALTIES | SAMPLING if thinking or not name.startswith(("gpt-5.", "gpt-6.")) else PENALTIES


def _responses_ignored(name, thinking, values):
    return PENALTIES | _openai_ignored(name, thinking, values)


def _deepseek_ignored(name, thinking, values):
    ignored = PENALTIES | ({"temperature"} if thinking else set())
    if (name == "deepseek-flash" and not thinking) or (name == "deepseek-v4-pro" and thinking):
        ignored.add("top_p")
    return ignored


def _glm_ignored(name, thinking, values):
    ignored = PENALTIES.copy()
    if not 0 <= values.get("temperature", 1) <= 1:
        ignored.add("temperature")
    if not 0.01 <= values.get("top_p", 1) <= 1:
        ignored.add("top_p")
    return ignored


def _gemini_ignored(name, thinking, values):
    return SAMPLING if name.removeprefix("models/").startswith("gemini-3.6-flash") else set()


@dataclass(frozen=True, kw_only=True)
class ProtocolRules:
    # None 表示协议未适配思考，空元组表示支持开关但不能选强度。
    levels: tuple[str, ...] | Callable[[str], tuple[str, ...]] | None = None
    fixed_prefixes: tuple[str, ...] = ()
    reasoning_field: Literal["reasoning", "thinking", "enable_thinking", "reasoning_effort"] = "reasoning"
    native_api: ModuleType | None = None
    replay: Literal["none", "details", "content", "required_content", "signatures"] = "none"
    legacy_limit: bool | Callable[[str], bool] = False
    ignored: Callable[[str, bool, dict], set[str]] | None = None

    def allowed_levels(self, model: str):
        return self.levels(model.lower().removeprefix("models/")) if callable(self.levels) else self.levels

    def fixed_thinking(self, model: str) -> bool:
        return model.lower().removeprefix("models/").startswith(self.fixed_prefixes)


PROTOCOL_RULES: dict[Protocol, ProtocolRules] = {
    "compatible": ProtocolRules(),
    "openrouter": ProtocolRules(levels=OPENROUTER_LEVELS, replay="details"),
    "openai": ProtocolRules(levels=OPENROUTER_LEVELS, reasoning_field="reasoning_effort", ignored=_openai_ignored),
    "openai_responses": ProtocolRules(levels=OPENROUTER_LEVELS, native_api=responses_api, ignored=_responses_ignored),
    "deepseek": ProtocolRules(
        levels=DEEPSEEK_LEVELS, reasoning_field="thinking", replay="required_content",
        legacy_limit=True, ignored=_deepseek_ignored),
    "glm": ProtocolRules(
        levels=lambda name: OPENROUTER_LEVELS if name.startswith("glm-5.2") else DEEPSEEK_LEVELS,
        fixed_prefixes=("glm-5.3", "glm-5.4"), reasoning_field="thinking", replay="content",
        legacy_limit=True, ignored=_glm_ignored),
    "kimi": ProtocolRules(
        levels=lambda name: DEEPSEEK_LEVELS if name.startswith("kimi-k3") else (),
        fixed_prefixes=("kimi-k3", "kimi-k2.7-code", "kimi-k2-thinking"), reasoning_field="thinking",
        replay="required_content", ignored=lambda name, *_: SAMPLING | PENALTIES if name.startswith("kimi-k") else set()),
    "qwen": ProtocolRules(
        levels=lambda name: OPENROUTER_LEVELS if name.startswith(("qwen4-", "qwen3.8-", "qwen3.6-flash")) else (),
        reasoning_field="enable_thinking", replay="content", legacy_limit=_qwen_legacy_limit),
    "anthropic": ProtocolRules(
        levels=anthropic_api.EFFORT_LEVELS, native_api=anthropic_api, ignored=lambda *_: SAMPLING | PENALTIES),
    "gemini": ProtocolRules(
        levels=lambda name: () if name.startswith("gemini-2.5") else GEMINI_LEVELS,
        fixed_prefixes=GEMINI_FIXED, native_api=gemini_api, ignored=_gemini_ignored),
    "gemini_openai": ProtocolRules(
        levels=GEMINI_LEVELS, fixed_prefixes=GEMINI_FIXED, reasoning_field="reasoning_effort",
        replay="signatures", ignored=_gemini_ignored),
}
NATIVE_ADAPTERS = {key: rules.native_api for key, rules in PROTOCOL_RULES.items() if rules.native_api}


def auth_headers(protocol: Protocol, key: str) -> dict[str, str]:
    adapter = NATIVE_ADAPTERS.get(protocol)
    return adapter.auth_headers(key) if adapter else {"Authorization": f"Bearer {key}"}


def protocol_rules(protocol: Protocol) -> ProtocolRules:
    return PROTOCOL_RULES.get(protocol, PROTOCOL_RULES["compatible"])


def legacy_output_limit(protocol, model):
    limit = protocol_rules(protocol).legacy_limit
    return limit(model.lower()) if callable(limit) else limit


def ignored_generation(protocol, model, reasoning, values):
    """仅过滤已知无效的字段。预览、回合限额和实际提交共享过滤结果。"""
    ignored = protocol_rules(protocol).ignored
    thinking = reasoning is None or reasoning["enabled"]
    return ignored(model.lower(), thinking, values).intersection(values) if ignored else set()
