"""原生工具配置的读取、草稿试算与带修订的原子提交。"""

from copy import deepcopy
import json
from threading import RLock
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator

from .context_window import MESSAGE_OVERHEAD, estimate
from .errors import HostError
from .store import encode
from .tool_catalog import ToolDirectory, fingerprint, shape


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class BaseRevision(Input):
    global_revision: Annotated[int, Field(alias="global", strict=True, ge=0)]
    session: Annotated[int, Field(strict=True, ge=0)]
    catalog: Annotated[str, Field(max_length=128)]


FieldName = Annotated[str, StringConstraints(min_length=1, max_length=256)]
Description = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=8000)]


class Change(Input):
    tool: Annotated[str, Field(min_length=1, max_length=64)]
    set: dict[FieldName, StrictBool | Description] = Field(default_factory=dict, max_length=128)
    clear: list[FieldName] = Field(default_factory=list, max_length=128)

    @model_validator(mode="after")
    def distinct(self):
        if self.set.keys() & set(self.clear) or len(self.clear) != len(set(self.clear)):
            raise ValueError("同一字段只能修改一次")
        return self


class ToolConfigChange(Input):
    scope: Literal["global", "session"]
    session_id: UUID | None = None
    role: str = "native"
    delivery: Literal["interactive", "synchronous"] = "interactive"
    base: BaseRevision
    changes: list[Change] = Field(max_length=128)

    @model_validator(mode="after")
    def target(self):
        if self.scope == "session" and self.session_id is None:
            raise ValueError("伴侣范围需要会话编号")
        if len({c.tool for c in self.changes}) != len(self.changes):
            raise ValueError("同一工具的修改须放在一项中")
        return self


class ToolConfiguration:
    def __init__(self, host, native_send_tools):
        self.host = host
        self.basic = ToolDirectory(native_send_tools(False), host.plugins.active)
        self.quoted = ToolDirectory(native_send_tools(True), host.plugins.active)
        self.save_lock = RLock()

    def directory_for(self, revision):
        return self.quoted if revision["catalog"] == self.quoted.revision else self.basic

    def read(self, session, db=None):
        if db is None:
            with self.host.store.transaction(snapshot=True) as connection:
                return self.read(session, connection)
        if session and not db.execute("SELECT 1 FROM companions WHERE id=?", (session,)).fetchone():
            raise HostError("session_missing", "伴侣不存在", 404)
        directory = self.quoted if self.host.plugins.quote_action() else self.basic
        revision = {"global": 0, "session": 0, "catalog": directory.revision}
        layers = {"global": {}, "session": {}}
        for row in db.execute("SELECT * FROM tool_settings WHERE scope IN ('',?)", (session,)):
            layer = "session" if row["scope"] else "global"
            revision[layer], layers[layer] = row["revision"], json.loads(row["settings"])
        return revision, layers

    def resolve(self, revision, layers, session, role, delivery, model, **context):
        return self.directory_for(revision).resolve(self.host, layers, session, role, delivery, model, **context)

    def view(self, session, role, delivery, revision, layers):
        model, model_id = None, None
        if session:
            with self.host.chat_model_lock:
                snapshot = self.host.models.snapshot()
                preference = self.host.store.chat_model_preference(session)
                _, model_id, model, _, _ = self.host.chat_model_for(role, snapshot, preference, preview=True)
        rows = list(self.resolve(revision, layers, session, role, delivery, model).values())
        offered = [row for row in rows if row["available"]]
        tool_tokens = estimate(encode([r["wire"] for r in offered])) if offered else 0
        prompt = ""
        if session and delivery == "interactive" and model.available and "tools" in model.capabilities:
            prompt = self.host.chat_prompt.for_tools({r["name"] for r in offered})
        return {
            "base": revision,
            "session_id": session,
            "role": role,
            "delivery": delivery,
            "model": model_id,
            "tools": rows,
            "providers": self.host.plugins.status(),
            "offered": [r["name"] for r in offered],
            "estimated_tool_tokens": tool_tokens,
            "estimated_tool_and_instruction_tokens": tool_tokens + (estimate(prompt) + MESSAGE_OVERHEAD if prompt else 0),
            "unconfirmed": [r["name"] for r in offered if r["definition_mode"] == "factory"],
        }

    def catalog(self, session, role, delivery):
        return self.view(session, role, delivery, *self.read(session))

    def edit(self, body, revision, layers):
        expected = body.base.model_dump(by_alias=True)
        compare = ("global", "catalog", "session") if body.scope == "session" else ("global", "catalog")
        if any(expected[k] != revision[k] for k in compare):
            raise HostError("tool_config_conflict", "工具或继承设置已更新，请重新比对草稿", 409)
        target = layers[body.scope]
        changed = []
        for change in body.changes:
            definition = self.directory_for(revision).definitions.get(change.tool)
            previous = target.get(change.tool)
            if not definition and (not previous or change.set):
                raise HostError("tool_unavailable", "工具未登记：" + change.tool, 422)
            entry = deepcopy(previous) if previous else {"fields": {}, "shapes": {}}
            for key in change.clear:
                if key not in entry["fields"]:
                    raise HostError("tool_field_missing", f"{change.tool} 没有字段覆盖 {key}", 422)
                del entry["fields"][key]
                entry["shapes"].pop(key, None)
            for key, value in change.set.items():
                params = definition.wire["function"].get("parameters", {}).get("properties", {})
                is_param = (
                    key.startswith("param.") and key[6:] in params and definition.spec.definition_mode == "declared"
                )
                if (
                    key == "enabled"
                    and type(value) is bool
                    or (key == "description" or is_param)
                    and isinstance(value, str)
                ):
                    entry["fields"][key] = value
                    if is_param:
                        entry["shapes"][key] = shape(params[key[6:]])
                else:
                    raise HostError("tool_field_invalid", f"{change.tool} 的 {key} 不可写或值无效", 422)
            if definition:
                entry.update(
                    owner=definition.owner,
                    id=definition.local_id,
                    title=definition.title,
                    baseline=definition.baseline,
                )
            if entry["fields"]:
                target[change.tool] = entry
            else:
                target.pop(change.tool, None)
            if previous != target.get(change.tool):
                changed.append(change.tool)
        return changed

    def preview(self, body):
        session = body.session_id.hex if body.session_id else None
        revision, layers = self.read(session)
        before = self.view(session, body.role, body.delivery, revision, layers)
        changed = self.edit(body, revision, layers)
        after = self.view(session, body.role, body.delivery, revision, layers)
        return {"before": before, "after": after, "changed": changed}

    def save(self, op, body):
        session = body.session_id.hex if body.session_id else None
        digest = fingerprint(body.model_dump(mode="json", by_alias=True))
        with self.save_lock:
            with self.host.store.transaction() as db:
                prior = db.execute(
                    "SELECT digest,result FROM tool_config_receipts WHERE operation=?", (op.id,)
                ).fetchone()
            if prior:
                if prior["digest"] != digest:
                    raise HostError("operation_conflict", "操作编号已用于不同的工具配置", 409)
                return json.loads(prior["result"])

            def commit():
                started = monotonic()
                with self.host.chat_model_lock, self.host.store.transaction(write=True) as db:
                    revision, layers = self.read(session, db)
                    changed = self.edit(body, revision, layers)
                    if changed:
                        revision[body.scope] += 1
                        db.execute(
                            "INSERT INTO tool_settings VALUES(?,?,?) ON CONFLICT(scope) DO UPDATE SET "
                            "revision=excluded.revision,settings=excluded.settings",
                            (
                                session if body.scope == "session" else "",
                                revision[body.scope],
                                encode(layers[body.scope]),
                            ),
                        )
                    result = {"operation_id": op.id, "base": revision, "changed": changed, "model_calls": 0}
                    receipt = encode(result)
                    db.execute("INSERT INTO tool_config_receipts VALUES(?,?,?)", (op.id, digest, receipt))
                    db.execute(
                        "UPDATE operations SET status='completed',duration_ms=?,result=? WHERE id=?",
                        (round((monotonic() - started) * 1000), receipt, op.id),
                    )
                    return result

            return self.host.operate(op, commit, serial=False)
