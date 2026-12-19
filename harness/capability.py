"""调用方可登记的能力声明。"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from .parts import PartKind


@dataclass(frozen=True)
class Capability:
    """把某项能力的发送条件、工具和静态产物类型交给宿主组装。"""

    enabled: Callable
    tools: Callable
    prompt: str = ""
    parts: Mapping[str, PartKind] = field(default_factory=dict)


def select_capabilities(capabilities: Mapping[str, Capability], **context) -> dict:
    # None 表示本轮未选中，空配置仍然是一项有效能力。
    selected = {}
    for name, capability in capabilities.items():
        options = capability.enabled(**context)
        if options is not None:
            selected[name] = options
    return selected


def build_tools(capabilities: Mapping[str, Capability], selected: Mapping, **execution) -> list:
    return [tool for name, options in selected.items() for tool in capabilities[name].tools(options, **execution)]
