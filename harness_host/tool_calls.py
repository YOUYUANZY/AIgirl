"""在宿主执行边界记录模型工具请求和实际工具结果。"""

from collections import defaultdict, deque
from time import monotonic
from uuid import uuid4

from langchain.agents.middleware import wrap_tool_call
from langchain_core.messages import ToolMessage, convert_to_messages
from langgraph.types import Command

from .sdk import _dispatch


def terminating_receipt(response, tool_call_id):
    """从 response 取得匹配 tool_call_id 的实际回执，将图命令的消息转为 SDK 对象。"""
    outputs = response if isinstance(response, list) else [response]
    for item in outputs:
        if isinstance(item, ToolMessage) and item.tool_call_id == tool_call_id:
            return item
        if isinstance(item, Command) and isinstance(item.update, dict):
            messages = convert_to_messages(item.update.get("messages", []))
            for message in messages:
                if isinstance(message, ToolMessage) and message.tool_call_id == tool_call_id:
                    item.update["messages"] = messages
                    return message
    return None


class ToolCalls:
    """关联单个执行图中的工具请求、执行和返回回执。"""

    def __init__(self, host, operation, owners, execution_id, model_owner, *, interactive=None, images=None):
        self.host = host
        self.operation = operation
        self.owners = owners
        self.execution_id = execution_id
        self.model_owner = model_owner
        self.interactive = interactive
        self.images = images
        self.pending_by_tool_request = defaultdict(deque)
        self.tool_call_by_receipt_id = {}

    def requested(self, model_call_id, message):
        for item in [*message.tool_calls, *message.invalid_tool_calls]:
            tool = item["name"] or ""
            tool_id = item["id"]
            owner = self.owners.get(tool, "host")
            args = item.get("args")
            arguments = {key: type(value).__name__ for key, value in args.items()} if isinstance(args, dict) else None
            call = self.host.store.tool_request(self.operation, model_call_id, tool_id, owner, tool, arguments)
            self.host.event(self.operation, owner, "tool_requested",
                            {"id": call, "model_call_id": model_call_id, "tool_call_id": tool_id, "tool": tool},
                            refs={"execution_id": self.execution_id,
                                  "model_call": {"owner": self.model_owner, "call_id": model_call_id}})
            if item in message.invalid_tool_calls:
                self.finish(call, owner, "rejected", error={"code": "invalid_tool_arguments"})
            elif tool not in self.owners:
                self.finish(call, owner, "rejected", error={"code": "tool_unavailable"})
            else:
                self.pending_by_tool_request[tool, tool_id].append((call, owner))

    def finish(self, call, owner, status, **details):
        self.host.store.tool_transition(call, status, **details)
        self.host.event(self.operation, owner, "tool_finished", {"id": call, "status": status, **details},
                        refs={"execution_id": self.execution_id})

    def flush(self):
        """关闭执行未到达工具节点的请求，区分停止和执行拒绝。"""
        cancelled = self.host.cancel_requested(self.operation)
        for queued in self.pending_by_tool_request.values():
            for call, owner in queued:
                self.finish(call, owner, "cancelled" if cancelled else "rejected",
                            error={"code": "cancel_requested" if cancelled else "tool_not_dispatched"})
        self.pending_by_tool_request.clear()

    def middleware(self):
        @wrap_tool_call
        def observe_tool(request, handler):
            item = request.tool_call
            if item["name"] not in self.owners:
                return ToolMessage(content='{"code":"tool_unavailable"}', tool_call_id=item["id"], status="error")
            queue = self.pending_by_tool_request[item["name"], item["id"]]
            if not queue:
                return handler(request)
            call, owner = queue.popleft()
            if self.interactive is None and self.host.cancel_requested(self.operation):
                self.finish(call, owner, "cancelled", error={"code": "cancel_requested"})
                return ToolMessage(content="操作已请求停止", tool_call_id=item["id"], status="error")

            start = monotonic()
            def started():
                self.host.event(self.operation, owner, "tool_started", {"id": call},
                                refs={"execution_id": self.execution_id})

            media_id = None
            source = self.interactive.input_source if self.interactive else None
            token = _dispatch.set((self.operation, owner, source) if self.model_owner == "host" else ())
            try:
                if self.interactive is None:
                    self.host.store.tool_transition(call, "running")
                    started()
                    response = handler(request)
                else:
                    response, media_id = self.interactive.dispatch(item, call, lambda: handler(request),
                                                                   on_dispatch=started)
            except Exception as error:
                publication = getattr(error, "publication", None)
                result = {"result": publication} if publication else {}
                if getattr(error, "code", None) == "sequence_in_progress":
                    return ToolMessage(content='{"code":"sequence_in_progress"}', tool_call_id=item["id"], status="error")
                if getattr(error, "receipt", None) is not None:
                    self.finish(call, owner, "cancelled" if error.code == "operation_cancelled" else "rejected",
                                error={"code": error.code}, **result)
                    return error.receipt
                self.host.failure(self.operation, owner, "tool_failed", error,
                                  refs={"execution_id": self.execution_id, "tool_call_id": call})
                self.finish(call, owner, "failed", duration_ms=round((monotonic() - start) * 1000),
                            error={"code": getattr(error, "code", None) or type(error).__name__}, **result)
                raise

            finally:
                _dispatch.reset(token)

            # 从 SDK 实际回执提取诊断，保留图命令和已指定的消息身份。
            duration = round((monotonic() - start) * 1000)
            receipt = terminating_receipt(response, item["id"])
            if receipt is not None:
                if receipt.id is None:
                    receipt.id = uuid4().hex
                self.tool_call_by_receipt_id[receipt.id] = call
                if item["name"] == "read_chat_image" and self.images is not None and receipt.artifact is not None:
                    self.images.receipts[receipt.id] = receipt.artifact
                    receipt.artifact = None
            if receipt is not None and receipt.status == "error":
                self.finish(call, owner, "failed", duration_ms=duration, error={"code": "tool_error"})
            else:
                summary = receipt.text[:240] if receipt is not None else None
                publication = (receipt.response_metadata.get("publication", {}) if
                               receipt is not None and owner == "host" and item["name"] == "send_text" else {})
                self.finish(call, owner, "completed", duration_ms=duration,
                            result={"summary": summary, "media_ids": [media_id] if media_id else [], **publication})
            return response

        return observe_tool
