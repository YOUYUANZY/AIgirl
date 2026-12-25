"""原生模型入口和用于本机验收的无网络模型。"""

import json
from math import isfinite
import os

from dotenv import dotenv_values
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_openai import ChatOpenAI
from openai import DefaultHttpxClient
from pydantic import Field, PrivateAttr, SecretStr

from .errors import HostError
from .native_models import NativeChatModel
from .providers import NATIVE_ADAPTERS, legacy_output_limit, protocol_rules
from .visual_inputs import attach_candidate_images, guard_visual_redirect
from .model_requests import diagnostic_http_url, record_model_request
from .reasoning import Protocol, reasoning_protocol, request_reasoning


PUBLIC_HISTORY_PREFIX = "此前公开聊天中伴侣发送的消息如下。\n"
DEEPSEEK_HISTORY_PREFIX = PUBLIC_HISTORY_PREFIX


def public_history(content, **metadata):
    return PUBLIC_HISTORY_PREFIX + json.dumps({"role": "assistant", "content": content, **metadata},
                                                ensure_ascii=False, separators=(",", ":"))


class LocalFakeModel(BaseChatModel):
    """支持文字与显式工具请求的脚本化本地模型。"""

    _names: set[str] = PrivateAttr(default_factory=set)

    @property
    def _llm_type(self):
        return "harness_local_fake"

    def bind_tools(self, tools, **kwargs):
        bound = self.model_copy()
        bound._names = {tool.name for tool in tools}
        return bound

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        last = next((message for message in reversed(messages) if message.type != "system"), messages[-1])
        calls = []
        interactive = "send_text" in self._names
        if isinstance(last, ToolMessage):
            text = "工具执行完成。"
            if "send_media" in self._names and last.status == "success" and last.text.startswith('{"result":'):
                try:
                    prepared = json.loads(last.text).get("media", [])
                except json.JSONDecodeError:
                    prepared = []
                if prepared:
                    calls.append({"name": "send_media", "args": {"ref": prepared[0]["ref"], "finish": True},
                                  "id": "fake-media"})
        elif last.text.startswith("!tool "):
            _, name, raw = last.text.split(maxsplit=2)
            if name not in self._names:
                text = "工具当前不可用。"
            else:
                text = "正在调用工具。"
                calls.append({"name": name, "args": json.loads(raw), "id": "fake-tool"})
        else:
            text = f"收到：{last.text}"
        if interactive and not calls:
            calls.append({"name": "send_text", "args": {"text": text, "finish": True}, "id": "fake-send"})
            text = ""
        message = AIMessage(content=text, tool_calls=calls, response_metadata={"cost": "0"},
                            usage_metadata={"input_tokens": 2, "output_tokens": 1, "total_tokens": 3})
        return ChatResult(generations=[ChatGeneration(message=message)])


def describe_model(model):
    if isinstance(model, NativeChatModel):
        return model.model_name, diagnostic_http_url(model.base_url)
    if isinstance(model, ChatOpenAI):
        address = getattr(model.root_client, "base_url", None)
        return model.model_name, diagnostic_http_url(str(address)) if address is not None else None
    if isinstance(model, LocalFakeModel):
        return model._llm_type, None
    return None, None


def is_openrouter(url):
    return reasoning_protocol(url) == "openrouter"


def apply_delivery_choice(request, base_url, choice):
    if not choice or not is_openrouter(base_url):
        return request
    extra_body = dict(request.model_settings.get("extra_body") or {})
    extra_body["provider"] = {**(extra_body.get("provider") or {}), "require_parameters": True}
    return request.override(tool_choice=choice, model_settings={**request.model_settings, "extra_body": extra_body})


def read_model_key(root, key_name, *, instance=False):
    if instance:
        return dotenv_values(root / ".env", interpolate=False).get(key_name)
    return os.environ.get(key_name) or dotenv_values(root / ".env").get(key_name)


def reported_model_cost(message: AIMessage, request_url: str | None):
    """读取适配器标注的美元金额，或从 OpenRouter 的用量元数据取得金额。"""
    cost = message.response_metadata.get("cost")
    if cost is not None or not request_url:
        return cost
    if not is_openrouter(request_url):
        return None
    usage = message.response_metadata.get("token_usage")
    cost = usage.get("cost") if isinstance(usage, dict) else None
    if type(cost) not in (int, float) or cost < 0 or (type(cost) is float and not isfinite(cost)):
        return None
    return cost


def normalize_tool_batch(calls, finish, protocol):
    # LangChain 会把 null、false 与空数组等非对象参数转换为空对象，须在转换前检查整批。
    if not calls:
        return finish != "tool_calls"
    if not isinstance(calls, list) or finish != "tool_calls":
        return False
    seen = set()
    for call in calls:
        if not isinstance(call, dict) or call.get("type") != "function":
            return False
        identifier, fn = call.get("id"), call.get("function")
        # 智谱国内文档示例是 JSON 字符串，Z.ai 目录同时定义了对象形式。
        if protocol == "glm" and isinstance(fn, dict) and isinstance(fn.get("arguments"), dict):
            fn["arguments"] = json.dumps(fn["arguments"], ensure_ascii=False)
        if (not isinstance(identifier, str) or not identifier.strip() or identifier in seen
                or not isinstance(fn, dict) or not isinstance(fn.get("name"), str) or not fn["name"].strip()
                or not isinstance(fn.get("arguments"), str)):
            return False
        seen.add(identifier)
        try:
            if not isinstance(json.loads(fn["arguments"]), dict):
                return False
        except (ValueError, RecursionError):
            return False
    return True


class ReasoningChatOpenAI(ChatOpenAI):
    """在 Chat Completions 请求间透传服务商的推理字段。"""

    replay_protocol: Protocol = Field(default="compatible", exclude=True)

    def _get_request_payload(self, input_, *, stop=None, reasoning_settings=None, **kwargs):
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        if "max_completion_tokens" in payload and legacy_output_limit(self.replay_protocol, self.model_name):
            payload["max_tokens"] = payload.pop("max_completion_tokens")
        self._replay_reasoning(payload, input_, reasoning_settings)
        attach_candidate_images(payload)
        return payload

    def _replay_reasoning(self, payload, input_, reasoning_settings):
        replay = protocol_rules(self.replay_protocol).replay
        if reasoning_settings:
            payload["extra_body"] = {**(payload.get("extra_body") or {}), **request_reasoning(reasoning_settings, self.model_name)}
            if not reasoning_settings["enabled"] and replay != "signatures":
                return payload
        if replay == "none":
            return
        tool_names = {}
        for message, wire in zip(self._convert_input(input_).to_messages(), payload["messages"], strict=True):
            if replay == "signatures" and isinstance(message, ToolMessage):
                if name := tool_names.get(message.tool_call_id):
                    wire["name"] = name
            if not isinstance(message, AIMessage):
                continue
            details = message.additional_kwargs
            if replay == "signatures":
                for tool in wire.get("tool_calls", []):
                    tool_names[tool["id"]] = tool["function"]["name"]
                    if signature := details.get("gemini_signatures", {}).get(tool["id"]):
                        tool["extra_content"] = {"google": {"thought_signature": signature}}
            elif replay in ("content", "required_content") and payload.get("tools"):
                if "reasoning_content" in details:
                    wire["reasoning_content"] = details["reasoning_content"]
                elif wire.get("tool_calls"):
                    if reasoning_settings and replay == "required_content":
                        raise HostError("reasoning_replay_missing", "模型未返回延续工具调用所需的思考字段", 502)
                elif replay == "required_content":
                    # 旧气泡作为公开历史提供，工具链中的 assistant 消息则按原协议续传。
                    wire.clear()
                    wire.update(role="user", content=public_history(message.content))
            elif replay == "details":
                if details.get("reasoning_details"):
                    wire["reasoning_details"] = details["reasoning_details"]
                elif "reasoning" in details:
                    wire["reasoning"] = details["reasoning"]
        return payload

    def _generate(self, *args, **kwargs):
        try:
            return super()._generate(*args, **kwargs)
        except json.JSONDecodeError as error:
            raise HostError("model_response_invalid", "模型服务返回了无效响应", 502) from error

    def _create_chat_result(self, response, generation_info=None):
        data = None
        try:
            data = response if isinstance(response, dict) else response.model_dump(warnings=False)
            choices = data["choices"]
            if not isinstance(choices, list) or len(choices) != 1 or data.get("error"):
                raise ValueError
            item = choices[0]
            reason = item.get("finish_reason")
            if self.replay_protocol == "glm":
                reason = {"sensitive": "content_filter", "model_context_window_exceeded": "length"}.get(reason, reason)
            extra = item.get("message") or {}
            if extra.get("refusal"):
                reason = "content_filter"
            if reason in ("length", "content_filter", "safety", "refusal", "network_error"):
                # 拒绝与截断可能附带半条工具参数。只让结束原因和计量进入宿主。
                data = {**data, "choices": [{"finish_reason": reason, "message": {"role": "assistant", "content": ""}}]}
                return super()._create_chat_result(data, generation_info)
            if (reason is None and self.replay_protocol != "compatible"
                    or extra["role"] != "assistant" or extra.get("function_call")
                    or not normalize_tool_batch(extra.get("tool_calls"), reason, self.replay_protocol)):
                raise ValueError
            result = super()._create_chat_result(data, generation_info)
        except (KeyError, ValueError, TypeError, AttributeError, IndexError, RecursionError) as error:
            # 保留已知计量，畸形响应里的工具、正文和厂商错误信息都不能进入执行器。
            usage = data.get("usage") if isinstance(data, dict) else None
            if isinstance(usage, dict):
                message = AIMessage(content="", response_metadata={"finish_reason": "invalid", "token_usage": usage})
                return ChatResult(generations=[ChatGeneration(message=message)])
            raise HostError("model_response_invalid", "模型服务返回了无效响应", 502) from error
        message = result.generations[0].message
        if isinstance(message, AIMessage):
            if protocol_rules(self.replay_protocol).replay == "signatures":
                signatures = {}
                for tool in extra.get("tool_calls") or []:
                    ext = tool.get("extra_content")
                    google = ext.get("google") if isinstance(ext, dict) else None
                    if isinstance(google, dict) and isinstance(google.get("thought_signature"), str):
                        signatures[tool["id"]] = google["thought_signature"]
                if signatures:
                    message.additional_kwargs["gemini_signatures"] = signatures
            for key, kind in (("reasoning_content", str), ("reasoning_details", list), ("reasoning", str)):
                if isinstance(extra.get(key), kind):
                    message.additional_kwargs[key] = extra[key]
        return result


class CompatibleChatFactory:
    """持有指定连接配置和该配置的同步 HTTP 传输。"""

    def __init__(self, root, settings, *, single_request, instance_key=False):
        self.root = root
        self.settings = settings
        self.single_request = single_request
        # 已开始的回复持有自己的凭据版本，轮换后即可清除旧版本文件。
        self.instance_key = (SecretStr(read_model_key(root, settings["api_key_env"], instance=True) or "")
                             if instance_key else None)
        self.http_client = None

    def _record_request(self, request):
        record_model_request(self.settings["name"], request_url=str(request.url))

    @property
    def protocol(self):
        return reasoning_protocol(self.settings.get("base_url"), self.settings.get("reasoning_protocol", "auto"),
                                  self.settings.get("name") or "")

    def __call__(self):
        # 凭据与配置仅在真实模型客户端创建时读取。
        settings = self.settings
        model = settings.get("name")
        if not model:
            raise ValueError("请先在 config.toml 配置 harness_host.model.name")
        key_name = settings["api_key_env"]
        key = self.instance_key.get_secret_value() if self.instance_key is not None else read_model_key(self.root, key_name)
        if not key:
            raise ValueError(f"缺少模型连接变量 {key_name}")
        protocol = self.protocol
        if protocol in NATIVE_ADAPTERS and not settings.get("base_url"):
            raise HostError("model_configuration", "请先配置模型服务的 API 根地址", 409)
        # 通过 SDK 支持的 HTTP 客户端记录发送地址，沿用显式代理选项。
        if self.http_client is None:
            proxy = os.environ.get("OPENAI_PROXY") or None
            self.http_client = DefaultHttpxClient(proxy=proxy, follow_redirects=False,
                                                 event_hooks={"request": [self._record_request], "response": [guard_visual_redirect]})
        if protocol in NATIVE_ADAPTERS:
            return NativeChatModel(protocol=protocol, model_name=model, api_key=key, client=self.http_client,
                                   base_url=settings["base_url"].rstrip("/"), timeout=settings["timeout_seconds"],
                                   max_tokens=settings.get("max_output_tokens"))
        # 路由由连接配置决定，不让 SDK 再按中转商的模型名（如含 codex）改变协议。
        return ReasoningChatOpenAI(model=model, api_key=key, base_url=settings.get("base_url") or None,
                                   timeout=settings["timeout_seconds"], max_retries=0,
                                   max_tokens=settings.get("max_output_tokens"), openai_proxy=None,
                                   http_client=self.http_client, replay_protocol=protocol, use_responses_api=False)

    def close(self):
        client, self.http_client = self.http_client, None
        if client is not None:
            client.close()


def model_factory(root, settings, fake, *, single_request=False, instance_key=False):
    """根据配置返回每次使用的模型工厂。"""
    return LocalFakeModel if fake else CompatibleChatFactory(root, settings, single_request=single_request,
                                                            instance_key=instance_key)
