"""Gemini generateContent 的消息、工具续步和用量转换。"""

import json
import re
from uuid import uuid4

from langchain_core.messages import AIMessage, ToolMessage

from .errors import HostError


DIRECTORY_KEY = "models"


def auth_headers(key: str) -> dict[str, str]:
    return {"x-goog-api-key": key}


def request_path(model: str, max_tokens: int | None) -> str:
    name = model.removeprefix("models/")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", name):
        raise HostError("model_configuration", "请填写 Gemini 模型 ID，例如 gemini-2.5-flash", 409)
    return f"/models/{name}:generateContent"


def directory_has_more(body: dict) -> bool:
    return bool(body.get("nextPageToken"))


def directory_entry(item: dict) -> dict:
    name = item.get("name")
    methods = item.get("supportedGenerationMethods")
    return {"id": name.removeprefix("models/") if isinstance(name, str) else None,
            "name": item.get("displayName"), "context_window_tokens": item.get("inputTokenLimit"),
            "max_output_tokens": item.get("outputTokenLimit"),
            "chat": "generateContent" in methods if isinstance(methods, list) else None}


def _parts(content) -> list[dict]:
    if isinstance(content, str):
        return [{"text": content}] if content.strip() else []
    parts = []
    for item in content or ():
        if item["type"] == "text":
            parts.append({"text": item["text"]})
            continue
        if item["type"] == "image_url":
            header, _, data = item["image_url"]["url"].partition(";base64,")
            if data and header in ("data:image/png", "data:image/jpeg", "data:image/webp"):
                parts.append({"inlineData": {"mimeType": header[5:], "data": data}})
                continue
        raise HostError("model_input_invalid", "Gemini 仅支持文字和内嵌图片", 422)
    return parts


def _assistant_parts(wire: dict, original: AIMessage | None) -> list[dict]:
    # 签名属于原始分块，并行的多个调用可能只有首项携带签名。
    if original is not None and "gemini_parts" in original.additional_kwargs:
        return original.additional_kwargs["gemini_parts"]
    parts = _parts(wire.get("content"))
    for call in wire.get("tool_calls") or ():
        function = call["function"]
        try:
            args = json.loads(function["arguments"])
        except (TypeError, ValueError, RecursionError):
            raise HostError("model_input_invalid", "工具历史参数无效", 422) from None
        parts.append({"functionCall": {"id": call["id"], "name": function["name"], "args": args}})
    return parts


def _response_part(call: dict, wire: dict, receipt: ToolMessage | None) -> dict:
    parts = _parts(wire["content"])
    text = "\n".join(p["text"] for p in parts if "text" in p)
    images = [p for p in parts if "inlineData" in p]
    key = "error" if receipt is not None and receipt.status == "error" else "output"
    result = {"name": call["name"], "response": {key: text}}
    if "id" in call:
        result["id"] = call["id"]
    if images:
        result["parts"] = images
    return {"functionResponse": result}


def _conversation(wires: list[dict], messages: list) -> dict:
    contents, system = [], []
    # 附图可能在末尾提示前多插一条 user 消息，按角色定位原始回复与回执。
    assistants = iter(m for m in messages if isinstance(m, AIMessage))
    receipts = iter(m for m in messages if isinstance(m, ToolMessage))
    pending, results = {}, {}
    for wire in wires:
        role = wire["role"]
        if role in ("system", "developer"):
            parts = _parts(wire["content"])
            if contents and parts:
                parts[0]["text"] = f"【第 {len(contents)} 条对话消息后的系统说明】\n" + parts[0]["text"]
            system.extend(parts)
            continue
        if role == "tool":
            identifier = wire["tool_call_id"]
            if identifier not in pending or identifier in results:
                raise HostError("model_input_invalid", "Gemini 工具回执无法匹配调用", 422)
            results[identifier] = _response_part(pending[identifier], wire, next(receipts, None))
            if len(results) == len(pending):
                contents.append({"role": "user", "parts": [results[i] for i in pending]})
                pending, results = {}, {}
            continue
        if pending:
            raise HostError("model_input_invalid", "Gemini 工具回执不完整", 422)
        if role == "assistant":
            parts = _assistant_parts(wire, next(assistants, None))
            # 旧型号省略调用 ID，宿主用本地 ID 匹配回执，线上保留原来的无 ID 形式。
            calls = [p["functionCall"] for p in parts if "functionCall" in p]
            local = wire.get("tool_calls") or ()
            if len(calls) != len(local):
                raise HostError("model_input_invalid", "Gemini 工具历史不完整", 422)
            for call, fn in zip(local, calls, strict=True):
                identifier = call["id"]
                if identifier in pending or fn.get("id", identifier) != identifier:
                    raise HostError("model_input_invalid", "Gemini 工具历史编号不匹配", 422)
                pending[identifier] = fn
            role = "model"
        else:
            parts = _parts(wire["content"])
        if parts:
            contents.append({"role": role, "parts": parts})
    if pending:
        raise HostError("model_input_invalid", "Gemini 工具回执不完整", 422)
    return {"contents": contents, **({"systemInstruction": {"parts": system}} if system else {})}


def request_body(payload: dict, messages: list, reasoning: dict | None) -> dict:
    body = _conversation(payload["messages"], messages)
    fields = {"max_tokens": "maxOutputTokens", "temperature": "temperature", "top_p": "topP",
              "frequency_penalty": "frequencyPenalty", "presence_penalty": "presencePenalty"}
    generation = {key: payload[field] for field, key in fields.items() if payload.get(field) is not None}
    if reasoning:
        enabled = reasoning["enabled"]
        thinking = {"includeThoughts": enabled}
        if not enabled or payload["model"].lower().removeprefix("models/").startswith("gemini-2.5"):
            thinking["thinkingBudget"] = -1 if enabled else 0
        elif reasoning.get("effort"):
            thinking["thinkingLevel"] = reasoning["effort"].upper()
        generation["thinkingConfig"] = thinking
    if generation:
        body["generationConfig"] = generation
    if payload.get("tools"):
        functions = []
        for tool in payload["tools"]:
            fn = tool["function"]
            declaration = {"name": fn["name"], "description": fn.get("description", "")}
            if fn.get("parameters"):
                declaration["parametersJsonSchema"] = fn["parameters"]
            functions.append(declaration)
        body["tools"] = [{"functionDeclarations": functions}]
        if choice := payload.get("tool_choice"):
            if isinstance(choice, dict):
                choice = choice["function"]["name"]
            config = {"mode": choice.upper() if choice in ("none", "auto") else "ANY"}
            if choice not in ("none", "auto", "required", "any"):
                config["allowedFunctionNames"] = [choice]
            body["toolConfig"] = {"functionCallingConfig": config}
    return body


def _usage(usage) -> dict:
    def valid(value):
        return type(value) is int and 0 <= value < 2**63

    if not isinstance(usage, dict):
        return {}
    counts = {}
    # promptTokenCount 已含缓存。模型的思考和可见候选分别计数。
    for field, base, extra in (("input_tokens", "promptTokenCount", "toolUsePromptTokenCount"),
                               ("output_tokens", "candidatesTokenCount", "thoughtsTokenCount")):
        values = (usage.get(base), usage.get(extra, 0))
        if all(map(valid, values)) and valid(sum(values)):
            counts[field] = sum(values)
    # 思考耗尽上限时，可能只报告思考和总量，没有可见候选计数。
    total, thoughts = usage.get("totalTokenCount"), usage.get("thoughtsTokenCount")
    if ("candidatesTokenCount" not in usage and "input_tokens" in counts and valid(total)
            and valid(thoughts) and counts["input_tokens"] + thoughts == total):
        counts["output_tokens"] = thoughts
    if len(counts) == 2:
        counts["total_tokens"] = sum(counts.values())
    if valid(thoughts):
        counts["output_token_details"] = {"reasoning": thoughts}
    if valid(usage.get("cachedContentTokenCount")):
        counts["input_token_details"] = {"cache_read": usage["cachedContentTokenCount"]}
    return counts


def parse_response(body: dict) -> AIMessage:
    if not isinstance(body, dict):
        raise HostError("model_response_invalid", "模型服务返回了无效响应", 502)
    counts = _usage(body.get("usageMetadata"))
    usage = counts if "total_tokens" in counts else None
    metadata = {"partial_usage": counts} if counts and not usage else {}

    def failed(reason="invalid"):
        if reason == "invalid" and not counts:
            raise HostError("model_response_invalid", "模型服务返回了无效响应", 502)
        return AIMessage(content="", response_metadata={**metadata, "finish_reason": reason}, usage_metadata=usage)

    feedback = body.get("promptFeedback", {})
    if not isinstance(feedback, dict) or "error" in body:
        return failed()
    if feedback.get("blockReason") not in (None, "BLOCK_REASON_UNSPECIFIED"):
        return failed("content_filter")
    candidates = body.get("candidates")
    if not isinstance(candidates, list) or len(candidates) != 1 or not isinstance(candidates[0], dict):
        return failed()
    candidate = candidates[0]
    reason = candidate.get("finishReason")
    if reason == "MAX_TOKENS":
        return failed("length")
    if reason in ("SAFETY", "RECITATION", "BLOCKLIST", "SPII", "PROHIBITED_CONTENT", "IMAGE_SAFETY",
                  "IMAGE_PROHIBITED_CONTENT", "IMAGE_RECITATION", "MODEL_ARMOR"):
        return failed("content_filter")
    content = candidate.get("content")
    if reason != "STOP" or not isinstance(content, dict) or content.get("role", "model") != "model":
        return failed()
    parts = content.get("parts")
    if not isinstance(parts, list):
        return failed()
    text, thoughts, calls = [], [], []
    identifiers = set()
    encrypted = False
    for part in parts:
        if not isinstance(part, dict) or type(part.get("thought", False)) is not bool:
            return failed()
        if "thoughtSignature" in part:
            if not isinstance(part["thoughtSignature"], str) or not part["thoughtSignature"]:
                return failed()
            encrypted = True
        if isinstance(part.get("text"), str) and "functionCall" not in part:
            (thoughts if part.get("thought") else text).append(part["text"])
            continue
        fn = part.get("functionCall")
        if not isinstance(fn, dict) or part.get("thought") or "text" in part:
            return failed()
        name, args = fn.get("name"), fn.get("args", {})
        identifier = fn["id"] if "id" in fn else uuid4().hex
        if (not isinstance(name, str) or not name.strip() or not isinstance(args, dict)
                or not isinstance(identifier, str) or not identifier.strip() or identifier in identifiers):
            return failed()
        identifiers.add(identifier)
        calls.append({"name": name, "args": args, "id": identifier})
    if not calls and not any(t.strip() for t in text):
        return failed()
    extras = {"gemini_parts": parts} if calls else {}
    if thoughts:
        extras["reasoning_content"] = "\n".join(thoughts)
    if encrypted:
        extras["reasoning_details"] = [{"type": "reasoning.encrypted"}]
    metadata["finish_reason"] = "tool_calls" if calls else "stop"
    return AIMessage(content="".join(text), tool_calls=calls, additional_kwargs=extras,
                     response_metadata=metadata, usage_metadata=usage)
