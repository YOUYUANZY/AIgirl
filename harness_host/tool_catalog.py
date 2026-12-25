"""工具提供方声明、上下文可用性和模型收到的工具副本。"""

from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import json

from langchain_core.tools import BaseTool, StructuredTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel, create_model

from .errors import HostError
from .sdk import Context, Provider, Selection


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def shape(schema):
    """字段的约束指纹忽略顶层说明，保留同名子属性与结构。"""
    return fingerprint({k: v for k, v in schema.items() if k not in {"description", "title"}})


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    owner: str
    local_id: str
    title: str
    version: str
    spec: Provider
    wire: dict
    baseline: str
    invalid: bool = False


class ToolDirectory:
    def __init__(self, native, active):
        self.definitions = {}
        for name, tool in native.items():
            spec = Provider(
                lambda _, tool=tool: tool,
                Selection(),
                description=tool.description,
                args_schema=tool.args_schema,
                interactive=True,
                definition_mode="declared",
            )
            self.register(name, "host", name, (tool.metadata or {}).get("title") or name, "1", spec)
        for owner, plugin in active.items():
            for key, spec in plugin.registry.tools.items():
                self.register(f"{owner}__{key}", owner, key, spec.title or key, plugin.manifest.version, spec)
        self.revision = fingerprint({n: d.baseline for n, d in self.definitions.items()})

    def register(self, name, owner, key, title, version, spec):
        if name in self.definitions:
            raise ValueError("模型工具名称重复：" + name)
        fn = {"name": name, "description": spec.description or ""}
        invalid = False
        if spec.args_schema is not None:
            try:
                declaration = StructuredTool(name=name, description=fn["description"], args_schema=spec.args_schema)
                fn = convert_to_openai_tool(declaration)["function"]
            except Exception:
                # 旧式工厂仍能交付正式定义。声明式工具需要可投影的静态参数。
                invalid = spec.definition_mode == "declared"
        wire = {"type": "function", "function": fn}
        when = {key: sorted(values) for key, values in vars(spec.selection).items() if values is not None}
        baseline = fingerprint(
            [version, wire, title, spec.definition_mode, spec.requires_tools, when, spec.interactive]
            + ([] if spec.produces_media is None else [spec.produces_media])
        )
        self.definitions[name] = ToolDefinition(name, owner, key, title, version, spec, wire, baseline, invalid)

    def resolve(self, host, layers, session, role, delivery, model, *, operation=None, history_upper=None,
                trigger="normal", allowed_tools=None, allowed_external=None):
        rows = {}
        for name, definition in self.definitions.items():
            rows[name] = configured_row(definition, layers)
        if trigger == "event" and "send_text" in rows:
            reply = rows["send_text"]["wire"]["function"]["parameters"]["properties"].get("reply_to")
            if reply is not None:
                reply["description"] = "可省略。用 text:原文片段 引用可见历史，歧义时选 pick:组:序号。id:标识 用于本轮发送回执。"
        for layer, entries in layers.items():
            for name, saved in entries.items():
                if name not in self.definitions:
                    row = rows.setdefault(
                        name,
                        {
                            "name": name,
                            "owner": saved["owner"],
                            "id": saved["id"],
                            "title": saved["title"],
                            "reason": "提供方当前未登记",
                            "code": "provider_unavailable",
                            "available": False,
                            "overrides": {},
                            "requires": [],
                            "editable": [],
                            "stale": {},
                        },
                    )
                    row["overrides"][layer] = saved["fields"]

        done = set()

        def resolve_one(name, visiting):
            row = rows[name]
            if name in done or name not in self.definitions:
                return row["available"]
            if name in visiting:
                row.update(available=False, code="dependency_cycle", reason="工具依赖存在循环")
                return False
            definition = self.definitions[name]
            spec = definition.spec
            deps = spec.requires_tools.get(delivery, ())
            row["requires"] = list(deps)
            code, reason = "", ""
            if not row["enabled"]:
                code, reason = (
                    "disabled",
                    "已在" + {"global": "全局默认", "session": "当前伴侣"}[row["sources"]["enabled"]] + "关闭",
                )
            elif definition.invalid:
                code, reason = "tool_definition_invalid", "提供方声明的工具参数无效"
            elif (trigger == "event" and definition.owner != "host"
                  and ("tool", definition.local_id) not in host.plugins.active[definition.owner].registry.event_extensions):
                code, reason = "event_tool_unsupported", "工具未声明支持事件回合"
            elif allowed_tools is not None and name not in allowed_tools:
                code, reason = "tool_not_granted", "当前任务未获准使用此工具"
            elif (
                definition.name == definition.local_id
                and definition.name != "read_chat_image"
                and delivery != "interactive"
                or delivery == "interactive"
                and not spec.interactive
            ):
                code, reason = "delivery_mismatch", "不适用于当前聊天模式"
            elif session is None:
                code, reason = "session_required", "选择伴侣后可判断"
            elif not model.available or (
                "tools" not in model.capabilities and (delivery == "interactive" or model.capabilities_declared)
            ):
                code, reason = "model_unavailable", "所选模型不可用或未声明工具能力"
            elif name == "read_chat_image" and ("tools" not in model.capabilities or not model.vision or model.vision.mode == "text"):
                code, reason = "vision_unavailable", "所选模型需同时支持工具和图片输入"
            elif not spec.selection.matches(session, role, "chat"):
                code, reason = "selection_mismatch", "不符合提供方的伴侣或角色条件"
            else:
                for dep in deps:
                    if dep not in rows or not resolve_one(dep, visiting | {name}):
                        code = (
                            "dependency_cycle"
                            if rows.get(dep, {}).get("code") == "dependency_cycle"
                            else "dependency_unavailable"
                        )
                        reason = "需要" + rows.get(dep, {}).get("title", dep)
                        break
                if not code and spec.available:
                    context = Context(
                        host,
                        host.plugins.active[definition.owner],
                        operation,
                        session,
                        None,
                        "interactive_tool_selection" if delivery == "interactive" else "tool_selection",
                        readonly=True,
                        history_upper=history_upper,
                        trigger=trigger,
                    )
                    try:
                        result = spec.available(context)
                        if trigger == "event" and context._external_targets:
                            row["external_targets"] = sorted(context._external_targets)
                            targets = allowed_external.get(name, ()) if isinstance(allowed_external, dict) else allowed_external
                            if targets is not None and not context._external_targets.issubset(targets):
                                result = {"code": "external_not_granted", "reason": "当前任务未获准向该目标发送数据"}
                        if result is False:
                            code, reason = "condition_unmet", "提供方条件未满足"
                        elif result is not True:
                            code, reason = result["code"], result["reason"]
                            if not all(isinstance(v, str) and v.strip() for v in (code, reason)):
                                raise ValueError("缺少条件说明")
                    except Exception as error:
                        code, reason = "condition_failed", "提供方条件检查失败"
                        if operation:
                            host.failure(
                                operation, definition.owner, "tool_condition_failed", error, fields={"tool": name}
                            )
            row.update(available=not code, code=code, reason=reason)
            done.add(name)
            return row["available"]

        for name in self.definitions:
            resolve_one(name, set())
        media = rows.get("send_media")
        if media and media["available"] and media["sources"]["enabled"] == "provider":
            if not self.has_media_source(name for name in self.definitions if rows[name]["available"]):
                media.update(available=False, code="media_source_missing", reason="本轮没有可提供媒体的工具")
        return rows

    def has_media_source(self, names):
        return any(self.definitions[name].owner != "host" and
                   (self.definitions[name].spec.produces_media is not False or
                    "send_media" in self.definitions[name].spec.requires_tools.get("interactive", ())) for name in names)


def configured_row(definition, layers):
    spec = definition.spec
    wire = deepcopy(definition.wire)
    fn = wire["function"]
    params = fn.get("parameters", {}).get("properties", {})
    editable = ["enabled", "description"]
    if spec.definition_mode == "declared":
        editable.extend("param." + key for key in params)
    values = {"enabled": True, "description": spec.description}
    values.update({"param." + k: v.get("description") for k, v in params.items()})
    sources = dict.fromkeys(values, "provider")
    overrides, stale, updated = {}, {}, []
    for layer, entries in layers.items():
        saved = entries.get(definition.name)
        if not saved:
            continue
        overrides[layer] = saved["fields"]
        if saved["baseline"] != definition.baseline:
            updated.append(layer)
        for key, value in saved["fields"].items():
            if (
                key not in editable
                or key.startswith("param.")
                and saved["shapes"].get(key) != shape(params[key[6:]])
            ):
                stale.setdefault(layer, []).append(key)
                continue
            values[key], sources[key] = value, layer
            if key.startswith("param."):
                params[key[6:]]["description"] = value
    fn["description"] = values["description"] or ""
    return {
        "name": definition.name,
        "owner": definition.owner,
        "id": definition.local_id,
        "title": definition.title,
        "version": definition.version,
        "enabled": values["enabled"],
        "description": values["description"],
        "definition_mode": spec.definition_mode,
        "editable": editable,
        "sources": sources,
        "overrides": overrides,
        "stale": stale,
        "upstream_changed": updated,
        "default": definition.wire,
        "wire": wire,
    }


def bind_selected(directory, selected, contexts, on_error):
    """按依赖顺序构造工具，向模型保留目录原有的次序。"""
    rows = {row["name"]: row for row in selected}
    bound = {}

    def bind(name):
        if name not in bound:
            row = rows[name]
            definition = directory.definitions[name]
            bound[name] = None
            if all(bind(dep) is not None for dep in row["requires"]):
                try:
                    bound[name] = bind_tool(definition, row, contexts.get(definition.owner))
                except HostError as error:
                    if error.code != "tool_definition_mismatch":
                        raise
                    on_error(definition, error)
        return bound[name]

    return [tool for name in rows if (tool := bind(name)) is not None]


def bind_tool(definition, row, context):
    supplied = definition.spec.callback(context)
    if definition.spec.definition_mode == "declared" and (
        not isinstance(supplied, BaseTool)
        or not isinstance(supplied.args_schema, type)
        or not issubclass(supplied.args_schema, BaseModel)
    ):
        raise HostError("tool_definition_mismatch", "工厂缺少已登记的参数模型：" + definition.name, 422)
    tool = supplied.model_copy()
    tool.name = definition.name
    if definition.spec.definition_mode == "declared":
        expected = definition.wire["function"]["parameters"]
        try:
            actual = convert_to_openai_tool(tool)["function"].get("parameters")
        except (ValueError, TypeError, KeyError) as error:
            raise HostError("tool_definition_mismatch", "工厂参数无法投影：" + definition.name, 422) from error

        def constraints(parameters):
            if not isinstance(parameters, dict):
                return parameters
            return {
                **parameters,
                "properties": {name: shape(field) for name, field in parameters.get("properties", {}).items()},
            }

        if constraints(actual) != constraints(expected):
            raise HostError("tool_definition_mismatch", "工厂参数与登记不一致：" + definition.name, 422)
        edits = {}
        for name, info in tool.args_schema.model_fields.items():
            key = info.alias or name
            declared = row["wire"]["function"]["parameters"]["properties"].get(key, {})
            if info.description != declared.get("description"):
                field = deepcopy(info)
                field.description = declared.get("description")
                edits[name] = (field.annotation, field)
        if edits:
            tool.args_schema = create_model(tool.args_schema.__name__, __base__=tool.args_schema, **edits)
    if definition.spec.definition_mode == "declared" or row["sources"]["description"] != "provider":
        tool.description = row["description"]
    return tool
