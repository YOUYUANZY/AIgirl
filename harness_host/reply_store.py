"""即时输入、公开气泡和执行占用的 SQLite 提交边界。"""

import json
from uuid import uuid4

from .errors import HostError
from .event_turns import advance, check_run, event_result, interrupt, run_for
from .image_inputs import attach_media, user_parts
from .store import QUOTE_FIELD, append_tool_media, attach_quote, decode_message, encode, insert_message, now


SCHEMA = """
CREATE TABLE IF NOT EXISTS interactive_replies (
    seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL REFERENCES operations(id),
    session TEXT NOT NULL REFERENCES companions(id) ON DELETE CASCADE,
    role TEXT NOT NULL, start_id TEXT NOT NULL, previous TEXT, resume_through INTEGER,
    phase TEXT NOT NULL DEFAULT 'queued', cancel_requested INTEGER NOT NULL DEFAULT 0,
    seen INTEGER, answered INTEGER, error TEXT
);
CREATE INDEX IF NOT EXISTS interactive_replies_session ON interactive_replies(session, seq);
CREATE UNIQUE INDEX IF NOT EXISTS interactive_replies_active ON interactive_replies(session)
    WHERE phase IN ('queued','running') AND cancel_requested=0;
CREATE TABLE IF NOT EXISTS interactive_requests (
    operation TEXT PRIMARY KEY REFERENCES operations(id),
    session TEXT NOT NULL REFERENCES companions(id) ON DELETE CASCADE,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS message_replies (
    message TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    reply TEXT NOT NULL REFERENCES interactive_replies(id) ON DELETE CASCADE,
    responds_to INTEGER
);
CREATE INDEX IF NOT EXISTS message_replies_reply ON message_replies(reply);
CREATE TABLE IF NOT EXISTS interactive_sends (
    call TEXT PRIMARY KEY REFERENCES tool_calls(id),
    reply TEXT NOT NULL REFERENCES interactive_replies(id) ON DELETE CASCADE,
    receipt TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS interactive_sends_reply ON interactive_sends(reply);
CREATE TABLE IF NOT EXISTS text_sequences (
    call TEXT PRIMARY KEY REFERENCES tool_calls(id) ON DELETE CASCADE,
    reply TEXT NOT NULL REFERENCES interactive_replies(id) ON DELETE CASCADE,
    seen INTEGER NOT NULL, total INTEGER NOT NULL CHECK(total > 0), finish INTEGER NOT NULL,
    sent INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'running'
);
CREATE INDEX IF NOT EXISTS text_sequences_reply ON text_sequences(reply);
CREATE TABLE IF NOT EXISTS text_sequence_items (
    call TEXT NOT NULL REFERENCES text_sequences(call) ON DELETE CASCADE,
    position INTEGER NOT NULL, message TEXT UNIQUE NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    PRIMARY KEY(call,position)
);
CREATE TABLE IF NOT EXISTS synchronous_replies (
    session TEXT PRIMARY KEY REFERENCES companions(id) ON DELETE CASCADE,
    operation TEXT NOT NULL
);
"""


def latest_reply(db, session):
    return db.execute("SELECT * FROM interactive_replies WHERE session=? ORDER BY seq DESC LIMIT 1",
                      (session,)).fetchone()


def has_session(db, session):
    if not db.execute("SELECT 1 FROM companions WHERE id=?", (session,)).fetchone():
        raise HostError("session_missing", "时间线不存在", 404)


def active(row):
    return row is not None and row["phase"] in ("queued", "running") and not row["cancel_requested"]


def busy():
    return HostError("session_busy", "此会话已有另一种发送方式正在执行", 409)


def linked(db, reply, role, *, after=0):
    return db.execute(f"""SELECT messages.*,{QUOTE_FIELD} FROM message_replies l JOIN messages ON messages.id=l.message
                         WHERE l.reply=? AND messages.role=? AND messages.ordinal>? ORDER BY messages.ordinal""",
                      (reply, role, after)).fetchall()


def write_operation(db, identifier, source, request, path, session):
    db.execute("INSERT INTO operations(id,source,request,path,session,started_at) VALUES(?,?,?,?,?,?)",
               (identifier, source, request, path, session, now()))


def new_reply(db, session, role, start, *, previous=None, resume_through=None):
    identifier = uuid4().hex
    write_operation(db, identifier, "native_interactive", None, "interactive_reply", session)
    db.execute("""INSERT INTO interactive_replies(id,session,role,start_id,previous,resume_through)
                  VALUES(?,?,?,?,?,?)""", (identifier, session, role, start, previous, resume_through))
    return identifier


def reply_result(db, row):
    users = [message["id"] for message in linked(db, row["id"], "user")]
    if row["resume_through"] is not None:
        resumed = db.execute("""SELECT id FROM messages WHERE session=? AND role='user' AND ordinal BETWEEN
                                (SELECT ordinal FROM messages WHERE id=?) AND ? ORDER BY ordinal""",
                             (row["session"], row["start_id"], row["resume_through"]))
        users = [*(message["id"] for message in resumed), *users]
    assistants = [message["id"] for message in linked(db, row["id"], "assistant")]
    event = event_result(db, row["id"])
    if event:
        run = run_for(db, row["id"])
        return {**event, "assistant_ids": assistants, "published_count": len(assistants),
                "assistant_id": assistants[-1] if assistants else None,
                "first_message_id": run.get("first_message_id"), "first_ordinal": run.get("first_ordinal")}
    return {"operation_id": row["id"], "user_id": row["start_id"], "user_ids": users,
            "assistant_id": assistants[-1] if assistants else None, "assistant_ids": assistants,
            "published_count": len(assistants)}


def finish(db, row, status, code=None, *, successor=None, duration=None, silent=False):
    result = reply_result(db, row)
    if result.get("trigger") == "event":
        result.update(finished_at=now(), silent=silent, reason=code or ("silent" if silent else status))
    if code:
        result["code"] = code
    if successor:
        result["successor_reply_operation_id"] = successor
    db.execute("UPDATE interactive_replies SET phase=?,error=? WHERE id=?", (status, code, row["id"]))
    db.execute("UPDATE operations SET status=?,duration_ms=?,result=? WHERE id=?",
               (status, duration, encode(result), row["id"]))
    return result


class ReplyStore:
    def __init__(self, store):
        self.store = store
        with store.transaction() as db:
            db.executescript(SCHEMA)
        with store.transaction(write=True) as db:
            db.execute("DELETE FROM synchronous_replies")
            db.execute("""UPDATE operations SET status='failed',
                          result=json_object('decision','interrupted','request_id',NULL,
                                             'reply_operation_id',NULL,'code','host_interrupted')
                          WHERE source='session_job' AND path LIKE 'turn-job/%' AND status='pending'""")
            db.execute("""UPDATE text_sequences SET status=CASE WHEN r.cancel_requested
                          THEN 'operation_cancelled' ELSE 'host_interrupted' END
                          FROM interactive_replies r WHERE r.id=text_sequences.reply AND text_sequences.status='running'""")
            db.execute("""UPDATE tool_calls SET
                          status=CASE s.status WHEN 'completed' THEN 'completed' WHEN 'operation_cancelled' THEN 'cancelled'
                                   WHEN 'input_advanced' THEN 'rejected' ELSE 'failed' END,
                          result=json_object('sent',s.sent,'total',s.total,'delivery_status',s.status),
                          error=CASE WHEN s.status!='completed' THEN json_object('code',s.status) END
                          FROM text_sequences s WHERE s.call=tool_calls.id AND tool_calls.status IN ('requested','running')""")
            for row in db.execute("SELECT * FROM interactive_replies WHERE phase IN ('queued','running')").fetchall():
                code = "operation_cancelled" if row["cancel_requested"] else "host_interrupted"
                finish(db, row, "cancelled" if row["cancel_requested"] else "failed", code)
            db.execute("""UPDATE tool_calls SET status='completed',
                          result=json_object('media_ids', CASE WHEN json_extract(receipt,'$.media_id') IS NULL
                            THEN json_array() ELSE json_array(json_extract(receipt,'$.media_id')) END)
                          FROM interactive_sends WHERE call=tool_calls.id AND status IN ('requested','running')""")
            # 已登记派发但未收到结果的工具可能已经产生外部效果。
            db.execute("""UPDATE tool_calls SET status='unknown',error=?
                          WHERE operation IN (SELECT id FROM interactive_replies) AND status='running'""",
                       (encode({"code": "host_interrupted"}),))
            db.execute("""UPDATE tool_calls SET status='rejected',error=?
                          WHERE operation IN (SELECT id FROM interactive_replies) AND status='requested'""",
                       (encode({"code": "tool_not_dispatched"}),))

    def claim_synchronous(self, session, operation, path, reply_to, image_ref, text, *, preflight=False):
        with self.store.transaction(write=True) as db:
            has_session(db, session)
            prior = db.execute("""SELECT result FROM operations WHERE id=? AND session=? AND path=?
                                  AND status='completed'""", (operation, session, path)).fetchone()
            if prior:
                result = json.loads(prior["result"])
                original = db.execute("SELECT original FROM messages WHERE id=?", (result.get("user_id"),)).fetchone()
                if (result.get("reply_to_message_id") != reply_to or result.get("image") != image_ref
                        or not original or original["original"] != text):
                    raise HostError("operation_conflict", "操作编号已用于其他消息内容", 409)
                return result
            row = latest_reply(db, session)
            if db.execute("SELECT 1 FROM operations WHERE id=?", (operation,)).fetchone():
                raise HostError("operation_exists", "操作编号已有记录", 409)
            if active(row) and event_result(db, row["id"]):
                if not preflight:
                    return row["id"]
                interrupt(db, session=session)
            elif active(row):
                raise busy()
            if db.execute(
                    "SELECT 1 FROM synchronous_replies WHERE session=?", (session,)).fetchone():
                raise busy()
            db.execute("INSERT INTO synchronous_replies VALUES(?,?)", (session, operation))

    def release_synchronous(self, session, operation):
        with self.store.transaction(write=True) as db:
            db.execute("DELETE FROM synchronous_replies WHERE session=? AND operation=?", (session, operation))

    def accept(self, operation, *, text=None, role=None, previous=None, prepared_role=None, reply_to=None, quote_enabled=False,
               image_ref=None, resolve_image=None):
        session = operation.session
        with self.store.transaction(write=True) as db:
            has_session(db, session)
            prior = db.execute("""SELECT o.result,r.session,r.payload,m.original FROM operations o
                                  LEFT JOIN interactive_requests r ON r.operation=o.id
                                  LEFT JOIN messages m ON m.operation=o.id AND m.role='user'
                                  WHERE o.id=?""",
                               (operation.id,)).fetchone()
            if prior:
                payload = json.loads(prior["payload"]) if prior["payload"] else {}
                equivalent = (payload == {"previous": previous} if previous is not None
                              else "role" in payload and role in (None, payload["role"]) and text == prior["original"]
                              and reply_to == payload.get("reply_to_message_id") and image_ref == payload.get("image"))
                if prior["session"] != session or not equivalent:
                    raise HostError("operation_conflict", "操作编号已用于其他请求", 409)
                return json.loads(prior["result"]), False, False
            if reply_to:
                if not quote_enabled:
                    raise HostError("quote_unavailable", "引用功能未启用", 409)
                if not db.execute("SELECT 1 FROM messages WHERE session=? AND id=?", (session, reply_to)).fetchone():
                    raise HostError("quote_target_missing", "引用的消息不存在", 404)
            row = latest_reply(db, session)
            if previous is not None:
                target = db.execute("SELECT * FROM interactive_replies WHERE id=? AND session=?",
                                    (previous, session)).fetchone()
                if target is None:
                    raise HostError("reply_missing", "回复不存在或不属于此会话", 404)
                if row["id"] != previous or row["phase"] not in ("failed", "cancelled") or event_result(db, previous):
                    raise HostError("reply_not_resumable", "只能继续最近一次已经停止或失败的回复", 409)
                role = row["role"]
            if db.execute("SELECT 1 FROM synchronous_replies WHERE session=?", (session,)).fetchone():
                if previous is not None:
                    raise HostError("reply_not_resumable", "此会话正在执行回复", 409)
                raise busy()
            attach = active(row) and not event_result(db, row["id"])
            if attach:
                if role is not None and role != row["role"]:
                    raise HostError("active_role_conflict", "此轮正在使用其他角色", 409)
                role = row["role"]
            else:
                role = role if role is not None else "native"
                if prepared_role != role:
                    return role
            write_operation(db, operation.id, operation.source, operation.request, operation.path, session)
            if previous is not None:
                through = db.execute("SELECT max(ordinal) FROM messages WHERE session=?", (session,)).fetchone()[0]
                reply = new_reply(db, session, role, row["start_id"], previous=previous, resume_through=through)
                payload = {"previous": previous}
                receipt = {"operation_id": operation.id, "reply_operation_id": reply}
            else:
                image = resolve_image() if image_ref else None
                parts = user_parts(text, image)
                media = attach_media(parts[0], image) if image else None
                identifier, ordinal = insert_message(db, session, operation.id, "user", text, parts)
                if image:
                    db.execute("INSERT INTO media VALUES(?,?,?,?)", (media, identifier, image.payload["mime"], image.payload["bytes"]))
                attach_quote(db, session, identifier, reply_to)
                if not attach and active(row):
                    interrupt(db, session=session)
                reply = row["id"] if attach else new_reply(db, session, role, identifier)
                db.execute("INSERT INTO message_replies(message,reply) VALUES(?,?)", (identifier, reply))
                payload = {"role": role}
                receipt = {"operation_id": operation.id, "message_id": identifier,
                           "reply_operation_id": reply, "ordinal": ordinal}
                if image_ref:
                    payload["image"] = receipt["image"] = image_ref
                if reply_to:
                    payload["reply_to_message_id"] = receipt["reply_to_message_id"] = reply_to
            db.execute("INSERT INTO interactive_requests VALUES(?,?,?)", (operation.id, session, encode(payload)))
            db.execute("UPDATE operations SET status='completed',duration_ms=0,result=? WHERE id=?",
                       (encode(receipt), operation.id))
            return receipt, True, not attach

    def state(self, session):
        with self.store.transaction(snapshot=True) as db:
            has_session(db, session)
            row = latest_reply(db, session)
            synchronous = db.execute("SELECT operation FROM synchronous_replies WHERE session=?", (session,)).fetchone()
            last = db.execute("SELECT id FROM messages WHERE session=? ORDER BY ordinal DESC LIMIT 1",
                              (session,)).fetchone()
            seen = db.execute("SELECT id FROM messages WHERE session=? AND ordinal=?",
                              (session, row["seen"])).fetchone() if row and row["seen"] is not None else None
            phase = "idle"
            event = row and event_result(db, row["id"])
            if event:
                seen = None
            if row and row["phase"] != "completed" and (not event or row["phase"] in ("queued", "running")):
                phase = "running" if row["phase"] in ("queued", "running") else "needs_action"
            return {**({"trigger": "event"} if event else {}), "phase": phase, "queued": bool(row and row["phase"] == "queued"), "reply_operation_id": row["id"] if row else None,
                    "synchronous_operation_id": synchronous[0] if synchronous else None,
                    "role_id": row["role"] if row else None, "last_message_id": last["id"] if last else None,
                    "last_seen_input_id": seen["id"] if seen else None,
                    "cancel_requested": bool(row and row["cancel_requested"]), "error_code": row["error"] if row else None}

    def control(self, identifier):
        with self.store.transaction() as db:
            return db.execute("SELECT * FROM interactive_replies WHERE id=?", (identifier,)).fetchone()

    def request_cancel(self, identifier):
        with self.store.transaction(write=True) as db:
            row = db.execute("SELECT * FROM interactive_replies WHERE id=?", (identifier,)).fetchone()
            if row is None:
                return None
            if row["phase"] not in ("queued", "running", "cancelled"):
                raise HostError("operation_not_cancellable", "此操作当前无法请求停止", 409)
            changed = not row["cancel_requested"] and row["phase"] != "cancelled"
            if changed:
                db.execute("UPDATE interactive_replies SET cancel_requested=1 WHERE id=?", (identifier,))
            return changed

    def cancel_all(self):
        with self.store.transaction(write=True) as db:
            db.execute("UPDATE interactive_replies SET cancel_requested=1 WHERE phase IN ('queued','running')")

    def claim(self, identifier):
        with self.store.transaction(write=True) as db:
            row = db.execute("SELECT * FROM interactive_replies WHERE phase='queued' AND id=?", (identifier,)).fetchone()
            if row is None:
                return None
            db.execute("UPDATE interactive_replies SET phase='running' WHERE id=?", (row["id"],))
            return row

    def initial(self, row):
        with self.store.transaction(snapshot=True) as db:
            initial = db.execute(f"SELECT *,{QUOTE_FIELD} FROM messages WHERE id=?", (row["start_id"],)).fetchone()
            if initial is None:
                raise HostError("operation_cancelled", "时间线已删除", 409)
            past = []
            if row["resume_through"] is not None:
                past = db.execute(f"SELECT *,{QUOTE_FIELD} FROM messages WHERE session=? AND ordinal>? AND ordinal<=? ORDER BY ordinal",
                                  (row["session"], initial["ordinal"], row["resume_through"])).fetchall()
            return decode_message(initial, quote_context=True), [decode_message(message, quote_context=True) for message in past]

    def recovery_context(self, row):
        with self.store.transaction(snapshot=True) as db:
            return [dict(call) for call in db.execute("""WITH RECURSIVE chain(id,previous) AS (
                       SELECT id,previous FROM interactive_replies WHERE id=?
                       UNION ALL
                       SELECT r.id,r.previous FROM interactive_replies r JOIN chain c ON c.previous=r.id)
                       SELECT t.id,t.operation,t.tool,
                              CASE WHEN s.call IS NOT NULL THEN 'completed'
                                   WHEN t.status IN ('running','requested') THEN 'unknown'
                                   ELSE t.status END AS status
                       FROM tool_calls t JOIN chain c ON c.id=t.operation
                       LEFT JOIN interactive_sends s ON s.call=t.id ORDER BY t.ordinal""", (row["previous"],))]

    def delivery_summary(self, session, operation, upper, *, replayed):
        """从上一回复的提交事务读取计数，切到回复中间的历史快照不作汇总。"""
        with self.store.transaction(snapshot=True) as db:
            reply = db.execute("SELECT phase FROM interactive_replies WHERE session=? AND id=?",
                               (session, operation)).fetchone()
            if not reply or reply["phase"] in ("queued", "running"):
                return None
            published = db.execute("""SELECT count(*),max(m.ordinal) FROM message_replies r
                                      JOIN messages m ON m.id=r.message WHERE r.reply=? AND m.role='assistant'""",
                                   (operation,)).fetchone()
            if not published[0] or published[1] >= upper:
                return None
            singles = db.execute("SELECT count(*) FROM interactive_sends WHERE reply=?", (operation,)).fetchone()[0]
            groups = db.execute("SELECT sent,total FROM text_sequences WHERE reply=? ORDER BY rowid", (operation,)).fetchall()
            calls = db.execute("""SELECT count(*) FROM tool_calls WHERE operation=? AND tool IN ('send_text','send_media')
                                  AND owner='host'""", (operation,)).fetchone()[0]
            images = db.execute("""SELECT json_extract(details,'$.model_call.candidate_images') FROM usage
                                   WHERE operation=? AND owner='host' AND
                                   json_type(details,'$.model_call.candidate_images')='object' ORDER BY ordinal""",
                                (operation,)).fetchall()
            if replayed and published[0] == singles == calls == 1 and not groups and not images:
                return None
            direct = published[0] - singles - sum(group["sent"] for group in groups)
            facts = [f"已发布 {published[0]} 条", f"直接正文 {direct} 条", f"发送工具请求 {calls} 次"]
            facts.extend(f"文字组实际送达 {g['sent']}/{g['total']} 条" for g in groups)
            for row in images:
                report = json.loads(row[0])
                text = f"模型请求实际附图 {len(report['sent'])}/{report['offered']} 张"
                if report["skipped"]:
                    text += "（" + "、".join(f"{reason} × {n}" for reason, n in report["skipped"].items()) + "）"
                facts.append(text)
            return "你（assistant）上次回复的发送记录：" + "，".join(facts) + "。"

    def history_sends(self, session, upper):
        """读取最近一次公开回复中，有发布凭据与模型参数的发送动作。"""
        with self.store.transaction(snapshot=True) as db:
            rows = db.execute("""WITH latest AS (
                       SELECT r.id FROM interactive_replies r WHERE r.session=? AND (EXISTS (
                           SELECT 1 FROM interactive_sends s
                           JOIN messages m ON m.id=json_extract(s.receipt,'$.message_id')
                           WHERE s.reply=r.id AND m.ordinal<?) OR EXISTS (
                           SELECT 1 FROM text_sequences s JOIN text_sequence_items i ON i.call=s.call
                           JOIN messages m ON m.id=i.message WHERE s.reply=r.id AND m.ordinal<?))
                       ORDER BY r.seq DESC LIMIT 1)
                       SELECT t.id,t.tool,t.tool_call_id,s.receipt,
                              json_extract(e.details,'$.messages') AS output
                       FROM latest JOIN interactive_sends s ON s.reply=latest.id
                       JOIN messages m ON m.id=json_extract(s.receipt,'$.message_id')
                       JOIN tool_calls t ON t.id=s.call AND t.owner='host'
                       JOIN events e ON e.operation=s.reply AND e.name='model_output' AND e.owner='host'
                                    AND json_extract(e.details,'$.call_id')=t.model_call_id
                       WHERE m.session=? AND m.ordinal<? AND json_extract(m.parts,'$[0].image_ref') IS NULL""", (session, upper, upper, session, upper))
            sends = {}
            for row in rows:
                calls = [call for message in json.loads(row["output"] or "[]")
                         for call in message.get("tool_calls", ())]
                if len(calls) == 1 and row["tool_call_id"] and (
                        calls[0]["id"], calls[0]["name"]) == (row["tool_call_id"], row["tool"]):
                    receipt = json.loads(row["receipt"])
                    args = dict(calls[0]["args"])
                    args.setdefault("finish", receipt.pop("effective_finish", False))
                    sends[receipt["message_id"]] = (row["id"], row["tool"], args, receipt)
            return sends

    def _owner(self, db, identifier):
        row = db.execute("SELECT * FROM interactive_replies WHERE id=?", (identifier,)).fetchone()
        if not active(row):
            raise HostError("operation_cancelled", "回复已停止或时间线已删除", 409)
        run = run_for(db, identifier)
        if run:
            check_run(db, run)
        return row

    def silence(self, identifier, duration):
        with self.store.transaction(write=True) as db:
            row = self._owner(db, identifier)
            if row["answered"] is not None or not event_result(db, identifier):
                raise HostError("invalid_tool_arguments", "仅在事件回合首条发送前可以保持安静", 409)
            finish(db, row, "completed", duration=duration, silent=True)

    def _latest_input(self, db, session):
        return db.execute("SELECT max(ordinal) FROM messages WHERE session=? AND role='user'", (session,)).fetchone()[0]

    def _publication_owner(self, db, identifier, seen):
        row = self._owner(db, identifier)
        if not event_result(db, identifier) and self._latest_input(db, row["session"]) != seen:
            raise HostError("input_advanced", "对方已发来新消息，这一步未执行", 409)
        return row

    def check_publication(self, identifier, seen):
        with self.store.transaction(snapshot=True) as db:
            self._publication_owner(db, identifier, seen)

    def request_messages(self, identifier, through, seen):
        with self.store.transaction(write=True) as db:
            owner = self._owner(db, identifier)
            rows = linked(db, identifier, "user", after=through)
            last_seen = rows[-1]["ordinal"] if rows else seen
            db.execute("UPDATE interactive_replies SET seen=? WHERE id=?", (last_seen, identifier))
            return [decode_message(row, quote_context=True) for row in rows], last_seen, owner["answered"]

    def dispatch(self, identifier, call, seen, *, mixed):
        with self.store.transaction(write=True) as db:
            self._publication_owner(db, identifier, seen)
            if mixed:
                raise HostError("mixed_send_actions", "同一步包含发送和其他调用，本步均未执行", 409)
            db.execute("UPDATE tool_calls SET status='running' WHERE id=?", (call,))

    def delete_session(self, session):
        def cancel_replies(db):
            for row in db.execute("SELECT * FROM interactive_replies WHERE session=? AND phase IN ('queued','running')",
                                  (session,)).fetchall():
                finish(db, row, "cancelled", "operation_cancelled")

        return self.store.delete_session(session, before_delete=cancel_replies)

    def send_receipt(self, identifier, call):
        with self.store.transaction() as db:
            row = db.execute("SELECT receipt FROM interactive_sends WHERE call=? AND reply=?",
                             (call, identifier)).fetchone()
            if row:
                receipt = json.loads(row["receipt"])
                receipt.pop("effective_finish", None)
                return receipt

    def begin_sequence(self, identifier, call, seen, total, final):
        """只有首次取得组的调用者有权执行转换和发送。终态可重放。"""
        with self.store.transaction(write=True) as db:
            prior = db.execute("SELECT status FROM text_sequences WHERE call=? AND reply=?", (call, identifier)).fetchone()
            if prior:
                if prior["status"] == "running":
                    raise HostError("sequence_in_progress", "这一组文字正在发送", 409)
                return False
            self._publication_owner(db, identifier, seen)
            db.execute("INSERT INTO text_sequences(call,reply,seen,total,finish) VALUES(?,?,?,?,?)",
                       (call, identifier, seen, total, final))
            return True

    def close_sequence(self, identifier, call, reason):
        with self.store.transaction(write=True) as db:
            db.execute("UPDATE text_sequences SET status=? WHERE reply=? AND call=? AND status='running'",
                       (reason, identifier, call))

    def sequence_receipt(self, identifier, call):
        with self.store.transaction(snapshot=True) as db:
            group = db.execute("SELECT total,status FROM text_sequences WHERE reply=? AND call=?", (identifier, call)).fetchone()
            if group is None:
                return None
            rows = db.execute(f"""SELECT messages.*,{QUOTE_FIELD} FROM text_sequence_items i
                                  JOIN messages ON messages.id=i.message WHERE i.call=? ORDER BY i.position""", (call,))
            return {**dict(group), "items": [decode_message(row, quote_context=True) for row in rows]}

    def publish(self, identifier, seen, original, part, duration, *, call=None, final=True, source=None, reply_to=None,
                position=None):
        with self.store.transaction(write=True) as db:
            if position is not None:
                group = db.execute("SELECT * FROM text_sequences WHERE call=? AND reply=?", (call, identifier)).fetchone()
                if (group is None or group["status"] != "running" or group["sent"] != position
                        or group["seen"] != seen or position >= group["total"]):
                    raise HostError("sequence_position_conflict", "这条文字已发送或该组已经结束", 409)
                last = position + 1 == group["total"]
                final = last and group["finish"]
            elif call is not None:
                prior = db.execute("SELECT receipt FROM interactive_sends WHERE call=? AND reply=?",
                                   (call, identifier)).fetchone()
                if prior:
                    receipt = json.loads(prior["receipt"])
                    receipt.pop("effective_finish", None)
                    return receipt, None
            row = self._publication_owner(db, identifier, seen)
            stored = {"kind": part.kind, "content": part.content}
            if source is not None:
                attach_media(stored, part)
            message, ordinal = insert_message(db, row["session"], identifier, "assistant", original, [stored])
            attach_quote(db, row["session"], message, reply_to)
            run = run_for(db, identifier)
            if run:
                advance(db, run, identifier, message, ordinal, source is not None)
            db.execute("INSERT INTO message_replies VALUES(?,?,?)", (message, identifier, None if run else seen))
            db.execute("UPDATE interactive_replies SET answered=? WHERE id=?", (seen, identifier))
            receipt = {"message_id": message, "content": part.content}
            if reply_to:
                receipt["reply_to_message_id"] = reply_to
            if source is not None:
                media = stored["media_id"]
                db.execute("INSERT INTO media VALUES(?,?,?,?)", (media, message, part.payload["mime"], part.payload["bytes"]))
                append_tool_media(db, source, [media])
                receipt.update(media_id=media, kind=part.kind)
            if position is not None:
                db.execute("INSERT INTO text_sequence_items VALUES(?,?,?)", (call, position, message))
                db.execute("UPDATE text_sequences SET sent=sent+1,status=? WHERE call=?",
                           ("completed" if last else "running", call))
            elif call is not None:
                db.execute("INSERT INTO interactive_sends VALUES(?,?,?)", (call, identifier, encode({**receipt, "effective_finish": final})))
            if final:
                finish(db, row, "completed", duration=duration)
            else:
                db.execute("UPDATE operations SET result=? WHERE id=?", (encode(reply_result(db, row)), identifier))
            return receipt, ordinal

    def missing_delivery(self, identifier, seen, duration, *, has_text, corrected):
        with self.store.transaction(write=True) as db:
            row = self._owner(db, identifier)
            if not event_result(db, identifier) and self._latest_input(db, row["session"]) != seen:
                return "superseded"
            if not has_text and row["answered"] == seen:
                finish(db, row, "completed", duration=duration)
                return "finish"
            if corrected:
                raise HostError("reply_delivery_missing", "模型未通过发送工具交付本次回复，可继续回复", 409)
            return "correct"

    def boundary(self, identifier, plain, duration, *, output_limit=False):
        with self.store.transaction(write=True) as db:
            row = db.execute("SELECT * FROM interactive_replies WHERE id=?", (identifier,)).fetchone()
            if row and row["phase"] == "completed":
                return False
            row = self._owner(db, identifier)
            if not plain or (not event_result(db, identifier) and self._latest_input(db, row["session"]) != row["seen"]):
                return True
            if row["answered"] == row["seen"]:
                finish(db, row, "completed", duration=duration)
                return False
            if output_limit:
                raise HostError("reply_output_limit", "达到输出上限，模型未返回可发布内容", 409)
            raise HostError("reply_action_missing", "模型未发送回应，可手动继续", 409)

    def fail(self, identifier, code, duration):
        with self.store.transaction(write=True) as db:
            row = db.execute("SELECT * FROM interactive_replies WHERE id=?", (identifier,)).fetchone()
            if row is None or row["phase"] not in ("queued", "running"):
                return None
            if row["cancel_requested"] or code == "operation_cancelled":
                return finish(db, row, "cancelled", "operation_cancelled", duration=duration)
            pending = linked(db, identifier, "user", after=row["seen"]) if code in ("step_limit", "reply_delivery_missing") and row["seen"] else []
            if not pending:
                return finish(db, row, "failed", code, duration=duration)
            # 释放唯一发布占用后即刻转交，接收凭据仍归原操作。
            db.execute("UPDATE interactive_replies SET phase='failed' WHERE id=?", (identifier,))
            successor = new_reply(db, row["session"], row["role"], pending[0]["id"])
            result = finish(db, row, "failed", code, successor=successor, duration=duration)
            db.executemany("UPDATE message_replies SET reply=? WHERE message=?",
                           [(successor, message["id"]) for message in pending])
            return result
