"""将聊天图片与图库候选附到一次模型请求，统一预算、诊断与失败处理。"""
from base64 import b64encode
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from io import BytesIO
from typing import Callable
import json
import logging

from langchain_core.messages import ToolMessage
from langchain_core.tools import StructuredTool, ToolException
from pydantic import BaseModel, ConfigDict, Field
from openai import APIConnectionError, APIStatusError, APITimeoutError
from PIL import Image, ImageOps, UnidentifiedImageError

from .errors import HostError
from .reasoning import reasoning_protocol
from .tokenization import local_tokenizer


# DeepSeek Chat Completions inline body limit; use the same local ceiling on compatible endpoints.
INLINE_REQUEST_BYTES = 48 * 1024 * 1024
_visual_request = ContextVar("candidate_image_request", default=None)


class VisualLogFilter(logging.Filter):
    def filter(self, record):
        # The SDK logs Request options before sending, and may log an echoed body on failure.
        return _visual_request.get() is None


logging.getLogger("openai._base_client").addFilter(VisualLogFilter())


def attach_candidate_images(payload):
    batch = _visual_request.get()
    if batch is not None:
        batch.attach(payload)


@contextmanager
def candidate_image_request(batch):
    token = _visual_request.set(batch)
    try:
        yield
    except Exception as error:
        if batch is None or not batch.sent:
            raise
        cause = error
        seen = set()
        while cause is not None and id(cause) not in seen:
            seen.add(id(cause))
            if isinstance(cause, HostError) and cause.code == "visual_redirect_rejected":
                raise HostError(cause.code, "携带图片的请求被重定向，已停止", 502) from None
            if isinstance(cause, APIStatusError):
                status = cause.status_code
                raise HostError(f"visual_provider_http_{status}", f"模型服务商拒绝了图片请求（HTTP {status}）", 502) from None
            cause = cause.__cause__ or cause.__context__
        if isinstance(error, APIConnectionError):
            code = "visual_timeout" if isinstance(error, APITimeoutError) else "visual_connection_failed"
            raise HostError(code, "图片请求超时或连接中断", 502) from None
        raise
    finally:
        _visual_request.reset(token)


def guard_visual_redirect(response):
    batch = _visual_request.get()
    if batch is not None and batch.sent and response.is_redirect:
        raise HostError("visual_redirect_rejected", "携带图片的请求发生重定向，请检查模型连接地址", 502)


def json_bytes(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8"))


def static_preview(raw, *, photo_edge=None, max_pixels=None):
    if not isinstance(raw, bytes) or not raw or len(raw) > 8 * 1024 * 1024:
        return None
    try:
        with Image.open(BytesIO(raw)) as source:
            if source.format not in {"PNG", "WEBP", "GIF", "JPEG"}:
                return None
            if photo_edge is None and max(source.size) > 224:
                return None
            if max_pixels is not None and source.width * source.height > max_pixels:
                return None
            if photo_edge:
                source.thumbnail((photo_edge, photo_edge), Image.Resampling.LANCZOS)
                frame = ImageOps.exif_transpose(source).convert("RGBA")
            else:
                frame = source.convert("RGBA")
            frame.info.clear()
            encoded = BytesIO()
            frame.save(encoded, format="PNG")
            return encoded.getvalue(), frame.size
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
        return None


class ReadChatImage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    media_id: str = Field(pattern=r"^[a-f0-9]{32}$", description="当前聊天记录里的图片编号")


READ_IMAGE = StructuredTool(name="read_chat_image", args_schema=ReadChatImage, response_format="content_and_artifact",
                            description="按编号查看本次聊天的照片或表情。需要看清图片且本步未附像素时调用。",
                            handle_tool_error=True, metadata={"title": "读取聊天图片"})


@dataclass(frozen=True)
class ChatImage:
    asset_id: str
    preview: Callable[[], bytes | None]
    edge: int
    max_pixels: int
    user_offset: int | None = None


def image_token_limit(vision):
    return vision.tokens_per_image or (1024 if reasoning_protocol(vision.base_url) == "deepseek" else None)


def photo_input(vision, *, can_read, window_tokens):
    mode = vision.mode if vision else "unknown"
    if mode == "tool" and not can_read:
        mode = "text"
    return {"mode": mode, "missing_budget": mode in ("user", "tool")
            and window_tokens is not None and image_token_limit(vision) is None}


class TurnImages:
    """持有本轮的新图和真实读图回执；传输后仅保留可按需再次读取的媒体。"""

    def __init__(self, host, session, vision):
        self.host = host
        self.session = session
        self.vision = vision
        self.current = {}
        self.pending = {}
        self.receipts = {}
        self.new_photos = set()
        self.delivery = {}

    def queue(self, parts, origin, *, quoted=False):
        for part in parts:
            if part["kind"] != "image" or not part.get("media_id"):
                continue
            if not quoted and not part.get("image_ref"):
                self.new_photos.add(part["media_id"])
            if self.vision and self.vision.mode == "user":
                self.pending.setdefault(part["media_id"], set()).add(origin)

    def image(self, media_id, user_offset=None):
        def pixels():
            if media_id in self.current:
                return self.current[media_id]
            return self.host.store.chat_image(self.session, media_id, pixels=True)

        return ChatImage(media_id, pixels, self.host.photo_model_edge, self.host.photo_max_pixels, user_offset)

    def read(self, media_id):
        if media_id not in self.current and not self.host.store.chat_image(self.session, media_id):
            raise ToolException("当前会话没有这张图片。")
        return "请求查看聊天图片 " + media_id + "，以本步实际附图为准。", self.image(media_id)

    def take(self, messages, budget, origins, candidates=(), *, tool_names, suffix_size=0):
        # 只记录本步的新上传。引用、后续工具重看和表情候选不改变原图的直传结果。
        self.delivery = {}
        if self.new_photos:
            info = photo_input(self.vision, can_read=READ_IMAGE.name in tool_names,
                               window_tokens=budget["window_tokens"] if budget else None)
            receipt = {"mode": info["mode"]}
            if info["mode"] == "tool" and info["missing_budget"]:
                receipt["reason"] = "unknown_image_tokens"
            self.delivery = {key: receipt.copy() for key in self.new_photos}
            self.new_photos.clear()
        if not self.vision or self.vision.mode == "text":
            return None
        entries = []
        if self.pending:
            users = [msg for msg in reversed(messages) if msg.type == "human"]
            for media_id, sources in self.pending.items():
                marker = "[聊天图片 " + media_id + "]"
                for offset, msg in enumerate(users, 1):
                    if (msg.id in sources or sources.intersection(origins.get(msg.id, ()))) and marker in msg.text:
                        entries.append((None, media_id, "host", self.image(media_id, offset)))
                        break
                else:
                    if media_id in self.delivery:
                        self.delivery[media_id].update(status="skipped", reason="input_unavailable")
        self.pending.clear()
        for msg in messages:
            if isinstance(msg, ToolMessage) and msg.id in self.receipts:
                image = self.receipts[msg.id]
                entries.append((msg.tool_call_id, image.asset_id, "host", image))
        self.receipts.clear()
        entries.extend(candidates)
        return CandidateImages(self.vision, entries, budget, suffix_size=suffix_size, delivery=self.delivery) if entries else None


class CandidateImages:
    """在文本拟合完成后，把当前输入或工具回执对应的图像块放入同一预算。"""

    def __init__(self, vision, entries, budget, *, suffix_size=0, delivery=None):
        self.vision = vision
        self.entries = entries
        self.delivery = delivery or {}
        self.suffix_size = suffix_size
        self.remaining = None
        if budget and budget["window_tokens"] is not None:
            self.remaining = budget["window_tokens"] - (budget["reserved_output_tokens"] or 0) - budget["estimated_input_tokens"]
        self.sent = []
        self.skipped = Counter()

    def attach(self, payload):
        messages = payload["messages"]
        receipts = {m["tool_call_id"]: m for m in messages if m["role"] == "tool"}
        groups = {}
        user_targets = {}
        users = [m for m in messages if m["role"] == "user"]
        for call_id, ref, owner, candidate in self.entries:
            if call_id is None and isinstance(candidate, ChatImage):
                marker = "[聊天图片 " + ref + "]"
                offset = candidate.user_offset
                target = users[-offset] if offset and offset <= len(users) else None
                if target is None or not isinstance(target.get("content"), str) or marker not in target["content"]:
                    self.skipped["input_unavailable"] += 1
                    if ref in self.delivery:
                        self.delivery[ref].update(status="skipped", reason="input_unavailable")
                    continue
                user_targets[ref] = target
            if call_id is None or call_id in receipts:
                key = (owner, candidate.asset_id, call_id if isinstance(candidate, ChatImage) else None)
                groups.setdefault(key, (call_id, candidate, []))[2].append(ref)
        def skip(reason, refs, target, photo):
            self.skipped[reason] += len(refs)
            if not photo:
                return
            for ref in refs:
                if ref in self.delivery:
                    self.delivery[ref].update(status="skipped", reason=reason)
            why = ("当前连接缺少每张图片的 Token 预算上界（unknown_image_tokens）"
                   if reason == "unknown_image_tokens" else reason)
            if target["role"] == "tool":
                target["content"] = f"聊天图片 {refs[0]} 未附在本次回执中，原因 {why}。"
                return
            text_blocks = [target] if isinstance(target["content"], str) else target["content"]
            for block in text_blocks:
                key = "content" if block is target else "text"
                if key in block:
                    for ref in refs:
                        block[key] = block[key].replace("[聊天图片 " + ref + "]", "[未附图片 " + ref + "] " + why)

        direct = reasoning_protocol(self.vision.base_url) == "deepseek"
        unit = image_token_limit(self.vision)
        room = INLINE_REQUEST_BYTES - json_bytes(payload)
        remaining = self.remaining
        visual_user = {"role": "user", "content": []}
        for call_id, candidate, refs in groups.values():
            photo = isinstance(candidate, ChatImage)
            label = ("聊天图片 " if photo else "候选图片 ref ") + " ".join(refs)
            target = (user_targets[refs[0]] if call_id is None else
                      receipts[call_id] if self.vision.mode == "tool" else visual_user)
            new_user = target is visual_user and not visual_user["content"]
            wrap = isinstance(target["content"], str)
            wrapper_cost = 0
            wrapper_bytes = 0
            if wrap:
                wrapper_bytes = json_bytes([{"type": "text", "text": target["content"]}]) - json_bytes(target["content"])
            if new_user:
                wrapper_bytes = json_bytes(visual_user) + 1
                wrapper_cost = 4
            tokens = (unit or 0) + wrapper_cost + len(local_tokenizer().encode_ordinary(label))
            if remaining is not None and (unit is None or remaining < tokens):
                skip("unknown_image_tokens" if unit is None else "context_budget", refs, receipts.get(call_id, target), photo)
                continue
            if (direct and len(self.sent) >= 600) or room <= wrapper_bytes:
                skip("request_limit", refs, receipts.get(call_id, target), photo)
                continue
            raw = candidate.preview()
            preview = (static_preview(raw, photo_edge=candidate.edge, max_pixels=candidate.max_pixels) if photo
                       else static_preview(raw))
            if preview is None:
                skip("unavailable", refs, receipts.get(call_id, target), photo)
                continue
            data, size = preview
            blocks = [{"type": "text", "text": label}, {"type": "image_url",
                      "image_url": {"url": "data:image/png;base64," + b64encode(data).decode("ascii")}}]
            # Each new block contributes a separating comma; the first block of a new user input has none.
            added = wrapper_bytes + sum(json_bytes(b) + 1 for b in blocks) - int(new_user)
            if added > room:
                skip("request_limit", refs, receipts.get(call_id, target), photo)
                continue
            if wrap:
                target["content"] = [{"type": "text", "text": target["content"]}]
            if new_user:
                messages.insert(len(messages) - self.suffix_size, visual_user)
            target["content"].extend(blocks)
            room -= added
            if remaining is not None:
                remaining -= tokens
            if photo and call_id is None and refs[0] in self.delivery:
                self.delivery[refs[0]].update(status="attached")
            self.sent.append({"refs": refs, "width": size[0], "height": size[1], **({"source": "chat"} if photo else {})})

    def report(self):
        return {"offered": len(self.entries), "sent": self.sent, "skipped": dict(self.skipped)}
