"""按需查本位伴侣的聊天原文。"""
from datetime import date, datetime, time, timedelta
from pathlib import Path
from tomllib import load

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, TypeAdapter


DESCRIPTION = "记不清和对方聊过的细节时，用关键词或本地日期范围翻查本会话原话。结果含命中及前后文。"


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keyword: str | None = Field(None, min_length=1, max_length=200)
    start_date: date | None = Field(None, description="起始日期，含当日")
    end_date: date | None = Field(None, description="结束日期，含当日")


def activate(registry):
    with (Path(__file__).parent / "config.toml").open("rb") as handle:
        config = load(handle)
    limit = TypeAdapter(PositiveInt).validate_python(config["max_matches"])
    chars = TypeAdapter(PositiveInt).validate_python(config["excerpt_chars"])
    if limit > 10:
        raise ValueError("单次最多检索十处命中")

    def factory(context):
        def search(keyword=None, start_date=None, end_date=None):
            try:
                start = datetime.combine(start_date, time.min).astimezone() if start_date else None
                end = datetime.combine(end_date + timedelta(days=1), time.min).astimezone() if end_date else None
                result = context.search_history(keyword=keyword, start=start, end=end, limit=limit)
            except (ValueError, OverflowError):
                return {"error": "请提供关键词或有效的本地日期范围"}
            for row in result["items"]:
                if row["created_at"]:
                    row["created_at"] = datetime.fromisoformat(row["created_at"]).astimezone().isoformat(timespec="minutes")
                body = row["content"]
                pos = body.lower().find(keyword.strip().lower()) if keyword and row["match"] else 0
                left = min(max(0, pos - chars // 3), max(0, len(body) - chars))
                row["content"] = ("…" if left else "") + body[left:left + chars] + ("…" if left + chars < len(body) else "")
            return result
        return StructuredTool.from_function(search, name="search", description=DESCRIPTION, args_schema=Query,
                                            handle_validation_error=True)

    registry.tool("search", factory, description=DESCRIPTION, args_schema=Query, interactive=True,
                  produces_media=False, title="查聊天记录", definition_mode="declared")
