"""原生设置的表单契约、实例密钥和即时聊天指令。"""

from hashlib import sha256
from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT
from tempfile import NamedTemporaryFile
from typing import Annotated
from uuid import uuid4
import os
import re

from threading import RLock
from pydantic import (AfterValidator, BaseModel, ConfigDict, Field, SecretStr, StringConstraints,
                      TypeAdapter, ValidationError, field_validator)

from . import prompt_files
from .prompt_tags import block
from .errors import HostError
from .logs import runtime_log
from .sdk import identifier, transcription_target


class PromptUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    text: str | None

    @field_validator("text")
    @classmethod
    def nonblank(cls, text):
        if text is not None and not text.strip():
            raise ValueError("请输入系统提示词")
        return text


def replace_text(path, text):
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


PageID = Annotated[str, AfterValidator(identifier)]
_pinned_pages = TypeAdapter(list[PageID])


class SidebarUpdate(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    page: PageID
    pinned: bool


class SidebarSettings:
    """按实例保存页面 ID。暂时未加载的插件仍保留选择。"""

    def __init__(self, root: Path):
        self.path = root / "settings" / "sidebar.json"
        self.lock = RLock()

    def read(self) -> list[str]:
        with self.lock:
            try:
                pages = _pinned_pages.validate_json(self.path.read_bytes(), strict=True)
                if len(set(pages)) != len(pages):
                    raise ValueError("侧栏页面重复")
                return pages
            except FileNotFoundError:
                return []
            except (ValueError, OSError) as error:
                raise HostError("sidebar_read_failed", "无法读取侧栏设置，请检查 settings/sidebar.json", 500) from error

    def save(self, update: SidebarUpdate) -> list[str]:
        with self.lock:
            pages = self.read()
            if (update.page in pages) == update.pinned:
                return pages
            if update.pinned:
                pages.append(update.page)
            else:
                pages.remove(update.page)
            try:
                replace_text(self.path, _pinned_pages.dump_json(pages).decode())
            except OSError as error:
                raise HostError("sidebar_write_failed", "保存侧栏设置失败", 500) from error
            return pages


UploadTarget = Annotated[str, AfterValidator(transcription_target)]
_transcription_grants = TypeAdapter(dict[str, UploadTarget])


class TranscriptionUpdate(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    upload_target: UploadTarget
    allowed: bool


class TranscriptionSettings:
    """按提供方保存一个接收目标。撤销或换目标时不影响其他服务。"""

    def __init__(self, root: Path):
        self.path = root / "settings" / "transcriptions.json"
        self.lock = RLock()

    def read(self) -> dict[str, str]:
        with self.lock:
            try:
                return _transcription_grants.validate_json(self.path.read_bytes(), strict=True)
            except FileNotFoundError:
                return {}
            except (OSError, ValidationError) as error:
                raise HostError("transcription_read_failed", "请检查 settings/transcriptions.json 录音授权", 500) from error

    def save(self, provider: str, update: TranscriptionUpdate):
        with self.lock:
            grants = self.read()
            if update.allowed:
                grants[provider] = update.upload_target
            else:
                grants.pop(provider, None)
            try:
                replace_text(self.path, _transcription_grants.dump_json(grants, indent=2).decode())
            except OSError as error:
                raise HostError("transcription_write_failed", "保存录音授权失败", 500) from error


class ChatPrompt:
    def __init__(self, root):
        self.path = root / "prompts" / "CHAT.md"

    def view(self):
        try:
            text = self.path.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            text = None
        except (OSError, UnicodeError) as error:
            raise HostError("prompt_read_failed", "无法读取实例的 UTF-8 即时聊天提示词", 500) from error
        effective = prompt_files.CHAT if text is None else text
        source = "builtin" if text is None else "instance"
        revision = sha256((source + "\0" + effective).encode()).hexdigest()
        return {"text": effective, "source": source, "revision": revision}

    def for_tools(self, names, *, view=None, reply_delivery="auto"):
        view = self.view() if view is None else view
        sections = [block("system_card", view["text"])]
        if names:
            sections.append(block("tools", ", ".join(sorted(names))))
        text, media = "send_text" in names, "send_media" in names
        # 强制发送由回合末尾的指令约束。双工具自动模式沿用实例自定的完整发送说明。
        if reply_delivery != "tools" and not (text and media and view["source"] == "instance"):
            mode = "text" if text else "media" if media else "plain"
            delivery = prompt_files.DELIVERY[mode]
            if text and media:
                delivery += "\n" + prompt_files.DELIVERY["share"]
            sections.append(block("delivery", delivery))
        return "\n\n".join(sections)

    def save(self, update):
        if update.revision != self.view()["revision"]:
            raise HostError("prompt_conflict", "系统提示词已更新，请重新载入", 409)
        try:
            if update.text is None:
                self.path.unlink(missing_ok=True)
            else:
                replace_text(self.path, update.text.replace("\r\n", "\n").replace("\r", "\n"))
        except OSError as error:
            raise HostError("prompt_write_failed", "保存即时聊天提示词失败", 500) from error
        return self.view()["revision"]


class LegacyChatPacing(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    input_wait_ms: int = Field(ge=0, le=2147483647)
    continue_wait_ms: int = Field(ge=0, le=2147483647)
    simulate_typing: bool
    characters_per_second: int = Field(gt=0, le=2147483647)
    max_typing_ms: int = Field(ge=0, le=2147483647)
    split_lines: bool


class ChatPacing(LegacyChatPacing):
    timeline_gap_minutes: int = Field(gt=0, le=2147483647)

    def resolve(self, settings: "ChatPacing | LegacyChatPacing | None"):
        """旧实例和旧客户端缺少显示间隔，分别沿用配置值和当前值。"""
        if settings is None or isinstance(settings, ChatPacing):
            return settings
        return ChatPacing(**settings.model_dump(), timeline_gap_minutes=self.timeline_gap_minutes)


class PacingUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    settings: ChatPacing | LegacyChatPacing | None


class PacingSettings:
    def __init__(self, root, defaults):
        self.path = root / "settings" / "chat_pacing.json"
        self.defaults = ChatPacing.model_validate(defaults)
        self.lock = RLock()
        try:
            saved = TypeAdapter(ChatPacing | LegacyChatPacing).validate_json(self.path.read_bytes())
            self.saved = self.defaults.resolve(saved)
        except FileNotFoundError:
            self.saved = None
        except (ValidationError, OSError) as error:
            raise HostError("pacing_read_failed", "无法读取聊天节奏设置", 500) from error

    @property
    def current(self):
        with self.lock:
            return self.saved or self.defaults

    def view(self):
        with self.lock:
            source = "instance" if self.saved else "config"
            current = self.current
            revision = sha256((source + current.model_dump_json()).encode()).hexdigest()
            return {"settings": current.model_dump(), "source": source, "revision": revision}

    def save(self, update):
        with self.lock:
            if update.revision != self.view()["revision"]:
                raise HostError("pacing_conflict", "聊天节奏已更新，请重新载入", 409)
            settings = self.current.resolve(update.settings)
            try:
                if settings is None:
                    self.path.unlink(missing_ok=True)
                else:
                    replace_text(self.path, settings.model_dump_json(indent=2))
            except OSError as error:
                raise HostError("pacing_write_failed", "保存聊天节奏失败", 500) from error
            self.saved = settings
            return self.view()


class InstanceCredentials:
    """凭据按地址和版本隔离，模型目录原子发布对新凭据的引用。"""

    def __init__(self, root, project):
        self.root = root / "credentials"
        self.project = project

    def directory(self, base_url, key_name):
        if not re.fullmatch(r"AIGIRL_NATIVE_[0-9a-f]{32}", key_name):
            return self.project
        slot = sha256((base_url + "\0" + key_name).encode()).hexdigest()
        return self.root / slot

    def stage(self, base_url, secret: SecretStr):
        name = "AIGIRL_NATIVE_" + uuid4().hex
        directory = self.directory(base_url, name)
        # API 密钥允许可打印的 ASCII 字符；dotenv 单引号内仅反斜线与引号需要转义。
        value = secret.get_secret_value().replace("\\", "\\\\").replace("'", "\\'")
        try:
            directory.mkdir(parents=True)
            with (directory / ".env").open("x", encoding="ascii") as file:
                file.write(f"{name}='{value}'\n")
                file.flush()
                os.fsync(file.fileno())
        except OSError as error:
            self.discard(directory)
            raise HostError("credential_write_failed", "无法保存实例 API Key", 500) from error
        return name

    def discard(self, directory):
        try:
            (directory / ".env").unlink(missing_ok=True)
            if directory.exists():
                directory.rmdir()
        except OSError:
            runtime_log("WARNING", "CREDENTIAL_CLEANUP_FAILED", "旧实例密钥未清理", component="host.models")

    def recover(self, connections):
        # 每个数据根独占一个宿主。异常退出可能发生在发布新配置的替换操作前后。
        live = {self.directory(c.base_url, c.api_key_env) for c in connections}
        try:
            for slot in self.root.iterdir():
                if (slot not in live and re.fullmatch(r"[0-9a-f]{64}", slot.name) and slot.is_dir()
                        and not getattr(slot.lstat(), "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT
                        and not slot.is_symlink()):
                    self.discard(slot)
        except FileNotFoundError:
            pass
        except OSError:
            runtime_log("WARNING", "CREDENTIAL_CLEANUP_FAILED", "无法检查未使用的实例凭据", component="host.models")
