"""一次性事件回合。计划归插件，授权、受理和派发资格归宿主。"""

from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from hashlib import sha256
import json
from uuid import UUID, uuid4

from harness import Metering
from .errors import HostError
from .store import encode, now
from .logs import runtime_log
from .sdk import _proposal


@contextmanager
def proposing(owner, jobs):
    token = _proposal.set((owner, tuple(jobs)))
    try:
        yield
    finally:
        _proposal.reset(token)


def read(db, kind, session=None, owner=None, *parts):
    key = encode([kind, session, owner, *parts])
    row = db.execute("SELECT value FROM event_controls WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def put(db, value, kind, session=None, owner=None, *parts):
    key = encode([kind, session, owner, *parts])
    db.execute("INSERT OR REPLACE INTO event_controls VALUES(?,?,?,?,?)",
               (key, session, owner, kind, encode(value)))


def settings(db):
    return read(db, "settings") or {"paused": False, "resident": False}


def last(db, session):
    row = db.execute("SELECT id,ordinal FROM messages WHERE session=? ORDER BY ordinal DESC LIMIT 1",
                     (session,)).fetchone()
    return (row["id"], row["ordinal"] + 1) if row else (None, 1)


def checked_id(value):
    if not isinstance(value, str) or len(value) != 32 or UUID(hex=value).hex != value:
        raise ValueError("编号应为 UUID.hex")
    return value


def instant(value):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("提议时间需要时区")
    return value.astimezone(UTC).isoformat()


def live(db, owner, slot):
    row = db.execute("SELECT * FROM plugins WHERE id=?", (owner,)).fetchone()
    return bool(row and row["enabled"] and row["desired"] == slot)


def package_source(plugin, sources):
    # 官方目录确认发布方。手工安装的包只有内容一致时才可沿用上次许可。
    if plugin.slot == "project":
        return "project"
    source = sources.get(plugin.slot)
    if not source:
        return None
    return "official" if source["origin"] == "official" else "local:" + source["tree_digest"]


def valid_grant(db, session, plugin, job):
    offer = plugin.registry.turn_offers.get(job)
    grant = read(db, "grant", session, plugin.id, job)
    if (grant and grant["enabled"] and offer and grant["jobs"].get(job) == asdict(offer)
            and grant["slot"] == plugin.slot and live(db, plugin.id, plugin.slot)):
        return grant
    return None


def allowance(db, run, *, charge=None):
    """按本机日历日、伴侣及任务计数。首个派发、首条发布分别只计一次。"""
    scope = ("usage", run["session"], run["owner"], run["job"], datetime.now().date().isoformat())
    usage = read(db, *scope) or {}
    for field, cap in run["limits"].items():
        if cap is None or (charge and charge != field) or (not charge and field == "media"):
            continue
        if usage.get(field, 0) >= cap:
            raise HostError("event_limit", "已达到本日授权上限", 409)
    if charge:
        usage[charge] = usage.get(charge, 0) + 1
        put(db, usage, *scope)


def check_run(db, run):
    grant = read(db, "grant", run["session"], run["owner"], run["job"])
    current = datetime.now(UTC)
    if (not grant or not grant["enabled"] or grant["revision"] != run["revision"]
            or settings(db)["paused"]
            or any(not live(db, key, slot) for key, slot in run["providers"].items())
            or not datetime.fromisoformat(run["valid_from"]) <= current < datetime.fromisoformat(run["valid_until"])
            or last(db, run["session"])[0] != run["expected"]):
        raise HostError("operation_cancelled", "事件已撤销、过期或时间线已变化", 409)


def event_result(db, identifier):
    op = db.execute("SELECT result FROM operations WHERE id=? AND path='event_reply'", (identifier,)).fetchone()
    return json.loads(op[0]) if op else None


def run_for(db, identifier):
    return read(db, "run", None, None, identifier)


def save_run(db, identifier, run):
    # 按 T 直接定位，session 外键用于删除伴侣时级联清理。
    db.execute("INSERT OR REPLACE INTO event_controls VALUES(?,?,?,'run',?)",
               (encode(["run", None, None, identifier]), run["session"], run["owner"], encode(run)))


def advance(db, run, identifier, message, ordinal, media):
    if not run.get("first_message_id"):
        allowance(db, run, charge="contacts")
        run.update(first_message_id=message, first_ordinal=ordinal)
    if media:
        allowance(db, run, charge="media")
    run["expected"] = message
    save_run(db, identifier, run)


def interrupt(db, *, session=None, owner=None, job=None, request=None, basis=None, provider=None):
    cancelled = []
    for row in db.execute("""SELECT r.id FROM interactive_replies r JOIN operations o ON o.id=r.id
                      WHERE r.phase IN ('queued','running') AND o.path='event_reply'
                      AND r.cancel_requested=0 AND (? IS NULL OR r.session=?)""", (session, session)).fetchall():
        run = run_for(db, row["id"])
        if provider and provider not in run["providers"]:
            continue
        if all(value is None or run.get(key) == value for key, value in
               (("owner", owner), ("job", job), ("request_id", request), ("basis_id", basis))):
            db.execute("UPDATE interactive_replies SET cancel_requested=1 WHERE id=?", (row["id"],))
            cancelled.append(row["id"])
    return cancelled


class EventTurns:
    def __init__(self, host):
        self.host = host
        self.store = host.store

    def reconcile_packages(self):
        """试运行通过后核对实际激活来源。替换或卸载后不能借旧槽位恢复权限。"""
        sources = self.store.plugin_sources()
        active = self.host.plugins.active
        with self.store.transaction(write=True) as db:
            for row in db.execute("SELECT key,owner,value FROM event_controls WHERE kind='grant'").fetchall():
                grant = json.loads(row["value"])
                if not grant["enabled"]:
                    continue
                owner = row["owner"]
                plugin = active.get(owner)
                job = json.loads(row["key"])[-1]
                offer = plugin and plugin.registry.turn_offers.get(job)
                if (not offer or grant["jobs"].get(job) != asdict(offer) or
                        grant["sources"].get(owner) != package_source(plugin, sources)):
                    db.execute("DELETE FROM event_controls WHERE key=?", (row["key"],))
                    continue
                providers = {name: item.slot for name, item in active.items()
                             if name in grant["providers"] and package_source(item, sources) == grant["sources"].get(name)}
                if providers != grant["providers"]:
                    grant.update(slot=plugin.slot, revision=uuid4().hex, providers=providers)
                    db.execute("UPDATE event_controls SET value=? WHERE key=?", (encode(grant), row["key"]))

    def _notify(self, cancelled=()):
        with self.host.interactive._lock:
            for identifier in cancelled:
                self.host.interactive.wake_cancelled(identifier)
        self.host.jobs.changed.set()
        self._desktop("desktop_settings")

    def _desktop(self, name, *args):
        callback = getattr(self.host, name, None)
        if callback:
            try:
                callback(*args)
            except Exception as exc:
                runtime_log("ERROR", "DESKTOP_NOTIFY_FAILED", "桌面通知失败", component="host.events",
                            reason=type(exc).__name__)

    def published(self, session, message, first):
        self._desktop("desktop_event", session, message, first)

    def paused(self):
        with self.store.transaction() as db:
            return settings(db)["paused"]

    def resident(self):
        with self.store.transaction() as db:
            return settings(db)["resident"]

    def set_resident(self, flag):
        with self.store.transaction(write=True) as db:
            put(db, {**settings(db), "resident": flag}, "settings")
        self._notify()

    def pause(self, flag):
        with self.store.transaction(write=True) as db:
            state = settings(db)
            if state["paused"] == flag:
                return
            put(db, {**state, "paused": flag}, "settings")
            db.execute("""UPDATE event_controls SET value=json_set(value,'$.revision',lower(hex(randomblob(16))))
                          WHERE kind='grant'""")
            cancelled = interrupt(db) if flag else ()
        self._notify(cancelled)

    def state(self):
        with self.store.transaction(snapshot=True) as db:
            unread = db.execute("""SELECT session AS session_id, id AS message_id FROM messages WHERE ordinal IN (
                SELECT max(m.ordinal) FROM messages m JOIN operations o ON m.operation=o.id AND o.path='event_reply'
                LEFT JOIN event_controls c ON c.kind='read' AND c.session=m.session
                WHERE m.ordinal>coalesce(CAST(c.value AS INTEGER),0) GROUP BY m.session)
                ORDER BY ordinal""")
            return {**settings(db), "unread": [dict(item) for item in unread]}

    def mark_read(self, session, message):
        with self.store.transaction(write=True) as db:
            row = db.execute("SELECT ordinal FROM messages WHERE session=? AND id=?", (session, message)).fetchone()
            if not row:
                raise HostError("message_missing", "消息不属于当前伴侣", 404)
            put(db, max(row[0], read(db, "read", session) or 0), "read", session)
        self._desktop("desktop_settings")

    def grants(self, plugin, session):
        result = {}
        with self.store.transaction(snapshot=True) as db:
            paused = settings(db)["paused"]
            for job in plugin.registry.turn_offers:
                grant = valid_grant(db, session, plugin, job)
                if grant:
                    result[job] = {k: grant[k] for k in ("enabled", "grant_id", "revision", "role", "limits", "tools")}
                    result[job].update(paused=paused or bool(grant.get("reason")), reason=grant.get("reason"))
        return result

    def request_for(self, owner, operation):
        if operation:
            with self.store.transaction() as db:
                run = run_for(db, operation)
                if run and run["owner"] == owner:
                    return {"job": run["job"], "request_id": run["request_id"]}
        return None

    def issue(self, ctx, job, intent_id, until, source):
        session, plugin = ctx.session_id, ctx._plugin
        deadline = instant(until)
        with self.store.transaction(write=True) as db:
            grant = valid_grant(db, session, plugin, job)
            if not grant or grant["basis"] != "user_action" or until <= datetime.now(UTC):
                raise HostError("basis_unavailable", "请先授权此任务并选择未来时间", 409)
            origin = source["message_id"] if source else ctx.operation_id
            if source and not db.execute("SELECT 1 FROM messages WHERE session=? AND id=? AND role='user'",
                                         (session, origin)).fetchone():
                raise HostError("basis_required", "没有当前用户消息", 403)
            scope = ("intent", session, plugin.id, job, grant["grant_id"], checked_id(intent_id))
            existing = read(db, *scope)
            if existing:
                if existing["until"] != deadline or existing["origin"] != origin:
                    raise HostError("basis_conflict", "本次意图已绑定其他操作或时限", 409)
                return existing["id"]
            item = {"id": uuid4().hex, "grant": grant["grant_id"], "origin": origin,
                    "operation": ctx.operation_id, "until": deadline}
            put(db, item, *scope)
            put(db, item, "basis", session, plugin.id, job, item["id"])
            return item["id"]

    def revoke(self, ctx, job, request_id, basis_id):
        session, plugin = ctx.session_id, ctx._plugin
        if job not in plugin.registry.turn_offers or not (request_id or basis_id):
            raise HostError("invalid_revocation", "须指定本插件任务及请求或依据", 422)
        with self.store.transaction(write=True) as db:
            if request_id:
                put(db, True, "revoked", session, plugin.id, job, checked_id(request_id))
            if basis_id:
                put(db, {"revoked": True}, "basis", session, plugin.id, job, checked_id(basis_id))
            cancelled = interrupt(db, session=session, owner=plugin.id, job=job, request=request_id, basis=basis_id)
        self._notify(cancelled)

    def disabled(self, owner):
        with self.store.transaction(write=True) as db:
            cancelled = interrupt(db, provider=owner)
        self._notify(cancelled)

    @staticmethod
    def model_scope(config):
        from .models import CompatibleChatFactory
        factory = config.model.factory
        connection = factory.settings if isinstance(factory, CompatibleChatFactory) else {}
        return {"id": config.model_id, "name": connection.get("name") or config.snapshot.chat_option(config.model_id)["name"],
                "base_url": connection.get("base_url"), "role": config.role_id}

    def control(self, session, owner, body):
        self.host._session(session)
        plugin = self.host.plugins.active.get(owner)
        if not plugin or not plugin.registry.turn_offers:
            raise HostError("offer_missing", "未找到可用的提议任务", 404)
        jobs, action = body.jobs, body.action
        offers = plugin.registry.turn_offers
        if len(jobs) != len(set(jobs)) or any(job not in offers for job in jobs) or (action in ("enable", "disable") and not jobs):
            raise HostError("offer_missing", "请选择已登记的任务", 422)
        preview = revision = scope = None
        if action in ("preview", "enable"):
            with proposing(owner, jobs):
                config = self.host.interactive.configuration(session, body.role, preview=True, trigger="event",
                                                             allowed_tools=set(body.tools) if body.tools is not None else None)
                preview = self.host.interactive.prepare(session, None, None, config, Metering(self.host.max_steps),
                                                        None, preview=True).plan
            available = {key: row for key, row in config.tool_snapshot[1].items() if row["available"]}
            scope = {"slot": plugin.slot, "role": body.role, "model": self.model_scope(config),
                     "policy": self.store.turn_policy(session), "tools": sorted(available),
                     "providers": {name: item.slot for name, item in config.active.items()
                                   if name == owner or item.registry.event_extensions or item.registry.roles or item.registry.models},
                     "external": {key: row["external_targets"] for key, row in available.items() if row.get("external_targets")},
                     "limits": body.limits.model_dump(), "generation": config.generation, "resident": body.resident,
                     "jobs": {job: asdict(offers[job]) for job in jobs}}
            sources = self.store.plugin_sources()
            scope["sources"] = {name: package_source(config.active[name], sources) for name in scope["providers"]}
            revision = sha256(encode([session, owner, scope, config.snapshot.saved.revision,
                                      config.preference_revision, config.tool_snapshot[0]]).encode()).hexdigest()
            if action == "enable" and (not body.confirmed or body.revision != revision):
                raise HostError("grant_conflict", "请按当前角色和配置重新预览并确认", 409)
        if action in ("enable", "disable"):
            cancelled = []
            with self.host.chat_model_lock, self.store.transaction(write=True) as db:
                if action == "enable" and (config.snapshot.saved.revision != self.host.models.snapshot().saved.revision
                        or config.preference_revision != self.store.chat_model_preference(session)["revision"]
                        or config.tool_snapshot[0] != self.host.tool_config.read(session, db)[0]
                        or scope["policy"] != self.store.turn_policy(session)):
                    raise HostError("grant_conflict", "配置已变化，请重新确认", 409)
                if action == "enable" and not live(db, owner, plugin.slot):
                    raise HostError("plugin_changed", "请先重启以应用插件变更", 409)
                for job in jobs:
                    cancelled.extend(interrupt(db, session=session, owner=owner, job=job))
                    value = {"enabled": False}
                    if action == "enable":
                        value = {**scope, "enabled": True, "grant_id": uuid4().hex, "revision": uuid4().hex,
                                 "basis": offers[job].basis}
                    put(db, value, "grant", session, owner, job)
                if action == "enable" and body.resident:
                    put(db, {**settings(db), "resident": True}, "settings")
            self._notify(cancelled)
        elif action in ("pause", "resume"):
            self.pause(action == "pause")
        return {"grants": self.grants(plugin, session), "preview": preview if action == "preview" else None,
                "scope": scope, "revision": revision, "paused": self.paused()}

    def admit(self, op, plugin, job, request, launch):
        from .reply_store import latest_reply, write_operation
        session, owner = op.session, plugin.id
        rid = checked_id(request.request_id)
        body = {**asdict(request), "valid_from": instant(request.valid_from), "valid_until": instant(request.valid_until)}
        if request.valid_until <= request.valid_from:
            raise ValueError("时间窗为空")
        for key in ("grant_revision", "expected_last_message_id", "basis_id"):
            if body[key] is not None:
                checked_id(body[key])
        scope = ("request", session, owner, job, rid)
        with self.store.transaction() as db:
            grant = valid_grant(db, session, plugin, job)
            prior = read(db, *scope)
        config = reason = None
        if not prior and grant and grant["revision"] == request.grant_revision:
            try:
                with proposing(owner, [job]):
                    config = self.host.interactive.configuration(
                        session, grant["role"], trigger="event", allowed_tools=set(grant["tools"]),
                        providers=grant["providers"], allowed_external=grant["external"])
                if self.model_scope(config) != grant["model"] or self.store.turn_policy(session) != grant["policy"]:
                    reason = "grant_changed"
            except HostError as exc:
                reason = exc.code

        # 所有可执行回调在事务之外。J 的终态、R 的唯一认领与 T 的占用不可分割。
        host = self.host
        with host._cancellation_lock, host.interactive._lock, self.store.transaction(write=True) as db:
            host._check_cancel(op.id)
            prior = read(db, *scope)
            if prior:
                if prior["body"] != body:
                    raise HostError("request_conflict", "同一请求编号不可更换参数", 409)
                result = prior["result"]
            else:
                current = valid_grant(db, session, plugin, job)
                expected, upper = last(db, session)
                basis_key = ("basis", session, owner, job, request.basis_id)
                basis = read(db, *basis_key) if request.basis_id else None
                row = latest_reply(db, session)
                clock = datetime.now(UTC)
                reply = None
                decision = "accepted"
                if (not current or current["revision"] != request.grant_revision or settings(db)["paused"]
                        or read(db, "revoked", session, owner, job, rid) or (basis and basis.get("revoked"))):
                    decision = "revoked"
                elif not request.valid_from <= clock < request.valid_until:
                    decision = "expired" if clock >= request.valid_until else "early"
                elif current["basis"] == "user_action" and (
                        not basis or basis.get("used") or basis["grant"] != current["grant_id"]
                        or basis["until"] < body["valid_until"]):
                    decision = "basis_invalid"
                elif current["basis"] == "standing" and request.basis_id is not None:
                    decision = "basis_invalid"
                elif expected != request.expected_last_message_id:
                    decision = "stale"
                elif (host.jobs._busy() or host._closing.is_set()
                      or row and (row["phase"] in ("queued", "running") or
                                  row["phase"] in ("failed", "cancelled") and not event_result(db, row["id"]))
                      or db.execute("SELECT 1 FROM synchronous_replies WHERE session=?", (session,)).fetchone()):
                    decision = "busy"
                elif reason or not config:
                    decision = "configuration"
                    put(db, {**current, "reason": reason or "grant_changed"}, "grant", session, owner, job)
                else:
                    run = {**body, "session": session, "owner": owner, "job": job, "expected": expected,
                           "revision": current["revision"], "limits": current["limits"],
                           "providers": {name: item.slot for name, item in config.active.items()}}
                    try:
                        allowance(db, run)
                    except HostError:
                        decision = "limit"
                if decision == "accepted":
                    reply = uuid4().hex
                    if basis:
                        put(db, {**basis, "used": reply}, *basis_key)
                    write_operation(db, reply, "native_event", None, "event_reply", session)
                    db.execute("INSERT INTO interactive_replies(id,session,role,start_id,seen) VALUES(?,?,?,?,?)",
                               (reply, session, current["role"], op.id, upper))
                    save_run(db, reply, run)
                    progress = {"trigger": "event", "request_id": rid, "job": job, "job_operation_id": op.id,
                                "operation_id": reply, "assistant_ids": [], "published_count": 0,
                                "dispatched": False, "silent": False, "first_message_id": None, "first_ordinal": None}
                    db.execute("UPDATE operations SET result=? WHERE id=?", (encode(progress), reply))
                result = {"job": job, "request_id": rid, "decision": decision, "reply_operation_id": reply,
                          "reason": reason if decision == "configuration" else decision}
                put(db, {"body": body, "result": result}, *scope)
            db.execute("""UPDATE operations SET status='completed',result=?,
                          duration_ms=round((julianday('now')-julianday(started_at))*86400000) WHERE id=?""",
                       (encode(result), op.id))
            host._cancel_events.pop(op.id, None)
        if not prior and reply:
            launch.append((reply, config))
        return result

    def dispatch(self, operation, model_id, call):
        with self.store.transaction(write=True) as db:
            run = run_for(db, operation)
            if not run:
                raise HostError("operation_cancelled", "事件已结束", 409)
            self.host.interactive.store._owner(db, operation)
            grant = read(db, "grant", run["session"], run["owner"], run["job"])
            if model_id != grant["model"]["id"]:
                raise HostError("event_model_forbidden", "此模型未获事件回合授权", 403)
            result = event_result(db, operation)
            if not result["dispatched"]:
                allowance(db, run, charge="attempts")
                result.update(dispatched=True, first_call_id=call)
                db.execute("UPDATE operations SET result=? WHERE id=?", (encode(result), operation))

    def external(self, ctx, target, call_id):
        from .sdk import _dispatch
        dispatch = _dispatch.get()
        with self.store.transaction(write=True) as db:
            self.host.interactive.store._owner(db, ctx.operation_id)
            run = run_for(db, ctx.operation_id)
            grant = read(db, "grant", ctx.session_id, run["owner"], run["job"])
            if (not dispatch or dispatch[:2] != (ctx.operation_id, ctx._plugin.id)
                    or target not in grant["external"].get(dispatch[3], ())):
                raise HostError("event_target_forbidden", "当前工具外发目标未获授权", 403)
            key = ("external", ctx.session_id, ctx._plugin.id, ctx.operation_id, call_id)
            if not call_id or read(db, *key):
                raise HostError("external_conflict", "外发调用编号缺失或已使用", 409)
            put(db, {"target": target, "tool": dispatch[3], "call": dispatch[4]}, *key)
