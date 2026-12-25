"""宿主启动时读取随应用发行的即时聊天系统提示词。"""

from pathlib import Path


_CHAT_PATH = Path(__file__).with_name("prompts") / "CHAT.md"
CHAT = _CHAT_PATH.read_text(encoding="utf-8-sig").strip()
_delivery = _CHAT_PATH.with_name("CHAT_DELIVERY.md").read_text(encoding="utf-8-sig").strip()
DELIVERY = dict(section.split("\n", 1) for section in _delivery.removeprefix("## ").split("\n## "))
if not CHAT:
    raise ValueError(f"模型指令文件为空：{_CHAT_PATH}")


def event_prompt(trigger):
    values = {}
    for name, value in trigger.items():
        if value is None:
            values[name] = "未知"
        elif name.endswith("_seconds"):
            values[name] = f"{value} 秒"
        else:
            values[name] = value
    return DELIVERY["event"].format(**values)
