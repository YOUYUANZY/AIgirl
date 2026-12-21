"""本机头像只保留用于显示的缩略图，与聊天附件分开。"""

from hashlib import sha256
from io import BytesIO
import sqlite3
from typing import Literal
from uuid import UUID

from PIL import Image, ImageOps
from pydantic import BaseModel

from .errors import HostError
from .image_inputs import PhotoUpload
from .store import Store


Owner = Literal["user"] | UUID


class AvatarUpdate(BaseModel, extra="forbid"):
    photo: str | None


def thumbnail(encoded: str, max_pixels: int) -> bytes:
    upload = PhotoUpload.decode(encoded, max_pixels)
    try:
        with Image.open(BytesIO(upload.data)) as source:
            ImageOps.exif_transpose(source, in_place=True)
            image = ImageOps.fit(source.convert("RGBA"), (256, 256), Image.Resampling.LANCZOS)
        image.info.clear()
        buffer = BytesIO()
        image.save(buffer, "PNG")
        return buffer.getvalue()
    except (OSError, ValueError, SyntaxError):
        raise HostError("invalid_photo", "无法处理这张图片，请重新选择", 422) from None


def versions(store: Store) -> dict[str, str]:
    try:
        with store.transaction() as db:
            return dict(db.execute("SELECT owner, version FROM avatars"))
    except sqlite3.Error as error:
        raise HostError("avatar_read_failed", "无法读取头像列表", 500) from error


def read(store: Store, owner: Owner) -> bytes:
    key = owner.hex if isinstance(owner, UUID) else owner
    try:
        with store.transaction() as db:
            row = db.execute("SELECT png FROM avatars WHERE owner=?", (key,)).fetchone()
    except sqlite3.Error as error:
        raise HostError("avatar_read_failed", "无法读取头像", 500) from error
    if row is None:
        raise HostError("avatar_missing", "头像未设置或已移除", 404)
    return row["png"]


def save(store: Store, session: str | None, photo: str | None, max_pixels: int) -> dict:
    owner = session or "user"
    png = thumbnail(photo, max_pixels) if photo is not None else None
    version = sha256(png).hexdigest() if png else None
    try:
        with store.transaction(write=True) as db:
            if session and not db.execute("SELECT 1 FROM companions WHERE id=?", (session,)).fetchone():
                raise HostError("session_missing", "伴侣不存在或已删除", 404)
            if png is None:
                db.execute("DELETE FROM avatars WHERE owner=?", (owner,))
            else:
                db.execute("""INSERT INTO avatars(owner, session, version, png) VALUES(?,?,?,?)
                    ON CONFLICT(owner) DO UPDATE SET version=excluded.version, png=excluded.png""",
                           (owner, session, version, png))
    except sqlite3.Error as error:
        raise HostError("avatar_write_failed", "无法保存头像", 500) from error
    return {"owner": owner, "version": version}
