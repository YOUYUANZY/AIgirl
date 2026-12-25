"""将原生 Responses、Messages 与 generateContent 接入同步 LangChain 执行器。"""

from typing import Literal
import json

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool
from openai import APIConnectionError, APIStatusError, APITimeoutError, AuthenticationError
from pydantic import Field, SecretStr

from .errors import HostError
from .providers import NATIVE_ADAPTERS
from .visual_inputs import attach_candidate_images


def wire_message(message):
    role = {"human": "user", "ai": "assistant", "tool": "tool", "system": "system"}[message.type]
    row = {"role": role, "content": message.content}
    if message.name:
        row["name"] = message.name
    if isinstance(message, ToolMessage):
        row["tool_call_id"] = message.tool_call_id
    if isinstance(message, AIMessage) and message.tool_calls:
        row["tool_calls"] = [{"id": call["id"], "type": "function", "function": {
            "name": call["name"], "arguments": json.dumps(call["args"], ensure_ascii=False),
        }} for call in message.tool_calls]
    return row


class NativeChatModel(BaseChatModel):
    protocol: Literal["anthropic", "gemini", "openai_responses"]
    model_name: str
    base_url: str
    api_key: SecretStr = Field(exclude=True, repr=False)
    client: httpx.Client = Field(exclude=True, repr=False)
    timeout: int
    max_tokens: int | None = None

    @property
    def _llm_type(self):
        return self.protocol

    def bind_tools(self, tools, **kwargs):
        return self.bind(tools=[convert_to_openai_tool(tool) for tool in tools], **kwargs)

    def _generate(self, messages, stop=None, run_manager=None, reasoning_settings=None, **kwargs):
        adapter = NATIVE_ADAPTERS.get(self.protocol)
        if adapter is None:
            raise HostError("model_configuration", "未注册的原生模型协议", 409)
        path = adapter.request_path(self.model_name, self.max_tokens or kwargs.get("max_tokens"))
        payload = {"model": self.model_name, "messages": [wire_message(m) for m in messages],
                   "max_tokens": self.max_tokens, **kwargs}
        attach_candidate_images(payload)
        body = adapter.request_body(payload, messages, reasoning_settings)
        try:
            response = self.client.post(self.base_url + path, json=body, timeout=self.timeout,
                                        headers=adapter.auth_headers(self.api_key.get_secret_value()))
        except httpx.TimeoutException as error:
            raise APITimeoutError(request=error.request) from error
        except httpx.RequestError as error:
            raise APIConnectionError(request=error.request) from error
        if not response.is_success:
            error_type = AuthenticationError if response.status_code in (401, 403) else APIStatusError
            raise error_type("模型服务拒绝请求", response=response, body=None)
        try:
            message = adapter.parse_response(response.json())
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError, IndexError) as error:
            raise HostError("model_response_invalid", "模型服务返回了无效响应", 502) from error
        return ChatResult(generations=[ChatGeneration(message=message)])
