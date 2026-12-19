"""插件的运行参数、工作技能与每位伴侣独立的开关。"""

from pathlib import Path
import tomllib
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, field_validator


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Limits(Record):
    daily_jobs: PositiveInt
    job_steps: PositiveInt
    resident_tokens: PositiveInt
    diary_hour: int = Field(ge=0, le=23)
    resident_hours: list[int] = Field(min_length=2, max_length=2)
    batch_tokens: PositiveInt
    batch_reserve_tokens: PositiveInt
    page_size: PositiveInt
    read_chars: PositiveInt
    search_results: PositiveInt

    @classmethod
    def load(cls):
        config = cls.model_validate(tomllib.loads(Path(__file__).with_name("config.toml").read_text("utf-8")))
        if not config.diary_hour <= config.resident_hours[0] < config.resident_hours[1] <= 23:
            raise ValueError("请按顺序设置日记和两次常驻检查小时")
        return config

    def for_session(self, state):
        options = state["options"]
        return self.model_copy(update={"job_steps": options.get("job_steps", self.job_steps),
                                       "batch_tokens": options.get("batch_tokens", self.batch_tokens),
                                       "daily_jobs": options.get("daily_jobs", self.daily_jobs)})


class Choices(Record):
    enabled: bool = False
    delegate: bool = False
    automatic: bool = False
    frequency: Literal[1, 2] = 1


class Configure(Choices):
    revision: int
    job_steps: PositiveInt | None = None
    daily_jobs: PositiveInt | None = None
    batch_tokens: PositiveInt | None = None
    prompts: dict[Literal["work", "diary", "recap", "resident", "request"], str] | None = None

    @field_validator("job_steps", "daily_jobs", "batch_tokens", "prompts")
    @classmethod
    def nonempty(cls, value):
        if value is None or isinstance(value, dict) and any(not text.strip() for text in value.values()):
            raise ValueError("请选择有效额度或输入自定义指令")
        return value


class Edit(Record):
    path: str
    revision: str
    text: str


class Organize(Record):
    kind: Literal["daily", "resident", "request"]
    day: str = ""
    message_id: str | None = None
    revision: int | None = None
    model_id: str | None = None


class Instructions:
    """页面和执行共用各任务的组装顺序、内置文案和当前覆盖项。"""

    tasks = {"daily": "diary", "weekly": "recap", "monthly": "recap", "yearly": "recap",
             "resident": "resident", "request": "request"}
    separator = "\n\n"

    def __init__(self):
        root = Path(__file__).with_name("skills")
        self.parts = {kind: ["work", key, "protocol"] for kind, key in self.tasks.items()}
        self.defaults = {key: (root / (key + ".md")).read_text("utf-8").strip()
                         for key in dict.fromkeys(["work", *self.tasks.values(), "protocol"])}

    def view(self, state):
        return {"revision": state["revision"], "defaults": self.defaults, "custom": state.get("prompts", {}),
                "parts": self.parts, "separator": self.separator}

    def compose(self, kind, state):
        custom = state.get("prompts", {})
        return self.separator.join(custom.get(key, self.defaults[key]) for key in self.parts[kind])
