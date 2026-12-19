"""回合产物契约，与发布方式和产品能力无关。"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import groupby
from re import fullmatch
from types import MappingProxyType
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage


@dataclass(frozen=True)
class PartKind:
    """共享读写路径使用的部件行为。"""

    textual: bool
    history_label: str


TEXT_PART_KINDS = MappingProxyType({
    "text": PartKind(textual=True, history_label=""),
})


@dataclass(frozen=True)
class PartDraft:
    """执行器交给聊天应用的待发布内容。"""

    kind: str
    content: str
    payload: dict[str, Any] = field(default_factory=dict)


def part_kind(kind: str, kinds: Mapping[str, PartKind] = TEXT_PART_KINDS) -> PartKind:
    if not fullmatch(r"[a-z0-9_]+", kind) or kind not in kinds:
        raise ValueError(f"未登记的聊天部件类型：{kind!r}")
    return kinds[kind]


def collect_parts(messages: Sequence[BaseMessage], *,
                  kinds: Mapping[str, PartKind] = TEXT_PART_KINDS, on_part=None) -> list[PartDraft]:
    """读取当前回合新增的 messages，返回按模型请求排序的部件。

    工具类型到 kinds 查询，未登记时抛出 ValueError。on_part 可接收部件、位置和来源工具消息。
    """
    parts = []
    # 每一步单独配对工具请求和回执，模型在后一步可重用请求 ID。
    groups = iter(groupby(messages, key=lambda message: isinstance(message, AIMessage)))
    for is_model, group in groups:
        if not is_model:
            continue
        replies = list(group)
        _, receipts = next(groups, (False, ()))
        artifacts = {message.tool_call_id: message for message in receipts if isinstance(message, ToolMessage)}
        for message in replies:
            if message.text.strip():
                parts.append(PartDraft("text", message.text))
            for call in message.tool_calls:
                receipt = artifacts.get(call["id"])
                for draft in (receipt.artifact or ()) if receipt else ():
                    part_kind(draft.kind, kinds)
                    if on_part is not None:
                        on_part(draft, len(parts), receipt)
                    parts.append(draft)
    return parts
