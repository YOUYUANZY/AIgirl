"""单次操作的模型步数、用量和费用计算。"""

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP


class ModelStepLimitError(RuntimeError):
    """本次回合无法再取得模型步骤。"""


@dataclass
class Metering:
    """跨同一次操作的主回合和子回合共享的计量。"""

    max_model_steps: int
    steps: list[dict] = field(default_factory=list)
    model_calls: int = 0

    def claim_model_step(self, limit: int) -> None:
        """从操作计量获取一步，达到本回合累计 limit 时抛出 ModelStepLimitError。"""
        if self.model_calls >= min(limit, self.max_model_steps):
            raise ModelStepLimitError("本轮 Agent 已达到模型步骤上限。")
        self.model_calls += 1


@dataclass(frozen=True)
class UsageTotals:
    """账本投影和聊天回执共用的费用及 Token 汇总。"""

    cost_microusd: int | None
    provider_reported_cost_usd: str | None
    cost_source: str
    input_tokens: int | None
    output_tokens: int | None

    @property
    def total_tokens(self) -> int | None:
        if self.input_tokens is None or self.output_tokens is None:
            return None
        return self.input_tokens + self.output_tokens


def summarize_usage(steps: list[dict]) -> UsageTotals:
    """汇总 steps 的费用与 Token，保留未知值，并在合计后执行微美元舍入。"""
    known = bool(steps) and all(step["cost_usd"] is not None for step in steps)
    total = sum((Decimal(step["cost_usd"]) for step in steps), Decimal(0)) if known else None
    reported = known and all(step.get("reported", False) for step in steps)
    micros = int((total * 10**6).quantize(Decimal(1), rounding=ROUND_HALF_UP)) if total is not None else None
    # 聊天账本使用聊天 Token，只有嵌入的操作使用其单独的用量。
    measured = [step for step in steps if step["kind"] == "chat"] or steps
    tokens = [
        sum(step[key] for step in measured) if measured and all(step[key] is not None for step in measured) else None
        for key in ("input_tokens", "output_tokens")
    ]
    source = "provider_reported" if reported else "estimated" if known else "unknown"
    return UsageTotals(micros, str(total) if reported else None, source, *tokens)
