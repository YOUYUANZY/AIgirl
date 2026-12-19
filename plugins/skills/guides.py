"""技能库及其全局默认、个人选择和聊天材料。"""

from pathlib import Path
from tomllib import load
from typing import Annotated
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from harness_host.sdk import PluginError


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
ToolName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*(?:__[a-z][a-z0-9]*(?:_[a-z0-9]+)*)?$")]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Guide(Record):
    title: Text
    tools: list[ToolName] = Field(min_length=1)
    body: Text
    enabled: bool = True

    @field_validator("tools")
    @classmethod
    def unique_names(cls, tools):
        return list(dict.fromkeys(tools))

    def section(self) -> str:
        return f"## {self.title}（{'、'.join(self.tools)}）\n{self.body}"


class Settings(Record):
    max_enabled_chars: int = Field(gt=0)
    builtin: dict[str, Guide]

    @classmethod
    def read(cls, root: Path):
        with (root / "config.toml").open("rb") as stream:
            config = load(stream)
        for key, fields in config["builtin"].items():
            fields["body"] = (root / "guides" / f"{key}.md").read_text(encoding="utf-8")
        return cls.model_validate(config)


class Library(Record):
    revision: int = 0
    edits: dict[str, dict[str, str | bool]] = Field(default_factory=dict)
    custom: dict[str, Guide] = Field(default_factory=dict)
    choices: dict[str, dict[str, bool]] = Field(default_factory=dict)

    def guides(self, settings: Settings) -> dict[str, Guide]:
        builtins = {key: guide.model_copy(update=self.edits.get(key, {})) for key, guide in settings.builtin.items()}
        return {**builtins, **self.custom}

    def active(self, settings: Settings, session: str | None) -> list[Guide]:
        choices = self.choices.get(session, {})
        return [guide for key, guide in self.guides(settings).items() if choices.get(key, guide.enabled)]

    def size(self, settings: Settings, session: str | None) -> int:
        return len(compose(self.active(settings, session)))

    def save(self, settings: Settings, key: str | None, guide: Guide) -> str:
        if key is None:
            key = uuid4().hex
            self.custom[key] = guide
        elif key in settings.builtin:
            original = settings.builtin[key]
            if original.title != guide.title or original.tools != guide.tools:
                raise PluginError("skill_fixed", "内置技能的名称和必要工具不可修改", 422)
            changes = {k: v for k, v in guide.model_dump().items() if v != getattr(original, k)}
            if changes:
                self.edits[key] = changes
            else:
                self.edits.pop(key, None)
        elif key in self.custom:
            self.custom[key] = guide
        else:
            raise PluginError("skill_missing", "技能已不存在，请重新载入", 409)
        self.revision += 1
        return key

    def delete(self, settings: Settings, key: str):
        if key in settings.builtin:
            raise PluginError("skill_fixed", "内置技能可以关闭，不能删除", 422)
        if self.custom.pop(key, None) is None:
            raise PluginError("skill_missing", "技能已不存在，请重新载入", 409)
        for session in list(self.choices):
            self.choose(session, key, None)
        self.revision += 1

    def choose(self, session: str, key: str, enabled: bool | None):
        if enabled is None:
            self.choices.get(session, {}).pop(key, None)
            if not self.choices.get(session):
                self.choices.pop(session, None)
        else:
            # 明确选择与当前默认值相同时也要留下，以便日后反转全局开关。
            self.choices.setdefault(session, {})[key] = enabled


def compose(guides: list[Guide]) -> str:
    return "\n\n".join(guide.section() for guide in guides)
