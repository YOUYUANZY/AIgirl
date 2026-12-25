"""系统消息进入模型前分区。插件编排和编辑器复制使用原文。"""

from dataclasses import asdict
from html import escape
import re

from langchain_core.messages import BaseMessage

from .sdk import TurnInput


# 只转义会和宿主边界冲突的标签，保留正文里的 Markdown、代码和自定义标记。
_BOUNDARY = re.compile(
    r"<(?=/?(?:system_card|tools|delivery|role|material|preset|annotation|event|delivery_record)(?=[\s/>]))",
    re.IGNORECASE,
)


def block(tag: str, text: str, **attributes: str | None) -> str:
    attrs = "".join(f' {key}="{escape(value)}"' for key, value in attributes.items() if value)
    return f"<{tag}{attrs}>\n{_BOUNDARY.sub('&lt;', text)}\n</{tag}>"


def material_input(item: dict, ref: str = "") -> TurnInput:
    return TurnInput(ref, "role" if item.get("role_material") else "material", "system",
                     item.get("text") if item.get("readable", True) else None,
                     item.get("title", item["id"]), source=item.get("source"), item_id=item.get("item_id"),
                     position=item.get("position"), status=item["status"], copyable=item.get("copyable", False))


def model_text(item: TurnInput, content: str) -> str:
    if item.role != "system":
        return content
    if item.kind == "material":
        return block("material", content, source=item.source, title=item.title)
    if item.kind == "text":
        return block("preset", content, title=item.title)
    return block(item.kind, content)


def preview_row(item: TurnInput, message: BaseMessage | None) -> dict:
    row = asdict(item)
    row["_message_id"] = message.id if message else None
    if message is not None and item.text is not None:
        if item.copyable:
            row["copy_text"] = item.text
        row["text"] = message.text
    return row
