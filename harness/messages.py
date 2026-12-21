"""独立内核的默认消息组装。"""

from collections.abc import Sequence

from langchain_core.messages import BaseMessage


def assemble_messages(
    current_input: BaseMessage,
    *,
    before_history: Sequence[BaseMessage] = (),
    history: Sequence[BaseMessage] = (),
    before_input: Sequence[BaseMessage] = (),
) -> list[BaseMessage]:
    """按默认顺序组装已确定角色的材料和本次输入。"""
    return [*before_history, *history, *before_input, current_input]
