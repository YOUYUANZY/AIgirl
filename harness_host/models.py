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
from .visual_inputs import attach_candidate_images, guard_visual_redirect
from .model_requests import diagnostic_http_url, record_model_request
from .reasoning import Protocol, reasoning_protocol, request_reasoning


DEEPSEEK_HISTORY_PREFIX = "此前公开聊天中伴侣发送的消息如下。\n"


def deepseek_public_history(content, **metadata):
    return DEEPSEEK_HISTORY_PREFIX + json.dumps({"role": "assistant", "content": content, **metadata},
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


class ReasoningChatOpenAI(ChatOpenAI):
    """在 Chat Completions 请求间透传服务商的推理字段。"""

    replay_protocol: Protocol = Field(default="compatible", exclude=True)

    def _get_request_payload(self, input_, *, stop=None, reasoning_settings=None, **kwargs):
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        self._replay_reasoning(payload, input_, reasoning_settings)
        attach_candidate_images(payload)
        return payload

    def _replay_reasoning(self, payload, input_, reasoning_settings):
        if reasoning_settings:
            payload["extra_body"] = {**(payload.get("extra_body") or {}), **request_reasoning(reasoning_settings)}
            if not reasoning_settings["enabled"]:
                return payload
        if self.replay_protocol not in {"deepseek", "openrouter"}:
            return payload
        direct = self.replay_protocol == "deepseek"
        for message, wire in zip(self._convert_input(input_).to_messages(), payload["messages"], strict=True):
            if not isinstance(message, AIMessage):
                continue
            details = message.additional_kwargs
            if direct and payload.get("tools"):
                if "reasoning_content" in details:
                    wire["reasoning_content"] = details["reasoning_content"]
                elif wire.get("tool_calls"):
                    if reasoning_settings:
                        raise HostError("reasoning_replay_missing", "模型未返回延续工具调用所需的思考字段", 502)
                else:
                    # 旧气泡作为公开历史提供，工具链中的 assistant 消息则按原协议续传。
                    wire.clear()
                    wire.update(role="user", content=deepseek_public_history(message.content))
            elif not direct:
                if details.get("reasoning_details"):
                    wire["reasoning_details"] = details["reasoning_details"]
                elif "reasoning" in details:
                    wire["reasoning"] = details["reasoning"]
        return payload

    def _create_chat_result(self, response, generation_info=None):
        result = super()._create_chat_result(response, generation_info)
        choices = response["choices"] if isinstance(response, dict) else [item.model_dump() for item in response.choices]
        for generation, item in zip(result.generations, choices, strict=True):
            message = generation.message
            if isinstance(message, AIMessage):
                extra = item["message"]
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
        return reasoning_protocol(self.settings.get("base_url"), self.settings.get("reasoning_protocol", "auto"))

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
        # 通过 SDK 支持的 HTTP 客户端记录发送地址，沿用显式代理选项。
        if self.http_client is None:
            proxy = os.environ.get("OPENAI_PROXY") or None
            self.http_client = DefaultHttpxClient(proxy=proxy, follow_redirects=not (self.single_request or proxy),
                                                 event_hooks={"request": [self._record_request], "response": [guard_visual_redirect]})
        options = {"use_responses_api": False} if self.protocol != "compatible" else {}
        return ReasoningChatOpenAI(model=model, api_key=key, base_url=settings.get("base_url") or None,
                                   timeout=settings["timeout_seconds"], max_retries=0,
                                   max_tokens=settings.get("max_output_tokens"), openai_proxy=None,
                                   http_client=self.http_client, replay_protocol=self.protocol, **options)

    def close(self):
        client, self.http_client = self.http_client, None
        if client is not None:
            client.close()


def model_factory(root, settings, fake, *, single_request=False, instance_key=False):
    """根据配置返回每次使用的模型工厂。"""
    return LocalFakeModel if fake else CompatibleChatFactory(root, settings, single_request=single_request,
                                                            instance_key=instance_key)
