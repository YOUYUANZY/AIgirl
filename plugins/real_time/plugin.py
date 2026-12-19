from datetime import datetime
from functools import partial
from pathlib import Path
from tomllib import load

from harness_host.sdk import Context, MaterialSource, Registrar


ROOT = Path(__file__).parent
FORMAT = (ROOT / "prompts" / "local_time.md").read_text(encoding="utf-8").strip()


def local_time(context: Context, minimum_gap_seconds: int) -> str | None:
    turn = context.turn
    if turn is None or not turn.input_created_at:
        return None
    previous = context.history_page(limit=1)["items"]
    if not previous or not previous[0]["created_at"]:
        return None
    try:
        received = datetime.fromisoformat(turn.input_created_at)
        last = datetime.fromisoformat(previous[0]["created_at"])
    except ValueError:
        return None
    if received.tzinfo is None or last.tzinfo is None:
        return None
    seconds = (received - last).total_seconds()
    if seconds < minimum_gap_seconds:
        return None
    now = datetime.fromisoformat(turn.now).astimezone()
    weekday = "一二三四五六日"[now.weekday()]
    if seconds >= 86400:
        gap = f"{int(seconds // 86400)} 天"
    elif seconds >= 3600:
        gap = f"{int(seconds // 3600)} 小时"
    else:
        gap = f"{int(seconds // 60)} 分钟"
    return FORMAT.format(time=now.isoformat(sep=" ", timespec="minutes"), weekday=weekday, gap=gap)


def activate(registry: Registrar) -> None:
    with (ROOT / "config.toml").open("rb") as file:
        minimum_gap = load(file)["minimum_gap_minutes"]
    if type(minimum_gap) is not int or minimum_gap < 0:
        raise ValueError("minimum_gap_minutes 须为非负整数")
    registry.context("local_time", partial(local_time, minimum_gap_seconds=minimum_gap * 60), when={"preview": True},
                     source=MaterialSource("现实时间", position="before_current_input"))
