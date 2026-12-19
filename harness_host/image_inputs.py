"""Resolve a plugin image for publication and project its current meaning for one conversation."""
from base64 import b64decode
from binascii import Error as Base64Error
from dataclasses import dataclass, field
from hashlib import sha256
from io import BytesIO
from typing import Annotated

from PIL import Image
from uuid import uuid4

from harness import PartDraft
from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError

from .errors import HostError
from .sdk import Context


AssetID = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,80}$")]
MAX_IMAGE_BYTES = 8 * 1024 * 1024


class ImageRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,29}$")]
    id: AssetID
    lore: AssetID | None = None


@dataclass(frozen=True)
class PhotoUpload:
    data: bytes = field(repr=False)
    mime: str
    digest: str

    @classmethod
    def decode(cls, encoded, max_pixels):
        if len(encoded) > ((MAX_IMAGE_BYTES + 2) // 3) * 4:
            raise HostError("photo_too_large", "照片超过 8 MiB", 413)
        try:
            data = b64decode(encoded, validate=True)
            if len(data) > MAX_IMAGE_BYTES:
                raise HostError("photo_too_large", "照片超过 8 MiB", 413)
            with Image.open(BytesIO(data), formats=("PNG", "JPEG", "WEBP", "GIF")) as source:
                if source.width * source.height > max_pixels:
                    raise HostError("photo_too_large", f"照片超过 {max_pixels} 像素", 413)
                mime = Image.MIME[source.format]
                source.verify()
            with Image.open(BytesIO(data)) as source:
                source.load()
        except Image.DecompressionBombError:
            raise HostError("photo_too_large", "照片像素过多", 413) from None
        except (Base64Error, OSError, ValueError, SyntaxError):
            raise HostError("invalid_photo", "请选择有效的 PNG、JPEG、WebP 或 GIF 图片", 422) from None
        return cls(data, mime, sha256(data).hexdigest())


def identity(ref):
    return {"sha256": ref.digest} if isinstance(ref, PhotoUpload) else ref


def provider(host, owner, session, *, operation=None):
    plugin = host.plugins.active.get(owner)
    library = plugin.registry.image_libraries.get("images") if plugin else None
    if library is None:
        raise HostError("image_library_missing", "图片提供方未启用", 409)
    ctx = Context(host, plugin, operation, session, None, "image_library", readonly=operation is None)
    return library, ctx


def resolve(host, session, ref):
    if not ref:
        return None
    if isinstance(ref, PhotoUpload):
        return PartDraft("image", "照片", {"mime": ref.mime, "bytes": ref.data, "photo": identity(ref),
                                         "media_id": uuid4().hex})
    library, ctx = provider(host, ref["owner"], session)
    part = library.resolve(ctx, ref["id"], ref.get("lore"))
    if not isinstance(part, PartDraft) or part.kind != "image":
        raise HostError("image_missing", "素材已移除或不可用", 404)
    host._validate_parts([part])
    return PartDraft("image", part.content, {**part.payload, "image_ref": ref, "media_id": uuid4().hex})


def validate_source(part, owner):
    if "image_ref" not in part.payload:
        return
    try:
        ref = ImageRef.model_validate(part.payload["image_ref"])
    except ValidationError as error:
        raise HostError("invalid_image_ref", "图片引用格式无效", 422) from error
    if part.kind != "image" or ref.owner != owner:
        raise HostError("invalid_image_ref", "图片引用不属于当前提供方", 422)
    part.payload["image_ref"] = ref.model_dump(exclude_none=True)


def projected_parts(host, session, parts, vision=None):
    result = []
    for part in parts:
        ref = part.get("image_ref")
        if ref:
            meaning = ""
            try:
                library, ctx = provider(host, ref["owner"], session)
                meaning = library.describe(ctx, ref["id"], ref.get("lore"))
            except HostError as error:
                if error.code not in {"image_library_missing", "image_missing"}:
                    raise
            description = "[图片] " + part["content"]
            if meaning:
                description += "\n" + meaning
            part = {**part, "content": description}
        if vision and vision.mode != "text" and part["kind"] == "image" and part.get("media_id"):
            part = {**part, "content": part["content"] + " [聊天图片 " + part["media_id"] + "]"}
        elif part["kind"] == "image" and not ref:
            part = {**part, "content": "[图片，仅有文字记录] " + part["content"]}
        result.append(part)
    return result


def user_parts(text, image):
    parts = []
    if image:
        parts.append({"kind": "image", "content": image.content, **{key: image.payload[key]
                      for key in ("image_ref", "media_id") if key in image.payload}})
    if text or not image:
        parts.append({"kind": "text", "content": text})
    return parts


def model_input(host, session, text, image, vision=None):
    if not image:
        return text
    return "\n".join(p["content"] for p in projected_parts(host, session, user_parts(text, image), vision))


def attach_media(stored, draft):
    stored["media_id"] = stored.get("media_id") or uuid4().hex
    if draft.kind == "image" and draft.payload.get("image_ref"):
        stored["image_ref"] = draft.payload["image_ref"]
    return stored["media_id"]
