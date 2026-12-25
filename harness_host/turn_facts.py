"""回合事实的公开结构、冻结值和按字段读取。"""
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cached_property
import json
from typing import Annotated

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field, model_validator
from referencing import Registry

from .errors import HostError


class Slice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    start: int | None = None
    stop: int | None = None


FactId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")]


class FactRead(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: FactId
    version: int = Field(gt=0)
    field: str | list[str] | None = None
    at: int | None = None
    slice: Slice | None = None

    @model_validator(mode="after")
    def exclusive_index(self):
        if self.at is not None and self.slice is not None:
            raise ValueError("单项索引和切片只能指定一个")
        return self


class FactDependency(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: FactId
    version: Annotated[int, Field(gt=0)]
    required: bool = True
    declared_by: str | None = Field(default=None, exclude=True)


def field(title, kind):
    return {"title": title, "type": kind}


STAMP = {**field("消息时间戳", ["string", "null"]), "format": "date-time"}
MESSAGE = {"type": "object", "additionalProperties": False, "properties": {
    "id": field("消息编号", "string"), "ref": field("来源引用", "string"),
    "role": field("角色", "string"), "seq": field("发布序号", "integer"),
    "content": field("正文", "string"), "raw": field("原文", "string"), "created_at": STAMP}}
NATIVE = {
    "host.now": ("当前时间戳（本轮取时）", {**field("本轮取时", "string"), "format": "date-time"}),
    "host.trigger": ("回合起因与时间", {"type": "object", "additionalProperties": False, "properties": {
        "kind": field("起因（normal 或 event）", "string"),
        "local_now": {**field("本地时间", "string"), "format": "date-time"},
        "timezone": field("本地时区", "string"),
        "last_user_at": {**STAMP, "title": "最近用户发言时间"},
        "last_message_at": {**STAMP, "title": "最后一条公开消息时间"},
        "since_last_user_seconds": field("距最近用户发言秒数", ["integer", "null"]),
        "since_last_message_seconds": field("距最后公开消息秒数", ["integer", "null"])}}),
    "host.history": ("历史消息", {"type": "array", "items": MESSAGE}),
    "host.tools": ("本轮模型可调用的工具", {"type": "array", "items": {"type": "object",
        "additionalProperties": False, "properties": {"id": field("提供方局部标识", "string"),
        "owner": field("工具提供方", "string"), "name": field("模型函数名", "string")}}}),
    "host.current_input": ("本轮输入", {**MESSAGE, "properties": {**MESSAGE["properties"],
        "id": field("已发布的消息编号", ["string", "null"]), "seq": field("已发布的消息序号", ["integer", "null"])}}),
}


@dataclass(frozen=True)
class FactSource:
    version: int
    title: str
    validator: Draft202012Validator
    resolve: object
    selection: object


def public_schema(schema):
    """公开字段树须是可枚举的 JSON 类型。开放对象会让编辑器和实际读取范围不一致。"""
    if not isinstance(schema, dict):
        raise ValueError("事实结构须为 JSON 对象")
    Draft202012Validator.check_schema(schema)
    def visit(node):
        kind = node.get("type")
        kinds = kind if isinstance(kind, list) else [kind]
        if len(set(kinds) - {"null"}) != 1 or any(k not in {"object","array","string","integer","number","boolean","null"} for k in kinds):
            raise ValueError("事实字段须有明确类型，可附加 null")
        if any(key in node for key in ("$ref", "$dynamicRef", "allOf", "anyOf", "oneOf", "patternProperties", "prefixItems")):
            raise ValueError("事实结构须使用可展开的内联字段")
        if "object" in kinds:
            if node.get("additionalProperties") is not False:
                raise ValueError("公开对象须明确 additionalProperties=false")
            for child in node.get("properties", {}).values():
                visit(child)
        if "array" in kinds:
            visit(node["items"])
    visit(schema)
    return Draft202012Validator(deepcopy(schema), registry=Registry())


def available_sources(active, session, role, delivery, *, trigger="normal"):
    return {f"{owner}.{key}": (plugin, spec) for owner, plugin in active.items()
            for key, spec in plugin.registry.facts.items()
            if (trigger == "normal" or ("fact", key) in plugin.registry.event_extensions)
            and (spec.selection.matches(session, role, "chat") or spec.selection.matches(session, role, delivery))}


def trigger_fact(turn, last_user_at, last_message_at):
    local = datetime.fromisoformat(turn.now).astimezone()
    end = datetime.fromisoformat(turn.input_created_at or turn.now).astimezone(UTC)

    def elapsed(stamp):
        if not stamp:
            return None
        start = datetime.fromisoformat(stamp)
        if start.tzinfo is None:
            return None
        seconds = (end - start.astimezone(UTC)).total_seconds()
        return int(seconds) if seconds >= 0 else None

    return {"kind": turn.trigger, "local_now": local.isoformat(), "timezone": local.tzname(),
            "last_user_at": last_user_at, "last_message_at": last_message_at,
            "since_last_user_seconds": elapsed(last_user_at),
            "since_last_message_seconds": elapsed(last_message_at)}


def describe(sources):
    fields = [(key, 1, title, schema) for key, (title, schema) in NATIVE.items()]
    fields.extend((key, spec.version, spec.title, spec.validator.schema) for key, (_, spec) in sources.items())
    return [{"id": key, "owner": key.split(".",1)[0], "version": version, "title": title, "schema": deepcopy(schema)}
            for key, version, title, schema in fields]


def project_field(value, schema, path):
    if not path:
        return value
    if "items" in schema:
        child = schema["items"]
        project_field(None, child, path)
        return [project_field(item, child, path) for item in value] if value is not None else None
    name, *rest = path
    child = schema.get("properties", {}).get(name)
    if child is None:
        raise HostError("fact_field_invalid", "事实未登记所选字段", 422)
    return project_field(value.get(name) if value is not None else None, child, rest)


class FactSnapshot:
    def __init__(self, turn, history, sources, provider_context, dependencies, trigger, input_message=None):
        self.sources = sources
        self.dependencies = {dep.id: dep for dep in dependencies}
        self.descriptors = {d["id"]: d for d in describe(sources)}
        self.provider_context = provider_context
        self.history = history
        self.native = {"host.now": turn.now, "host.trigger": trigger}
        if turn.trigger == "normal":
            self.native["host.current_input"] = {
                "id": input_message["id"] if input_message else None, "ref": "input", "role": "user",
                "seq": input_message["ordinal"] if input_message else None,
                "content": turn.input, "raw": turn.input, "created_at": turn.input_created_at}
        self.native["host.tools"] = [{"id": t["tool_id"].split("__")[-1], "owner": t["owner"],
                                      "name": t["tool_id"]} for t in turn.tools]
        self.results = {}
        self.failures = {}

    @cached_property
    def messages(self):
        return [{"id": row["id"], "ref": "history:" + row["id"], "role": row["role"], "seq": row["ordinal"],
                 "created_at": row["created_at"], "content": "\n".join(part["content"] for part in row["parts"]),
                 "raw": row["original"]} for row in self.history]

    def read(self, query, *, sample_limits=None):
        key = query.id
        desc = self.descriptors.get(key)
        if key not in NATIVE and key not in self.dependencies and not sample_limits:
            raise HostError("fact_undeclared", "编排未声明事实 " + key, 422)
        declared = self.dependencies.get(key)
        if not desc or query.version != desc["version"] or (declared and not sample_limits and query.version != declared.version):
            return {"status": "unavailable", "reason": "version" if desc else "source"}
        path = [query.field] if isinstance(query.field, str) else query.field or []
        if key == "host.history":
            # 单读原始字段时先切片，避免为历史正文做拼接和复制。
            direct = {"id":"id", "role":"role", "created_at":"created_at", "seq":"ordinal", "raw":"original"}
            raw_column = direct.get(path[0]) if len(path) == 1 else None
            value = self.history if raw_column else self.messages
        elif key in NATIVE:
            if key not in self.native:
                return {"status": "unavailable", "reason": "source"}
            value = self.native[key]
        else:
            if key not in self.results:
                plugin, spec = self.sources[key]
                try:
                    value = spec.resolve(self.provider_context(plugin))
                    spec.validator.validate(value)
                    self.results[key] = {"status": "ready", "value": json.loads(json.dumps(value, allow_nan=False))}
                except Exception as error:
                    self.failures[key] = error
                    self.results[key] = {"status": "failed", "code": "fact_provider_failed"}
            result = self.results[key]
            if result["status"] != "ready":
                return dict(result)
            value = result["value"]
        schema = desc["schema"]
        meta = {}
        if query.at is not None or query.slice is not None:
            if "items" not in schema:
                raise HostError("fact_field_invalid", "仅数组可按位置读取", 422)
            if sample_limits and isinstance(value, list):
                meta["count"] = len(value)
            if query.at is not None:
                index = query.at
                value = value[index] if value is not None and -len(value) <= index < len(value) else None
                schema = schema["items"]
            elif value is not None:
                value = value[query.slice.start:query.slice.stop]
        if key == "host.history" and raw_column:
            if isinstance(value, list):
                value = [row[raw_column] for row in value]
            elif value is not None:
                value = value[raw_column]
        else:
            value = project_field(value, schema, path)
        if sample_limits:
            if isinstance(value, list):
                meta.setdefault("count", len(value))
            value, truncated = bounded_sample(value, *sample_limits)
            meta["truncated"] = truncated
        return {"status": "ready", "value": deepcopy(value), **meta}


def bounded_sample(value, items, chars):
    """限制嵌套数组与整个样本的字符总量。"""
    truncated = False
    def take(v):
        nonlocal chars, truncated
        if isinstance(v, str):
            text = v[:chars]
            truncated |= len(text) < len(v)
            chars -= len(text)
            return text
        if isinstance(v, (list, dict)):
            result = [] if isinstance(v, list) else {}
            for i, (k, child) in enumerate(enumerate(v) if isinstance(v, list) else v.items()):
                if i >= items or chars <= 0:
                    truncated = True
                    break
                chars -= 1
                if isinstance(result, list):
                    result.append(take(child))
                else:
                    result[k] = take(child)
            return result
        return v
    return take(value), truncated
