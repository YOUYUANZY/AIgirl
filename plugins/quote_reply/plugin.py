"""在聊天消息操作中启用引用回复。"""


def activate(registry):
    registry.message_quote("引用")
