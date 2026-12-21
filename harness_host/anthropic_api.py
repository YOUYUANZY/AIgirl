"""Claude Messages 的消息、工具续步和用量转换。"""

import json

from langchain_core.messages import AIMessage, ToolMessage

from .errors import HostError


DIRECTORY_KEY = "data"
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")


def auth_headers(key: str) -> dict[str, str]:
    return {"x-api-key": key, "anthropic-version": "2023-06-01"}


def request_path(model: str, max_tokens: int | None) -> str:
    if not max_tokens:
        raise HostError("model_configuration", "请为 Claude 登记最大输出或配置 anthropic_max_output_tokens", 409)
    return "/messages"


def directory_has_more(body: dict) -> bool:
    return body.get("has_more") is True


def directory_entry(item: dict) -> dict:
    entry = {"id": item.get("id"), "name": item.get("display_name"),
             "context_window_tokens": item.get("max_input_tokens"), "max_output_tokens": item.get("max_tokens")}
    capabilities = item.get("capabilities")
    if isinstance(capabilities, dict):
        image = capabilities.get("image_input")
        if isinstance(image, dict) and type(image.get("supported")) is bool:
            entry["input_modalities"] = ["text", "image"] if image["supported"] else ["text"]
        thinking = capabilities.get("thinking")
        modes = thinking.get("types") if isinstance(thinking, dict) else None
        if isinstance(modes, dict) and _supported(modes.get("adaptive")):
            effort = capabilities.get("effort")
            levels = [k for k in EFFORT_LEVELS
                      if isinstance(effort, dict) and _supported(effort.get(k))]
            entry["reasoning"] = {"mode": "optional" if _supported(modes.get("disabled")) else "required",
                                  "levels": levels, "source": "directory"}
    return entry


def _supported(field):
    return isinstance(field, dict) and field.get("supported") is True


def _blocks(content):
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content.strip() else []
    blocks = []
    for item in content or ():
        if item["type"] == "text":
            if item["text"].strip():
                blocks.append({"type": "text", "text": item["text"]})
            continue
        if item["type"] == "image_url":
            header, _, data = item["image_url"]["url"].partition(";base64,")
            if data and header in ("data:image/png", "data:image/jpeg", "data:image/gif", "data:image/webp"):
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": header[5:], "data": data}})
                continue
        raise HostError("model_input_invalid", "Claude 仅支持文字和内嵌图片", 422)
    return blocks


def _assistant_blocks(wire, original):
    if original is not None and "anthropic_blocks" in original.additional_kwargs:
        # 签名覆盖原生块，续步不能把思考、正文和工具按类型重排。
        return list(original.additional_kwargs["anthropic_blocks"])
    blocks = _blocks(wire.get("content"))
    for call in wire.get("tool_calls") or ():
        function = call["function"]
        try:
            args = json.loads(function["arguments"])
        except (TypeError, ValueError, RecursionError):
            raise HostError("model_input_invalid", "工具历史参数无效", 422) from None
        blocks.append({"type": "tool_use", "id": call["id"], "name": function["name"], "input": args})
    return blocks


def request_body(payload: dict, messages: list, reasoning: dict | None) -> dict:
    turns, system = [], []
    # 图片候选可在末尾系统提示前插入额外的 user 消息，按各自角色消费原始消息。
    assistants = iter(m for m in messages if isinstance(m, AIMessage))
    receipts = iter(m for m in messages if isinstance(m, ToolMessage))
    for wire in payload["messages"]:
        role = wire["role"]
        if role in ("system", "developer"):
            blocks = _blocks(wire["content"])
            if turns and blocks:
                blocks[0]["text"] = f"【第 {len(turns)} 条对话消息后的系统说明】\n" + blocks[0]["text"]
            system.extend(blocks)
            continue
        if role == "assistant":
            blocks = _assistant_blocks(wire, next(assistants, None))
        elif role == "tool":
            receipt = next(receipts, None)
            content = wire["content"]
            result = {"type": "tool_result", "tool_use_id": wire["tool_call_id"],
                      "content": content if isinstance(content, str) else _blocks(content)}
            if receipt is not None and receipt.status == "error":
                result["is_error"] = True
            role, blocks = "user", [result]
        else:
            blocks = _blocks(wire["content"])
        if not blocks:
            continue
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"].extend(blocks)
        else:
            turns.append({"role": role, "content": blocks})
    body = {"model": payload["model"], "max_tokens": payload["max_tokens"], "messages": turns}
    if system:
        body["system"] = system
    if payload.get("tools"):
        body["tools"] = [{"name": fn["name"], "description": fn.get("description", ""),
                          "input_schema": fn.get("parameters", {"type": "object", "properties": {}})}
                         for fn in (item["function"] for item in payload["tools"])]
    if reasoning:
        body["thinking"] = {"type": "adaptive" if reasoning["enabled"] else "disabled"}
        if reasoning["enabled"] and reasoning.get("effort"):
            body["output_config"] = {"effort": reasoning["effort"]}
    return body


def _usage(usage):
    def valid(value):
        return type(value) is int and 0 <= value < 2**63

    counts = {}
    if not isinstance(usage, dict):
        return counts
    inputs = [usage.get("input_tokens"), usage.get("cache_creation_input_tokens", 0),
              usage.get("cache_read_input_tokens", 0)]
    if all(map(valid, inputs)) and valid(sum(inputs)):
        counts["input_tokens"] = sum(inputs)
    if valid(usage.get("output_tokens")):
        counts["output_tokens"] = usage["output_tokens"]
    if len(counts) == 2:
        counts["total_tokens"] = sum(counts.values())
        details = usage.get("output_tokens_details")
        if isinstance(details, dict) and valid(details.get("thinking_tokens")):
            counts["output_token_details"] = {"reasoning": details["thinking_tokens"]}
    return counts


def parse_response(body: dict) -> AIMessage:
    if not isinstance(body, dict):
        raise HostError("model_response_invalid", "模型服务返回了无效响应", 502)
    counts = _usage(body.get("usage"))
    usage = counts if "total_tokens" in counts else None
    metadata = {"partial_usage": counts} if counts and not usage else {}

    def failed(reason="invalid"):
        if reason == "invalid" and not counts:
            raise HostError("model_response_invalid", "模型服务返回了无效响应", 502)
        return AIMessage(content="", response_metadata={**metadata, "finish_reason": reason}, usage_metadata=usage)

    if body.get("type", "message") != "message" or body.get("role", "assistant") != "assistant":
        return failed()
    reason = body.get("stop_reason")
    if reason in ("max_tokens", "model_context_window_exceeded"):
        return failed("length")
    if reason == "refusal":
        return failed("content_filter")
    blocks = body.get("content")
    if reason not in ("tool_use", "end_turn", "stop_sequence") or not isinstance(blocks, list):
        return failed()
    text, thinking, calls = [], [], []
    ids = set()
    encrypted = False
    for block in blocks:
        if not isinstance(block, dict):
            return failed()
        kind = block.get("type")
        if kind == "text" and isinstance(block.get("text"), str):
            text.append(block["text"])
        elif kind == "tool_use":
            identifier, name = block.get("id"), block.get("name")
            if (not isinstance(identifier, str) or not identifier.strip() or identifier in ids
                    or not isinstance(name, str) or not name.strip() or not isinstance(block.get("input"), dict)):
                return failed()
            ids.add(identifier)
            calls.append({"id": identifier, "name": name, "args": block["input"]})
        elif kind == "thinking" and isinstance(block.get("thinking"), str):
            if reason == "tool_use" and (not isinstance(block.get("signature"), str) or not block["signature"]):
                return failed()
            thinking.append(block["thinking"])
            encrypted |= not block["thinking"] and bool(block.get("signature"))
        elif kind == "redacted_thinking" and isinstance(block.get("data"), str) and block["data"]:
            encrypted = True
        else:
            return failed()
    if bool(calls) != (reason == "tool_use") or (not calls and not any(t.strip() for t in text)):
        return failed()
    extras = {}
    if calls:
        extras["anthropic_blocks"] = blocks
    if thinking:
        extras["reasoning_content"] = "\n".join(thinking)
    if encrypted:
        extras["reasoning_details"] = [{"type": "reasoning.encrypted"}]
    metadata["finish_reason"] = "tool_calls" if calls else "stop"
    return AIMessage(content="".join(text), tool_calls=calls, additional_kwargs=extras,
                     response_metadata=metadata, usage_metadata=usage)
