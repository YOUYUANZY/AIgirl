"""本机主题和聊天背景。版本视图与图片字节分开读取。"""

from hashlib import sha256
from io import BytesIO
import sqlite3
from typing import Annotated, Literal

from PIL import Image, ImageOps
from pydantic import BaseModel, Field, StringConstraints, model_validator

from .errors import HostError
from .image_inputs import PhotoUpload
from .store import Store


Owner = Annotated[str, StringConstraints(pattern=r"^(global|[0-9a-f]{32})$")]
Accent = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]


class Update(BaseModel, extra="forbid", strict=True):
    revision: int = Field(ge=0)
    theme: Literal["starfield", "pine", "mist", "rose"]
    accent: Accent | None
    transparency: int = Field(ge=0, le=100)
    blur: int = Field(ge=0, le=40)
    backgrounds: dict[Owner, str | None] = Field(default_factory=dict, max_length=2)

    @property
    def session(self) -> str | None:
        return next((key for key in self.backgrounds if key != "global"), None)

    @model_validator(mode="after")
    def single_companion(self):
        if len(self.backgrounds) > 1 and "global" not in self.backgrounds:
            raise ValueError("每次只能为一位伴侣更换背景")
        return self


def _encode(encoded: str, max_pixels: int, max_edge: int) -> bytes:
    upload = PhotoUpload.decode(encoded, max_pixels)
    try:
        with Image.open(BytesIO(upload.data)) as source:
            ImageOps.exif_transpose(source, in_place=True)
            image = source.convert("RGBA")
        image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
        image.info.clear()
        buffer = BytesIO()
        image.save(buffer, "WEBP", quality=90)
        return buffer.getvalue()
    except (OSError, ValueError, SyntaxError):
        raise HostError("invalid_photo", "无法处理这张背景图，请重新选择", 422) from None


def _view(db: sqlite3.Connection) -> dict:
    row = db.execute("SELECT revision,theme,accent,transparency,blur FROM appearance").fetchone()
    values = dict(row) if row else dict(revision=0, theme="starfield", accent=None, transparency=68, blur=18)
    return {**values, "backgrounds": dict(db.execute("SELECT owner,version FROM backgrounds"))}


def read(store: Store) -> dict:
    try:
        with store.transaction(snapshot=True) as db:
            return _view(db)
    except sqlite3.Error as error:
        raise HostError("appearance_read_failed", "无法读取外观设置", 500) from error


def background(store: Store, owner: Owner) -> bytes:
    try:
        with store.transaction() as db:
            row = db.execute("SELECT webp FROM backgrounds WHERE owner=?", (owner,)).fetchone()
    except sqlite3.Error as error:
        raise HostError("appearance_read_failed", "无法读取背景图", 500) from error
    if row is None:
        raise HostError("background_missing", "背景图未设置或已移除", 404)
    return row["webp"]


def save(store: Store, update: Update, max_pixels: int, max_edge: int) -> dict:
    # 耗时的图片处理放在写锁外。持锁后再次以数据库为准校验目标和修订。
    changes = {key: _encode(value, max_pixels, max_edge) if value is not None else None
               for key, value in update.backgrounds.items()}
    try:
        with store.transaction(write=True) as db:
            if update.session and not db.execute("SELECT 1 FROM companions WHERE id=?", (update.session,)).fetchone():
                raise HostError("session_missing", "伴侣不存在或已删除", 404)
            if _view(db)["revision"] != update.revision:
                raise HostError("appearance_conflict", "外观已在其他窗口更改，请重新载入", 409)
            db.execute("""INSERT OR REPLACE INTO appearance(id,revision,theme,accent,transparency,blur)
                          VALUES(1,?,?,?,?,?)""",
                       (update.revision + 1, update.theme, update.accent and update.accent.lower(),
                        update.transparency, update.blur))
            for owner, webp in changes.items():
                if webp is None:
                    db.execute("DELETE FROM backgrounds WHERE owner=?", (owner,))
                else:
                    db.execute("""INSERT OR REPLACE INTO backgrounds(owner,session,version,webp)
                                  VALUES(?,?,?,?)""",
                               (owner, None if owner == "global" else owner, sha256(webp).hexdigest(), webp))
            return _view(db)
    except sqlite3.Error as error:
        raise HostError("appearance_write_failed", "无法保存外观设置", 500) from error
