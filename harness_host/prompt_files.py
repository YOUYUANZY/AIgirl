"""宿主启动时读取随应用发行的即时聊天系统提示词。"""

from datetime import datetime
from pathlib import Path


_CHAT_PATH = Path(__file__).with_name("prompts") / "CHAT.md"
CHAT = _CHAT_PATH.read_text(encoding="utf-8-sig").strip()
_delivery = _CHAT_PATH.with_name("CHAT_DELIVERY.md").read_text(encoding="utf-8-sig").strip()
DELIVERY = dict(section.split("\n", 1) for section in _delivery.removeprefix("## ").split("\n## "))
if not CHAT:
    raise ValueError(f"模型指令文件为空：{_CHAT_PATH}")


def _event_time(stamp: str | None, seconds: int | None = None) -> str:
    if not stamp:
        return "时间未知"
    instant = datetime.fromisoformat(stamp)
    if instant.tzinfo is None:
        return "时间未知"
    local = instant.astimezone().isoformat(sep=" ", timespec="seconds")
    if seconds is None:
        return local
    # 直接使用触发快照的 UTC 秒差，跨夏令时也不按两处钟面读数相减。
    hours, minutes = divmod(seconds // 60, 60)
    parts = [f"{n} {unit}" for n, unit in ((hours, "小时"), (minutes, "分钟")) if n]
    elapsed = " ".join(parts) if parts else f"{seconds} 秒"
    return f"{local}（已过 {elapsed}）"


def event_prompt(trigger: dict, last_role: str | None) -> str:
    activity = []
    if last_role == "assistant" and (last_user := trigger["last_user_at"]):
        when = _event_time(last_user, trigger["since_last_user_seconds"])
        activity.append(DELIVERY["last_user"].format(time=when))
    if last_role:
        when = _event_time(trigger["last_message_at"], trigger["since_last_message_seconds"])
        label = "last_assistant" if last_role == "assistant" else "user_spoke_last"
        activity.append(DELIVERY[label].format(time=when))
    return DELIVERY["event"].format(local_now=_event_time(trigger["local_now"]), timezone=trigger["timezone"],
                                    activity="\n".join(activity) or DELIVERY["empty_history"])
