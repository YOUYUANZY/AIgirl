"""HTTP 与 Python SDK 共用的公开查询参数。"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, model_validator

from .logs import LogKind, LogLevel


OPERATION_PAGE_SIZE = 100
HISTORY_PAGE_SIZE = 20
Status = Literal["pending", "completed", "failed", "cancelled"]


def utc_bound(value: datetime | None):
    if value is None:
        return None
    # 已存时间只有毫秒精度，向上对齐保持左闭右开的比较结果。
    value += timedelta(microseconds=(-value.microsecond) % 1000)
    return value.astimezone(UTC).isoformat(timespec="milliseconds")


class Page(BaseModel):
    """按诊断记录写入顺序倒查的页参数。"""

    limit: Annotated[int, Field(ge=1, le=OPERATION_PAGE_SIZE)] = OPERATION_PAGE_SIZE

    def filters(self):
        return {key: value.hex if isinstance(value, UUID) else value
                for key, value in self.model_dump(exclude_none=True).items()}


class TimeRange(Page):
    """以操作发起时间过滤的分页查询。"""

    session_id: UUID | None = None
    started_from: AwareDatetime | None = None
    started_to: AwareDatetime | None = None

    def filters(self):
        values = super().filters()
        for key in ("started_from", "started_to"):
            if key in values:
                values[key] = utc_bound(getattr(self, key))
        return values


class OperationQuery(TimeRange):
    """操作历史的筛选和续页。"""

    before: UUID | None = None
    status: Status | None = None


class OperationRead(OperationQuery):
    view: Literal["full", "summary"] = "full"


class UsageQuery(TimeRange):
    """账本明细和可选的完整筛选范围合计。"""

    include_summary: bool = True

    before: Annotated[int, Field(gt=0)] | None = None
    model: str | None = None
    owner: str | None = None


class ToolQuery(Page):
    """历史工具执行记录的查找范围和续页。"""

    operation_id: UUID | None = None
    session_id: UUID | None = None
    before: Annotated[int, Field(gt=0)] | None = None


class EventQuery(Page):
    """从给定事件序号向后读取诊断事件。"""

    operation_id: UUID | None = None
    session_id: UUID | None = None
    after_ordinal: Annotated[int, Field(ge=0)] = 0


class LogScope(BaseModel):
    operation_id: UUID | None = None
    session_id: UUID | None = None

    def filters(self):
        return {key: value.hex for key in ("operation_id", "session_id") if (value := getattr(self, key)) is not None}


LogLabel = Annotated[str, StringConstraints(min_length=1, max_length=120)]
LogTagId = Annotated[str, StringConstraints(max_length=80, pattern=r"^(host\.[a-z][a-z0-9_]*|plugin\.[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*)$")]
LogOrdinal = Annotated[int, Field(gt=0)]


class LogQuery(EventQuery):
    """结构化摘要的范围、分类、标签与续页。"""

    kind: LogKind | None = None
    type: LogLabel | None = None
    emitter: LogLabel | None = None
    owner: LogLabel | None = None
    level: LogLevel | None = None
    min_level: LogLevel | None = None
    tag: Annotated[list[LogTagId], Field(max_length=16)] = Field(default_factory=list)
    at_from: AwareDatetime | None = None
    at_to: AwareDatetime | None = None

    def filters(self):
        values = super().filters()
        for key in ("at_from", "at_to"):
            if key in values:
                values[key] = utc_bound(getattr(self, key))
        return values


class HistoryQuery(BaseModel):
    """同一时间线内按消息 ID 定位的双向分页。"""

    before: UUID | None = None
    after: UUID | None = None
    limit: Annotated[int, Field(ge=1, le=OPERATION_PAGE_SIZE)] | None = None  # HTTP 不指定时兼容旧客户端。

    @model_validator(mode="after")
    def one_direction(self):
        if self.before and self.after:
            raise ValueError("before 和 after 只能指定一个")
        return self

    def filters(self):
        return {"before": self.before.hex if self.before else None,
                "after": self.after.hex if self.after else None, "limit": self.limit or HISTORY_PAGE_SIZE}


class HistorySearch(BaseModel):
    keyword: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None
    limit: Annotated[int, Field(ge=1, le=10)] = 3

    @model_validator(mode="after")
    def check_range(self):
        if not (self.keyword or self.start or self.end) or (self.start and self.end and self.start >= self.end):
            raise ValueError("请提供关键词或有效时间范围")
        return self
