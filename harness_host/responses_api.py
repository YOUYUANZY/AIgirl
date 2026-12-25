"""无服务端会话的 OpenAI Responses 消息、工具续步与用量转换。"""

import json

from langchain_core.messages import AIMessage

from .errors import HostError


def auth_headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def request_path(model: str, max_tokens: int | None) -> str:
    return "/responses"


def _content(content):
    if isinstance(content, str):
        return content
    parts = []
    for block in content:
        if block["type"] == "text":
            parts.append({"type": "input_text", "text": block["text"]})
        elif block["type"] == "image_url" and block["image_url"]["url"].startswith("data:image/"):
            parts.append({"type": "input_image", "image_url": block["image_url"]["url"]})
        else:
            raise HostError("model_input_invalid", "Responses 仅支持文字和内嵌图片", 422)
    return parts


def _input_items(wires, messages):
    # 附图可能在系统说明前另插一条用户消息，按助理出现顺序匹配原生续步。
    assistants = iter(m for m in messages if isinstance(m, AIMessage))
    for row in wires:
        role = row["role"]
        if role == "tool":
            yield {"type": "function_call_output", "call_id": row["tool_call_id"],
                   "output": _content(row["content"])}
            continue
        if role == "assistant":
            original = next(assistants, None)
            if original and (items := original.additional_kwargs.get("responses_items")):
                yield from items
                continue
        if row["content"]:
            yield {"role": role, "content": _content(row["content"])}
        for call in row.get("tool_calls", ()):
            yield {"type": "function_call", "call_id": call["id"], **call["function"]}


def request_body(payload: dict, messages: list, reasoning: dict | None) -> dict:
    body = {"model": payload["model"], "store": False,
            "input": list(_input_items(payload["messages"], messages))}
    if payload.get("max_tokens") is not None:
        body["max_output_tokens"] = payload["max_tokens"]
    for key in ("temperature", "top_p"):
        if key in payload:
            body[key] = payload[key]
    if reasoning:
        effort = reasoning.get("effort") if reasoning["enabled"] else "none"
        if effort:
            body["reasoning"] = {"effort": effort}
    if payload.get("tools"):
        # 默认严格模式会把宿主的可选参数变成必填。参数仍由原工具契约校验。
        body["tools"] = [{"type": "function", **tool["function"], "strict": False}
                         for tool in payload["tools"]]
        body["include"] = ["reasoning.encrypted_content"]
        if choice := payload.get("tool_choice"):
            body["tool_choice"] = choice if choice in ("auto", "none", "required") else {
                "type": "function", "name": choice}
    return body


def _usage(usage):
    def valid(value):
        return type(value) is int and 0 <= value < 2**63

    if not isinstance(usage, dict):
        return {}
    counts = {key: usage[key] for key in ("input_tokens", "output_tokens") if valid(usage.get(key))}
    if len(counts) == 2:
        counts["total_tokens"] = counts["input_tokens"] + counts["output_tokens"]
    for side, field, detail in (("input", "cached_tokens", "cache_read"), ("output", "reasoning_tokens", "reasoning")):
        details = usage.get(side + "_tokens_details")
        value = details.get(field) if isinstance(details, dict) else None
        if valid(value) and value <= counts.get(side + "_tokens", -1):
            counts[side + "_token_details"] = {detail: value}
    return counts


def parse_response(body: dict) -> AIMessage:
    counts = _usage(body.get("usage")) if isinstance(body, dict) else {}
    usage = counts if "total_tokens" in counts else None
    metadata = {"partial_usage": counts} if counts and not usage else {}

    def failed(reason="invalid"):
        if reason == "invalid" and not counts:
            raise HostError("model_response_invalid", "模型服务返回了无效响应", 502)
        return AIMessage(content="", response_metadata={**metadata, "finish_reason": reason}, usage_metadata=usage)

    if not isinstance(body, dict) or body.get("error") or body.get("object", "response") != "response":
        return failed()
    if body.get("status") == "incomplete":
        details = body.get("incomplete_details")
        reason = details.get("reason") if isinstance(details, dict) else None
        if reason == "max_output_tokens":
            return failed("length")
        return failed("content_filter" if reason == "content_filter" else "invalid")
    output = body.get("output")
    if body.get("status") != "completed" or body.get("incomplete_details") or not isinstance(output, list):
        return failed()

    text, calls, reasoning = [], [], []
    ids = set()
    for item in output:
        if not isinstance(item, dict) or item.get("status", "completed") != "completed":
            return failed()
        kind = item.get("type")
        if kind == "reasoning":
            reasoning.append(item)
        elif kind == "message":
            phase = item.get("phase")
            if (item.get("role") != "assistant" or phase not in (None, "commentary", "final_answer")
                    or not isinstance(item.get("content"), list)):
                return failed()
            for part in item["content"]:
                if not isinstance(part, dict):
                    return failed()
                if part.get("type") == "refusal":
                    return failed("content_filter")
                if part.get("type") != "output_text" or not isinstance(part.get("text"), str):
                    return failed()
                if phase != "commentary":
                    text.append(part["text"])
        elif kind == "function_call":
            identifier, name, raw = item.get("call_id"), item.get("name"), item.get("arguments")
            if (not isinstance(identifier, str) or not identifier.strip() or identifier in ids
                    or not isinstance(name, str) or not name.strip() or not isinstance(raw, str)):
                return failed()
            try:
                args = json.loads(raw)
                if not isinstance(args, dict):
                    return failed()
                json.dumps(args, allow_nan=False)
            except (ValueError, RecursionError):
                return failed()
            ids.add(identifier)
            calls.append({"name": name, "id": identifier, "args": args})
        else:
            return failed()

    extras = {}
    if calls:
        # 仅当步工具链回传原序列。随工具出现的说明不是待发布的聊天正文。
        extras["responses_items"] = output
    elif not any(part.strip() for part in text):
        return failed()
    if reasoning:
        extras["reasoning_details"] = reasoning
    metadata["finish_reason"] = "tool_calls" if calls else "stop"
    return AIMessage(content="" if calls else "".join(text), tool_calls=calls, additional_kwargs=extras,
                     response_metadata=metadata, usage_metadata=usage)
