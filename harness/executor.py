"""用一次 LangChain 执行准备好的消息、工具及调用策略。"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import json
from typing import Literal

from langchain.agents import create_agent
from langchain.agents.middleware import wrap_model_call
from langchain_core.messages import BaseMessage, ToolMessage

from .metering import Metering


StepDecision = bool | Literal["discard"]


@dataclass(frozen=True)
class ExecutionResult:
    messages: list[BaseMessage]
    reason: Literal["model_output", "tool_receipt", "tool_receipt_at_limit", "no_output", "boundary"]


@dataclass(frozen=True)
class TurnBoundaries:
    """宿主提供的请求定稿和单步收尾接入点。"""

    before_request: Callable[[], Sequence[BaseMessage]]
    after_step: Callable[[Sequence[BaseMessage]], StepDecision]


def run_turn(messages: Sequence[BaseMessage], model, tools: Sequence, meter: Metering, *,
             middleware: Sequence = (), reserve_steps: int = 0,
             stop_after_tool_at_limit: bool = False) -> list[BaseMessage]:
    """调用 model 执行 messages 和 tools，返回新增的模型及工具消息。

    meter 与同一操作的子回合共享。middleware 由调用方绑定模型策略。
    reserve_steps 为调用方保留模型步骤，stop_after_tool_at_limit 允许最后一步
    的工具回执直接结束子回合。模型、工具或步骤错误由调用方处理。
    """
    return execute_turn(messages, model, tools, meter, middleware=middleware, reserve_steps=reserve_steps,
                        stop_after_tool_at_limit=stop_after_tool_at_limit).messages


def execute_turn(messages: Sequence[BaseMessage], model, tools: Sequence, meter: Metering, *,
                 middleware: Sequence = (), reserve_steps: int = 0,
                 stop_after_tool_at_limit: bool = False,
                 boundaries: TurnBoundaries | None = None) -> ExecutionResult:
    limit = meter.max_model_steps - reserve_steps
    config = {"recursion_limit": 2 * meter.max_model_steps + 3, "max_concurrency": 1}

    def unhandled_calls(step):
        receipts = {m.tool_call_id for m in step if isinstance(m, ToolMessage)}
        rejected = []
        for message in step:
            for calls, code in ((getattr(message, "invalid_tool_calls", ()), "invalid_tool_arguments"),
                                (getattr(message, "tool_calls", ()) if not tools else (), "tool_unavailable")):
                for call in calls:
                    if call["id"] and call["id"] not in receipts:
                        rejected.append(ToolMessage(content=json.dumps({"code": code}), tool_call_id=call["id"], status="error"))
                        receipts.add(call["id"])
        return rejected

    if boundaries is not None:
        agent = create_agent(model, tools=list(tools), middleware=list(middleware),
                             interrupt_after=["tools"] if tools else None)
        state = list(messages)
        while True:
            meter.claim_model_step(limit)
            state.extend(boundaries.before_request())
            start = len(state)
            state = agent.invoke({"messages": state}, config)["messages"]
            step = state[start:]
            rejected = unhandled_calls(step)
            state.extend(rejected)
            decision = boundaries.after_step([*step, *rejected])
            if decision == "discard":
                del state[start:]
            elif not decision:
                return ExecutionResult(state[len(messages):], "boundary")

    @wrap_model_call
    def claim_step(request, handler):
        # 在中间件和实际 SDK 调用之外计数，同步重试仍是同一执行步骤。
        meter.claim_model_step(limit)
        return handler(request)

    agent = create_agent(model, tools=list(tools), middleware=[claim_step, *middleware])
    state = {"messages": list(messages)}
    if not stop_after_tool_at_limit:
        current = list(messages)
        while True:
            new = agent.invoke({"messages": current}, config)["messages"][len(current):]
            current.extend(new)
            rejected = unhandled_calls(new) if not tools else []
            if not rejected:
                break
            current.extend(rejected)
        output = current[len(messages):]
    else:
        # 子回合可以用最后一个模型步骤实际产生的工具回执收尾。
        output = []
        stream = agent.stream(state, config, stream_mode="values")
        try:
            for node in stream:
                output = node["messages"][len(messages):]
                if meter.model_calls >= limit and output and isinstance(output[-1], ToolMessage):
                    return ExecutionResult(output, "tool_receipt_at_limit")
        finally:
            stream.close()

    if not output:
        return ExecutionResult(output, "no_output")
    if isinstance(output[-1], ToolMessage):
        return ExecutionResult(output, "tool_receipt")
    return ExecutionResult(output, "model_output")
