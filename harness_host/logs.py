"""原生诊断分类、摘要与进程日志。"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
import json
import logging
from math import isfinite
from re import sub
from typing import Literal, get_args
from uuid import uuid4


LogLevel = Literal["DEBUG", "INFO", "WARN", "ERROR"]
LogKind = Literal["operation", "turn", "model", "tool", "publication", "transport", "desktop", "session", "plugin"]
LEVELS = {name: number for number, name in enumerate(get_args(LogLevel), 1)}
LEVEL_NAMES = {number: name for name, number in LEVELS.items()}
PROCESS_LOG = logging.getLogger("harness_host.runtime")
PROCESS_ID = uuid4().hex
HOST_TAGS = {
    "host.fallback": ("回退", "执行了备用路径"),
    "host.degraded": ("降级", "部分能力降级后继续"),
    "host.log_gap": ("日志缺口", "诊断事件或调用信息写入失败"),
}
_SECRET_FIELDS = frozenset({"authorization", "proxyauthorization", "apikey", "accesskey", "secretkey",
                            "accesstoken", "refreshtoken", "password", "cookie", "setcookie"})


@dataclass(frozen=True)
class LogTag:
    id: str
    label: str
    description: str
    owner: str


@dataclass(frozen=True)
class LogMetadata:
    emitter: str
    kind: str
    type: str
    level: str
    refs: dict = field(default_factory=dict)
    summary: dict = field(default_factory=dict)
    tags: tuple[LogTag, ...] = ()


# 旧名称仍对原消费者公开。这里列出由原生写入点使用的稳定事件身份。
NATIVE_TYPES = {
    "operation_started": ("operation.started", "INFO", ()),
    "operation_failed": ("operation.failed", "ERROR", ()),
    "operation_completed": ("operation.completed", "INFO", ("duration_ms",)),
    "operation_finished": ("operation.finished", "INFO", ("status", "duration_ms")),
    "cancel_requested": ("operation.cancel_requested", "INFO", ()),
    "turn_input_accepted": ("turn.input_accepted", "INFO", ()),
    "turn_model_bound": ("turn.model_bound", "INFO", ("role_id", "model_id")),
    "turn_tools_resolved": ("turn.tools_resolved", "INFO", ("tool_count",)),
    "tool_definition_mismatch": ("tool.definition_mismatch", "ERROR", ("tool",)),
    "tool_condition_failed": ("tool.condition_failed", "WARN", ("tool",)),
    "turn_materials_collected": ("turn.materials_collected", "INFO", ("history_count", "material_count")),
    "context_added": ("turn.context_added", "INFO", ("id", "count")),
    "turn_messages_assembled": ("turn.messages_assembled", "INFO", ("message_count",)),
    "turn_policy_selected": ("turn.policy_selected", "INFO", ("policy", "option")),
    "chat_model_selected": ("turn.chat_model_selected", "INFO", ("model_id", "effort")),
    "turn_started": ("turn.started", "INFO", ("role", "tool_count")),
    "turn_execution_finished": ("turn.execution_finished", "INFO", ("status", "reason")),
    "model_input": ("model.input", "INFO", ("step",)),
    "model_output": ("model.output", "INFO", ("step",)),
    "model_output_superseded": ("model.output_superseded", "INFO", ("reason", "input_ordinal")),
    "model_step_finished": ("model.step_finished", "INFO", ("step", "decision", "reason")),
    "model_config_saved": ("model.config_saved", "INFO", ("action", "id", "revision")),
    "model_test_started": ("model.test_started", "INFO", ("model_id", "revision", "max_output_tokens")),
    "model_catalog_requested": ("model.catalog_requested", "INFO", ("connection_id", "revision", "mode", "fake")),
    "tool_requested": ("tool.requested", "INFO", ("tool",)),
    "tool_started": ("tool.started", "INFO", ()),
    "tool_finished": ("tool.finished", "INFO", ("status", "duration_ms")),
    "tool_failed": ("tool.failed", "ERROR", ()),
    "reply_published": ("publication.reply_committed", "INFO", ()),
    "message_published": ("publication.message_committed", "INFO", ("role", "ordinal")),
    "command_published": ("publication.command_committed", "INFO", ()),
    "transcription_received": ("transport.transcription_received", "INFO", ("provider", "mime", "bytes")),
    "http_response": ("transport.http_response", "INFO", ("status",)),
    "history_rendered": ("desktop.history_rendered", "INFO", ()),
    "playback_ended": ("desktop.playback_ended", "INFO", ()),
    "playback_failed": ("desktop.playback_failed", "ERROR", ()),
    "session_removed": ("desktop.session_removed", "INFO", ()),
    "session_deleted": ("session.deleted", "INFO", ()),
    "session_renamed": ("session.renamed", "INFO", ()),
    "activation_failed": ("plugin.activation_failed", "ERROR", ()),
    "migration_failed": ("plugin.migration_failed", "ERROR", ()),
    "dispose_failed": ("plugin.dispose_failed", "ERROR", ()),
    "cleanup_failed": ("plugin.cleanup_failed", "ERROR", ()),
    "activation_rolled_back": ("plugin.activation_rolled_back", "WARN", ("version",)),
    "distribution_stage": ("plugin.distribution_stage", "INFO", ("stage", "id", "version", "revision")),
    "listener_failed": ("plugin.listener_failed", "ERROR", ()),
    "transform_failed": ("plugin.transform_failed", "ERROR", ()),
    "command_invoked": ("plugin.command_invoked", "INFO", ("command", "scope")),
}


def summarize(details, fields):
    """在记录处提取有界的标量摘要，正文由完整详情读取。"""
    values = {}
    for key in fields:
        if key not in details:
            continue
        value = details[key]
        if (value is None or type(value) in (int, bool) or (type(value) is float and isfinite(value))
                or (isinstance(value, str) and len(value) <= 160 and value.isprintable())):
            values[key] = value
    return values


def validate_plugin_details(value):
    """校验 JSON 值与常见凭据字段，正文的业务范围由事件定义负责。"""
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or sub(r"[^a-z0-9]", "", key.lower()) in _SECRET_FIELDS:
                raise ValueError("日志载荷含无效字段")
            validate_plugin_details(item)
    elif isinstance(value, list):
        for item in value:
            validate_plugin_details(item)
    elif value is not None and type(value) not in (int, bool, str) and not (type(value) is float and isfinite(value)):
        raise ValueError("日志载荷含非 JSON 值")


def native_metadata(name, owner, details, *, emitter="host", refs=None, tags=()):
    key, _, registration = name.partition(".")
    event_type, level, fields = NATIVE_TYPES[key]
    kind = event_type.partition(".")[0]
    summary = summarize(details, fields)
    references = {**(refs or {})}
    if details.get("execution_id"):
        references["execution_id"] = details["execution_id"]
    if kind in {"model", "publication"} and details.get("call_id"):
        references["model_call"] = {"owner": owner, "call_id": details["call_id"]}
    if kind == "tool" and details.get("id"):
        references["tool_call_id"] = details["id"]
    if kind == "tool" and details.get("tool_call_id"):
        references["provider_tool_call_id"] = details["tool_call_id"]
    if kind == "publication":
        references.update(summarize(details, ("user_id", "assistant_id", "message_id", "reply_operation_id",
                                            "tool_call_id", "media_id")))
    if key == "history_rendered":
        references["message_id"] = details["id"]
    if key in {"playback_ended", "playback_failed"}:
        references["media_id"] = details["id"]
    if key == "tool_finished":
        level = {"failed": "ERROR", "rejected": "WARN"}.get(details["status"], level)
        code = (details.get("error") or {}).get("code")
        if code:
            summary.update(summarize({"error_code": code}, ("error_code",)))
    if registration:
        summary.update(summarize({"registration": registration}, ("registration",)))
    causes = details.get("causes")
    if causes and causes[0].get("code"):
        code = causes[0]["code"]
        summary.update(summarize({"error_code": code}, ("error_code",)))
        if key == "operation_failed" and code == "operation_cancelled":
            event_type, level = "operation.cancelled", "INFO"
    host_tags = tuple(LogTag(tag, *HOST_TAGS[tag], "host") for tag in tags)
    return LogMetadata(emitter, kind, f"host.{event_type}" if emitter == "host" else event_type,
                       level, references, summary, host_tags)


def runtime_log(level, code, message, *, component, **fields):
    """写入宿主进程日志。调用者仅提供已经核对的诊断元数据。"""
    entry = {"at": datetime.now(UTC).isoformat(timespec="milliseconds"), "kind": "runtime", "level": level,
             "instance_id": PROCESS_ID, "component": component, "code": code, "message": message, **fields}
    PROCESS_LOG.log(logging.WARNING if level == "WARN" else getattr(logging, level),
                    "%s", json.dumps(entry, ensure_ascii=False, separators=(",", ":")))
