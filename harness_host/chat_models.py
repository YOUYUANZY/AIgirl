"""主伴侣模型偏好、目录和生效推理的共同解析。"""

from typing import Annotated

from pydantic import Field

from .errors import HostError
from .model_config import DEFAULT_USE, ConfigRecord, Key
from .reasoning import Choice, effective_reasoning


class ChatModelSelection(ConfigRecord):
    revision: Annotated[int, Field(strict=True, ge=0)]
    catalog_revision: Annotated[int, Field(strict=True, ge=0)]
    model_id: Key | None = None
    effort: Choice = None


def selected_model(snapshot, preference):
    return preference["model_id"] or snapshot.selected(DEFAULT_USE) or None


def selected_effort(preference, model_id):
    return preference["effort"] if preference["effort_model_id"] == model_id else None


def chat_model_state(snapshot, preference):
    model_id = selected_model(snapshot, preference)
    current = snapshot.chat_option(model_id) if model_id else None
    choice = selected_effort(preference, model_id)
    error = None
    reasoning = None
    if current is None or not current["available"] or model_id not in snapshot.companion_ids():
        error = "请为主伴侣选择可用模型"
    else:
        try:
            reasoning = effective_reasoning(current["reasoning"], choice)
        except HostError as conflict:
            error = str(conflict)
    return {"revision": preference["revision"], "catalog_revision": snapshot.saved.revision,
            "model_id": preference["model_id"], "default_model_id": snapshot.selected(DEFAULT_USE) or None,
            "effort": choice, "current": current, "reasoning": reasoning,
            "error": error, "candidates": [snapshot.chat_option(key) for key in snapshot.companion_ids()]}


def ensure_candidate(snapshot, model_id):
    if model_id not in snapshot.companion_ids() or not snapshot.chat_option(model_id)["available"]:
        raise HostError("chat_model_unavailable", "主伴侣所选模型当前不可用，请重新选择", 409)
