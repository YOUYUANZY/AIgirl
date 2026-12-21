"""以独立 SQLite 文件持久化原生会话、插件状态和操作结算。"""

from contextlib import closing, contextmanager
from datetime import UTC, datetime
from decimal import Decimal
import json
from pathlib import Path
from re import fullmatch
import sqlite3
from uuid import uuid4

from harness import summarize_usage

from .errors import HostError
from .image_inputs import attach_media, user_parts
from .logs import LEVEL_NAMES, LEVELS, LogMetadata
from .queries import OPERATION_PAGE_SIZE


_SCHEMA = """
CREATE TABLE IF NOT EXISTS companions (
    id TEXT PRIMARY KEY, name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS avatars (
    owner TEXT PRIMARY KEY NOT NULL,
    session TEXT REFERENCES companions(id) ON DELETE CASCADE,
    version TEXT NOT NULL, png BLOB NOT NULL,
    CHECK (owner = COALESCE(session, 'user'))
);
CREATE TABLE IF NOT EXISTS appearance (
    id INTEGER PRIMARY KEY CHECK (id = 1), revision INTEGER NOT NULL,
    theme TEXT NOT NULL, accent TEXT, transparency INTEGER NOT NULL, blur INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS backgrounds (
    owner TEXT PRIMARY KEY NOT NULL,
    session TEXT REFERENCES companions(id) ON DELETE CASCADE,
    version TEXT NOT NULL, webp BLOB NOT NULL,
    CHECK (owner = COALESCE(session, 'global'))
);
CREATE TRIGGER IF NOT EXISTS companion_background_revision BEFORE DELETE ON companions
WHEN EXISTS (SELECT 1 FROM backgrounds WHERE owner=OLD.id)
BEGIN
    UPDATE appearance SET revision=revision+1;
END;
CREATE TABLE IF NOT EXISTS operations (
    id TEXT PRIMARY KEY, source TEXT NOT NULL, request INTEGER,
    path TEXT NOT NULL, session TEXT, started_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending', duration_ms INTEGER, result TEXT
);
CREATE TABLE IF NOT EXISTS messages (
    ordinal INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL,
    session TEXT NOT NULL REFERENCES companions(id),
    operation TEXT NOT NULL REFERENCES operations(id),
    role TEXT NOT NULL, original TEXT NOT NULL, parts TEXT NOT NULL, created_at TEXT
);
CREATE INDEX IF NOT EXISTS messages_session_order ON messages(session, ordinal);
CREATE TABLE IF NOT EXISTS message_quotes (
    message_id TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    target_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS message_quotes_target ON message_quotes(target_id);
CREATE TABLE IF NOT EXISTS turn_policy_bindings (
    session TEXT PRIMARY KEY REFERENCES companions(id) ON DELETE CASCADE,
    policy TEXT NOT NULL, option TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_model_preferences (
    session TEXT PRIMARY KEY REFERENCES companions(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL, model_id TEXT, effort TEXT, effort_model_id TEXT
);
CREATE INDEX IF NOT EXISTS messages_operation_order ON messages(operation, ordinal);
CREATE TABLE IF NOT EXISTS tool_settings (
    scope TEXT PRIMARY KEY, revision INTEGER NOT NULL, settings TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tool_config_receipts (
    operation TEXT PRIMARY KEY REFERENCES operations(id), digest TEXT NOT NULL, result TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS media (
    id TEXT PRIMARY KEY, message TEXT NOT NULL REFERENCES messages(id),
    mime TEXT NOT NULL, bytes BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    ordinal INTEGER PRIMARY KEY, operation TEXT NOT NULL REFERENCES operations(id),
    owner TEXT NOT NULL, name TEXT NOT NULL, at TEXT NOT NULL, details TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usage (
    ordinal INTEGER PRIMARY KEY, operation TEXT NOT NULL REFERENCES operations(id),
    owner TEXT NOT NULL, call TEXT NOT NULL, details TEXT NOT NULL,
    UNIQUE(operation, owner, call)
);
CREATE INDEX IF NOT EXISTS events_operation_order ON events(operation, ordinal);
CREATE TABLE IF NOT EXISTS event_log (
    ordinal INTEGER PRIMARY KEY REFERENCES events(ordinal),
    emitter TEXT NOT NULL, kind TEXT NOT NULL, type TEXT NOT NULL, level INTEGER NOT NULL,
    refs TEXT NOT NULL, summary TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS log_tags (
    id TEXT PRIMARY KEY, label TEXT NOT NULL, description TEXT NOT NULL, owner TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS event_log_tags (
    ordinal INTEGER NOT NULL REFERENCES event_log(ordinal),
    tag TEXT NOT NULL REFERENCES log_tags(id), PRIMARY KEY(ordinal, tag)
);
CREATE INDEX IF NOT EXISTS event_log_tags_by_tag ON event_log_tags(tag, ordinal);
CREATE TABLE IF NOT EXISTS tool_calls (
    ordinal INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL,
    operation TEXT NOT NULL REFERENCES operations(id),
    model_call_id TEXT NOT NULL, tool_call_id TEXT,
    owner TEXT NOT NULL, tool TEXT NOT NULL, arguments TEXT NOT NULL,
    status TEXT NOT NULL, duration_ms INTEGER, result TEXT, error TEXT
);
CREATE INDEX IF NOT EXISTS tool_calls_operation_order ON tool_calls(operation, ordinal);
CREATE TABLE IF NOT EXISTS plugins (
    id TEXT PRIMARY KEY, desired TEXT, previous TEXT, enabled INTEGER NOT NULL,
    failure TEXT
);
CREATE TABLE IF NOT EXISTS plugin_sources (
    slot TEXT PRIMARY KEY, owner TEXT NOT NULL, operation TEXT NOT NULL,
    origin TEXT NOT NULL CHECK(origin IN ('local','official')),
    sha256 TEXT NOT NULL, tree_digest TEXT NOT NULL, min_app TEXT, max_app TEXT
);
CREATE TABLE IF NOT EXISTS plugin_data (
    owner TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(owner, key)
);
"""


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def now():
    return datetime.now(UTC).isoformat(timespec="milliseconds")


_RENDER_RECEIPTS = """SELECT e.operation, e.ordinal, json_extract(m.refs,'$.message_id') AS message_id
                      FROM events e JOIN event_log m ON m.ordinal=e.ordinal
                      WHERE m.type='desktop.history_rendered'"""
_DISPLAY_FIELDS = f"""messages.*, (messages.role='assistant' AND NOT EXISTS (
    SELECT 1 FROM ({_RENDER_RECEIPTS}) r WHERE r.operation=messages.operation AND r.message_id=messages.id
)) AS needs_display_receipt"""


QUOTE_FIELD = """(SELECT json_object('id',target.id,'role',target.role,'operation',target.operation,
                                     'parts',json(target.parts))
                  FROM message_quotes q JOIN messages target ON target.id=q.target_id
                  WHERE q.message_id=messages.id) AS quote_json"""


def attach_quote(db, session, message, target):
    if target is None:
        return
    inserted = db.execute("""INSERT INTO message_quotes(message_id,target_id)
                             SELECT ?,id FROM messages WHERE session=? AND id=?""", (message, session, target))
    if not inserted.rowcount:
        raise HostError("quote_target_missing", "引用的消息不存在", 404)


def decode_message(row, *, quote_context=False):
    message = {**dict(row), "parts": json.loads(row["parts"])}
    raw = message.pop("quote_json", None)
    if raw:
        target = json.loads(raw)
        if not quote_context:
            target.pop("operation")
        if not quote_context:
            target["parts"] = [{"kind": part["kind"], "content": part["content"]} for part in target["parts"]]
        message["reply_to"] = target
    if "needs_display_receipt" in message:
        message["needs_display_receipt"] = bool(message["needs_display_receipt"])
    return message


def insert_message(db, session, operation, role, original, parts):
    identifier = uuid4().hex
    cursor = db.execute("INSERT INTO messages(id,session,operation,role,original,parts,created_at) VALUES(?,?,?,?,?,?,?)",
                        (identifier, session, operation, role, original, encode(parts), now()))
    return identifier, cursor.lastrowid


def append_tool_media(db, call, ids):
    row = db.execute("SELECT result FROM tool_calls WHERE id=?", (call,)).fetchone()
    result = json.loads(row["result"] or "null") or {}
    result["media_ids"] = list(dict.fromkeys([*result.get("media_ids", ()), *ids]))
    db.execute("UPDATE tool_calls SET result=? WHERE id=?", (encode(result), call))


def predicate(filters):
    active = [(clause, value) for clause, value in filters if value is not None]
    if not active:
        return "", ()
    clauses, values = zip(*active)
    return " WHERE " + " AND ".join(clauses), values


def page_cursor(rows, limit, key):
    return rows[limit - 1][key] if len(rows) > limit else None


def decode_usage(row):
    return {**json.loads(row["details"]), "owner": row["owner"], "call_id": row["call"]}


def decode_event(row):
    return {**dict(row), "details": json.loads(row["details"])}


def decode_log(row):
    entry = dict(row)
    entry["level"] = LEVEL_NAMES[entry["level"]]
    for key in ("refs", "tags", "details"):
        entry[key] = json.loads(entry[key])
    return {"schema_version": 1, **entry}


def cost_summary(calls):
    known = [call for call in calls if call["cost_usd"] is not None]
    return {"call_count": len(calls), "unknown_cost_calls": len(calls) - len(known),
            "known_cost_usd": str(sum((Decimal(call["cost_usd"]) for call in known), Decimal(0))),
            "has_estimates": any(not call["reported"] for call in known)}


_LOG_JOIN = """FROM events e JOIN operations o ON o.id=e.operation
               JOIN event_log m ON m.ordinal=e.ordinal"""
_LOG_FIELDS = """e.ordinal,e.at,e.operation AS operation_id,o.session AS session_id,e.owner,
                 e.name,m.emitter,m.kind,m.type,m.level,m.refs,
                 (SELECT json_group_array(tag) FROM (
                      SELECT tag FROM event_log_tags WHERE ordinal=e.ordinal ORDER BY tag
                 )) AS tags"""


class Store:
    """持有单个宿主数据库路径，所有事务使用独立连接。"""

    def __init__(self, root: Path):
        self.path = root / "host.sqlite3"
        root.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            db.executescript(_SCHEMA)
        with self.transaction(write=True) as db:
            if not any(row["name"] == "created_at" for row in db.execute("PRAGMA table_info(messages)")):
                db.execute("ALTER TABLE messages ADD COLUMN created_at TEXT")

    @contextmanager
    def transaction(self, *, write=False, snapshot=False):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            if write or snapshot:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def create_session(self, name):
        session = {"id": uuid4().hex, "name": name}
        with self.transaction() as db:
            db.execute("INSERT INTO companions(id,name) VALUES(:id,:name)", session)
        return session

    def sessions(self):
        with self.transaction() as db:
            return [dict(row) for row in db.execute("SELECT * FROM companions ORDER BY rowid")]

    def has_session(self, session):
        with self.transaction() as db:
            return db.execute("SELECT 1 FROM companions WHERE id=?", (session,)).fetchone() is not None

    def rename_session(self, session, name):
        with self.transaction() as db:
            cursor = db.execute("UPDATE companions SET name=? WHERE id=?", (name, session))
            return {"id": session, "name": name} if cursor.rowcount else None

    def turn_policy(self, session):
        with self.transaction() as db:
            row = db.execute("SELECT policy,option FROM turn_policy_bindings WHERE session=?", (session,)).fetchone()
            return dict(row) if row else None

    def chat_model_preference(self, session):
        with self.transaction() as db:
            row = db.execute("SELECT revision,model_id,effort,effort_model_id FROM chat_model_preferences WHERE session=?",
                             (session,)).fetchone()
            return dict(row) if row else {"revision": 0, "model_id": None, "effort": None, "effort_model_id": None}

    def set_chat_model_preference(self, session, revision, model_id, effort, effort_model_id):
        with self.transaction(write=True) as db:
            if not db.execute("SELECT 1 FROM companions WHERE id=?", (session,)).fetchone():
                return False
            db.execute("""INSERT INTO chat_model_preferences VALUES(?,?,?,?,?) ON CONFLICT(session) DO UPDATE SET
                          revision=excluded.revision,model_id=excluded.model_id,effort=excluded.effort,
                          effort_model_id=excluded.effort_model_id""", (session, revision, model_id, effort, effort_model_id))
            return True

    def chat_model_references(self, model_id):
        with self.transaction() as db:
            return [row[0] for row in db.execute("""SELECT c.name FROM chat_model_preferences p
                    JOIN companions c ON c.id=p.session WHERE p.model_id=? ORDER BY c.rowid""", (model_id,))]

    def set_turn_policy(self, session, policy, option):
        with self.transaction(write=True) as db:
            if not db.execute("SELECT 1 FROM companions WHERE id=?", (session,)).fetchone():
                return False
            if policy is None:
                db.execute("DELETE FROM turn_policy_bindings WHERE session=?", (session,))
            else:
                db.execute("""INSERT INTO turn_policy_bindings VALUES(?,?,?) ON CONFLICT(session) DO UPDATE
                              SET policy=excluded.policy,option=excluded.option""", (session, policy, option))
            return True

    def turn_policy_references(self, policy, option):
        with self.transaction() as db:
            return [dict(row) for row in db.execute("""SELECT c.id,c.name,b.option FROM turn_policy_bindings b
                JOIN companions c ON c.id=b.session WHERE b.policy=? AND (? IS NULL OR b.option=?)
                ORDER BY c.rowid""", (policy, option, option))]

    def delete_session(self, session, *, before_delete=None):
        with self.transaction(write=True) as db:
            if before_delete:
                before_delete(db)
            db.execute("DELETE FROM media WHERE message IN (SELECT id FROM messages WHERE session=?)", (session,))
            db.execute("DELETE FROM messages WHERE session=?", (session,))
            db.execute("DELETE FROM tool_settings WHERE scope=?", (session,))
            return db.execute("DELETE FROM companions WHERE id=?", (session,)).rowcount == 1

    def history(self, session, message=None, *, upper=None, display=False, quote_context=False, suffix_cost=None, budget=None):
        with self.transaction() as db:
            where, values = predicate([("session=?", session), ("id=?", message), ("ordinal<?", upper)])
            fields = _DISPLAY_FIELDS if display else "*"
            if suffix_cost is not None:
                rows = db.execute(f"SELECT {fields},{QUOTE_FIELD} FROM messages{where} ORDER BY ordinal DESC", values)
                suffix, cost = [], 0
                for row in rows:
                    item = decode_message(row, quote_context=display or quote_context)
                    suffix.append(item)
                    cost += suffix_cost(item)
                    if cost > budget:
                        break
                suffix.reverse()
                return suffix
            rows = db.execute(f"SELECT {fields},{QUOTE_FIELD} FROM messages{where} ORDER BY ordinal", values)
            return [decode_message(row, quote_context=display or quote_context) for row in rows]

    def history_count(self, session, upper):
        with self.transaction() as db:
            return db.execute("SELECT count(*) FROM messages WHERE session=? AND ordinal<?", (session, upper)).fetchone()[0]

    def history_upper(self, session):
        with self.transaction() as db:
            return db.execute("SELECT coalesce(max(ordinal),0)+1 FROM messages WHERE session=?", (session,)).fetchone()[0]

    def session_name(self, session):
        with self.transaction() as db:
            row = db.execute("SELECT name FROM companions WHERE id=?", (session,)).fetchone()
            return row["name"] if row else None

    def preceding_times(self, session, messages):
        with self.transaction(snapshot=True) as db:
            result = []
            for item in messages:
                row = db.execute("SELECT created_at FROM messages WHERE session=? AND ordinal<? "
                                 "ORDER BY ordinal DESC LIMIT 1", (session, item["ordinal"])).fetchone()
                result.append(row["created_at"] if row else None)
            return result

    def search_history(self, session, keyword, start, end, limit, upper):
        restrictions, values = predicate([("session=?", session), ("ordinal<?", upper),
                                          ("created_at>=?", start), ("created_at<?", end)])
        if keyword:
            restrictions += (" AND EXISTS (SELECT 1 FROM json_each(messages.parts) AS part WHERE "
                             "instr(lower(json_extract(part.value,'$.content')), lower(?)) > 0)")
            values = [*values, keyword]
        with self.transaction(snapshot=True) as db:
            matches = db.execute(f"SELECT * FROM messages{restrictions} ORDER BY ordinal DESC LIMIT ?",
                                 (*values, limit + 1)).fetchall()
            rows = {}
            for match in matches[:limit]:
                rows[match["ordinal"]] = match
                for operator, direction in (("<", "DESC"), (">", "ASC")):
                    where, params = predicate([("session=?", session), ("ordinal<?", upper),
                                               (f"ordinal{operator}?", match["ordinal"])])
                    row = db.execute(f"SELECT * FROM messages{where} ORDER BY ordinal {direction} LIMIT 1",
                                     params).fetchone()
                    if row:
                        rows[row["ordinal"]] = row
            ids = {row["id"] for row in matches[:limit]}
            return {"more": len(matches) > limit, "items": [
                {"id": row["id"], "role": row["role"], "created_at": row["created_at"],
                 "match": row["id"] in ids, "content": "\\n".join(part["content"] for part in json.loads(row["parts"]))}
                for _, row in sorted(rows.items())]}

    def history_page(self, session, *, before, after, limit, upper=None, display=False):
        with self.transaction(snapshot=True) as db:
            # 总是校验游标归属。向前查找时先取最靠近游标的消息，展示时恢复发布顺序。
            anchor = None
            if before or after:
                row = db.execute("SELECT ordinal FROM messages WHERE session=? AND id=?",
                                 (session, before or after)).fetchone()
                if row is None or (upper is not None and row["ordinal"] >= upper):
                    raise LookupError("消息游标不属于当前时间线")
                anchor = row["ordinal"]
            where, values = predicate([("session=?", session), ("ordinal<?", upper),
                                       ("ordinal>?" if after else "ordinal<?", anchor)])
            direction = "ASC" if after else "DESC"
            fields = _DISPLAY_FIELDS if display else "*"
            rows = db.execute(f"SELECT {fields},{QUOTE_FIELD} FROM messages{where} ORDER BY ordinal {direction} LIMIT ?",
                              (*values, limit + 1)).fetchall()
            cursor = page_cursor(rows, limit, "id")
            items = rows[:limit] if after else reversed(rows[:limit])
            return {"items": [decode_message(row, quote_context=display) for row in items], "next_cursor": cursor}

    def publish(self, operation, session, text, original, parts, *, tool_media=(), command_result=None, reply_to=None, image=None):
        """发布 session 的正文与部件，原子保存 operation 的媒体关联、消息及已提交结果。"""
        user, assistant = uuid4().hex if text is not None else None, uuid4().hex
        with self.transaction() as db:
            stored = [{"kind": part.kind, "content": part.content} for part in parts]
            media = []
            for draft, part in zip(parts, stored, strict=True):
                if draft.kind in {"image", "audio"}:
                    identifier = attach_media(part, draft)
                    media.append((identifier, assistant, draft.payload["mime"], draft.payload["bytes"]))
            messages = []
            if user is not None:
                received_at = db.execute("SELECT started_at FROM operations WHERE id=?", (operation,)).fetchone()[0]
                received = user_parts(text, image)
                if image:
                    media.append((attach_media(received[0], image), user, image.payload["mime"], image.payload["bytes"]))
                messages.append((user, session, operation, "user", text,
                                 encode(received), received_at))
            messages.append((assistant, session, operation, "assistant", original, encode(stored), now()))
            db.executemany("INSERT INTO messages(id,session,operation,role,original,parts,created_at) VALUES(?,?,?,?,?,?,?)",
                           messages)
            attach_quote(db, session, user, reply_to)
            db.executemany("INSERT INTO media(id,message,mime,bytes) VALUES(?,?,?,?)", media)
            for call, indexes in tool_media:
                ids = [stored[index]["media_id"] for index in indexes]
                append_tool_media(db, call, ids)

            # 状态查询能在发布监听运行时看到已经提交的消息及媒体。
            if user is None:
                published = {"message_id": assistant, "media_ids": [item[0] for item in media]}
                checkpoint = {"result": {**(command_result or {}), "publish": published}}
            else:
                published = {"user_id": user, "assistant_id": assistant}
                if reply_to:
                    published["reply_to_message_id"] = reply_to
                if image:
                    published["image"] = image.payload.get("image_ref") or image.payload["photo"]
                checkpoint = published
            db.execute("UPDATE operations SET result=? WHERE id=?",
                       (encode({"operation_id": operation, **checkpoint}), operation))
        return published

    def chat_image(self, session, identifier, *, pixels=False):
        column = "b.bytes" if pixels else "b.id"
        with self.transaction() as db:
            row = db.execute(f"""SELECT {column} FROM media b JOIN messages m ON m.id=b.message
                              WHERE b.id=? AND m.session=? AND b.mime LIKE 'image/%'""",
                             (identifier, session)).fetchone()
        return row[0] if row else None

    def media(self, identifier):
        with self.transaction() as db:
            return db.execute("SELECT mime,bytes FROM media WHERE id=?", (identifier,)).fetchone()

    def begin(self, operation, source, request, path, session):
        with self.transaction() as db:
            cursor = db.execute(
                "INSERT OR IGNORE INTO operations(id,source,request,path,session,started_at) VALUES(?,?,?,?,?,?)",
                (operation, source, request, path, session, now()),
            )
            if cursor.rowcount == 0:
                return dict(db.execute("SELECT * FROM operations WHERE id=?", (operation,)).fetchone())
        return None

    def record_rejection(self, op, code):
        with self.transaction(write=True) as db:
            db.execute("""INSERT OR IGNORE INTO operations(id,source,request,path,session,started_at,status,duration_ms,result)
                          VALUES(?,?,?,?,?,?,'failed',0,?)""",
                       (op.id, op.source, op.request, op.path, op.session, now(), encode({"code": code})))

    def operation_started_at(self, operation):
        with self.transaction() as db:
            row = db.execute("SELECT started_at FROM operations WHERE id=?", (operation,)).fetchone()
            return row["started_at"] if row else None

    def finish(self, operation, status, duration_ms, result):
        with self.transaction() as db:
            db.execute("UPDATE operations SET status=?,duration_ms=?,result=? WHERE id=?",
                       (status, duration_ms, encode(result), operation))

    def event(self, operation, owner, name, details, *, metadata: LogMetadata | None = None):
        render_receipt = metadata is not None and metadata.type == "desktop.history_rendered"
        with self.transaction(write=render_receipt) as db:
            if render_receipt:
                existing = db.execute(f"""SELECT ordinal FROM ({_RENDER_RECEIPTS})
                                          WHERE operation=? AND message_id=? ORDER BY ordinal LIMIT 1""",
                                      (operation, metadata.refs["message_id"])).fetchone()
                if existing:
                    return existing["ordinal"]
            ordinal = db.execute("INSERT INTO events(operation,owner,name,at,details) VALUES(?,?,?,?,?)",
                                 (operation, owner, name, now(), encode(details))).lastrowid
            if metadata is not None:
                db.execute("INSERT INTO event_log VALUES(?,?,?,?,?,?,?)",
                           (ordinal, metadata.emitter, metadata.kind, metadata.type, LEVELS[metadata.level],
                            encode(metadata.refs), encode(metadata.summary)))
                db.executemany("""INSERT INTO log_tags VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                                  label=excluded.label,description=excluded.description""",
                               [(tag.id, tag.label, tag.description, tag.owner) for tag in metadata.tags])
                db.executemany("INSERT INTO event_log_tags VALUES(?,?)",
                               [(ordinal, tag.id) for tag in metadata.tags])
            return ordinal

    def settle(self, operation, owner, call, detail, *, native_result=False):
        """按 operation、owner、call 保存 detail。native_result 补齐宿主预先登记的未知明细。"""
        with self.transaction() as db:
            values = (operation, owner, call, encode(detail))
            if native_result:
                db.execute("""INSERT INTO usage(operation,owner,call,details) VALUES(?,?,?,?)
                              ON CONFLICT(operation,owner,call) DO UPDATE SET details=excluded.details""", values)
            else:
                db.execute("INSERT OR IGNORE INTO usage(operation,owner,call,details) VALUES(?,?,?,?)", values)
            row = db.execute("SELECT details FROM usage WHERE operation=? AND owner=? AND call=?",
                             (operation, owner, call)).fetchone()
            return json.loads(row["details"])

    def record_model_call(self, operation, owner, call, model_call):
        with self.transaction() as db:
            db.execute("UPDATE usage SET details=json_set(details, '$.model_call', json(?)) "
                       "WHERE operation=? AND owner=? AND call=?", (encode(model_call), operation, owner, call))

    def photo_deliveries(self, photos):
        """只查当前页新照片所属的首次回复。同步模式下输入操作本身就是回复。"""
        ids = [message["operation"] for message in photos.values()]
        result = {}
        with self.transaction(snapshot=True) as db:
            rows = db.execute("""
                SELECT i.id, r.status, json_extract(u.details,'$.model_call.photo_delivery') AS delivery
                FROM json_each(?) p JOIN operations i ON i.id=p.value
                JOIN operations r ON r.id=coalesce(json_extract(i.result,'$.reply_operation_id'),i.id)
                                  AND r.session=i.session
                LEFT JOIN usage u ON u.operation=r.id AND u.owner='host'
                ORDER BY u.ordinal""", (encode(ids),))
            by_input = {message["operation"]: media for media, message in photos.items()}
            for row in rows:
                media = by_input[row["id"]]
                delivery = json.loads(row["delivery"]).get(media) if row["delivery"] else None
                if delivery:
                    result[media] = delivery
                elif row["status"] == "pending":
                    result.setdefault(media, {"status": "pending"})
        return result

    def has_operation(self, identifier):
        with self.transaction() as db:
            return db.execute("SELECT 1 FROM operations WHERE id=?", (identifier,)).fetchone() is not None

    def operation_page(self, *, before=None, limit=OPERATION_PAGE_SIZE, session_id=None, status=None,
                       started_from=None, started_to=None, summary=False):
        with self.transaction(snapshot=summary) as db:
            position = None
            if before is not None:
                anchor = db.execute("SELECT rowid FROM operations WHERE id=?", (before,)).fetchone()
                if anchor is None:
                    raise LookupError("操作游标不存在")
                position = anchor["rowid"]
            where, values = predicate([("rowid<?", position), ("session=?", session_id), ("status=?", status),
                                       ("started_at>=?", started_from), ("started_at<?", started_to)])
            columns = "id,source,path,session,started_at,status,duration_ms" if summary else "*"
            rows = db.execute(f"SELECT {columns} FROM operations{where} ORDER BY rowid DESC LIMIT ?",
                              (*values, limit + 1)).fetchall()
            cursor = page_cursor(rows, limit, "id")
            if summary and rows:
                page = rows[:limit]
                marks = ",".join("?" for row in page)
                costs = {}
                for call in db.execute(f"""SELECT operation,json_extract(details,'$.cost_usd') AS cost_usd,
                                        json_extract(details,'$.reported') AS reported FROM usage
                                        WHERE operation IN ({marks}) ORDER BY ordinal""", [row["id"] for row in page]):
                    costs.setdefault(call["operation"], []).append(call)
                names = dict(db.execute(f"SELECT id,name FROM companions WHERE id IN ({marks})",
                                        [row["session"] for row in page]))
                items = [{**dict(row), "session_name": names.get(row["session"]), "cost": cost_summary(costs.get(row["id"], []))}
                         for row in page]
            else:
                items = [self._operation_record(db, row) for row in rows[:limit]]
            return {"items": items, "next_cursor": cursor}

    def operation(self, operation, session=None):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM operations WHERE id=? AND (? IS NULL OR session=?)",
                             (operation, session, session)).fetchone()
            if row is None:
                return None
            entry = self._operation_record(db, row, include_usage=True)
            entry["events"] = [decode_event(item)
                               for item in db.execute("SELECT * FROM events WHERE operation=? ORDER BY ordinal",
                                                      (operation,))]
            return entry

    def _operation_record(self, db, row, *, include_usage=False):
        entry = dict(row)
        entry["result"] = json.loads(row["result"]) if row["result"] else None
        usage = [decode_usage(item)
                 for item in db.execute("SELECT * FROM usage WHERE operation=? ORDER BY ordinal", (row["id"],))]
        totals = summarize_usage(usage)
        entry["totals"] = {**vars(totals), "total_tokens": totals.total_tokens}
        if include_usage:
            entry["usage"] = usage
        return entry

    def operation_summary(self, operation):
        with self.transaction() as db:
            db.execute("BEGIN")
            row = db.execute("""SELECT id,source,path,session,started_at,status,duration_ms,
                                json_extract(result,'$.code') AS error_code,
                                json_extract(result,'$.published_count') AS published_count FROM operations WHERE id=?""",
                             (operation,)).fetchone()
            return self._operation_summary(db, row) if row else None

    def _operation_summary(self, db, row):
        columns = "json_extract(details,'$.cost_usd') AS cost_usd,json_extract(details,'$.reported') AS reported"
        columns += """,owner,call AS call_id,json_extract(details,'$.kind') AS kind,
                          json_extract(details,'$.input_tokens') AS input_tokens,
                          json_extract(details,'$.output_tokens') AS output_tokens,
                          json_extract(details,'$.model_call.model') AS model"""
        calls = [dict(call) for call in db.execute(f"SELECT {columns} FROM usage WHERE operation=? ORDER BY ordinal",
                                                   (row["id"],))]
        session = (db.execute("SELECT name FROM companions WHERE id=?", (row["session"],)).fetchone()
                   if row["session"] else None)
        entry = {key: row[key] for key in ("id", "source", "path", "session", "started_at", "status", "duration_ms")}
        entry.update(session_name=session["name"] if session else None, cost=cost_summary(calls))
        code = row["error_code"]
        entry["error_code"] = code if isinstance(code, str) and fullmatch(r"[a-z][a-z0-9_.-]{0,79}", code) else None
        entry["calls"] = calls
        message = db.execute("""SELECT id FROM messages WHERE operation=? AND role='assistant'
                                ORDER BY ordinal DESC LIMIT 1""", (row["id"],)).fetchone()
        milestones = {item["type"] for item in db.execute("""SELECT DISTINCT m.type FROM events e
                          JOIN event_log m ON m.ordinal=e.ordinal WHERE e.operation=? AND
                          (m.kind='publication' OR m.type IN ('desktop.history_rendered',
                             'host.transport.http_response','host.model.output'))""",
                         (row["id"],))}
        entry["model_returned"] = "host.model.output" in milestones
        entry["publication"] = {"committed": bool(message) or any(item.startswith("host.publication.") for item in milestones),
                                "message_id": message["id"] if message and session else None,
                                "rendered": "desktop.history_rendered" in milestones,
                                "response_recorded": "host.transport.http_response" in milestones}
        if row["path"] == "interactive_reply":
            entry["publication"]["published_count"] = row["published_count"] or 0
        entry["tool_count"] = db.execute("SELECT count(*) FROM tool_calls WHERE operation=?", (row["id"],)).fetchone()[0]
        return entry

    def usage_page(self, *, session_id=None, model=None, owner=None, started_from=None, started_to=None,
                   before=None, limit=OPERATION_PAGE_SIZE, include_summary=True):
        where, values = predicate([
            ("o.session=?", session_id), ("json_extract(u.details, '$.model_call.model')=?", model),
            ("u.owner=?", owner), ("o.started_at>=?", started_from), ("o.started_at<?", started_to),
        ])
        source = "FROM usage u JOIN operations o ON u.operation=o.id" + where
        with self.transaction() as db:
            # 报表总额按逐调用十进制金额计算，独立于游标并使用同一快照。
            db.execute("BEGIN")
            summary = None
            if include_summary:
                known, unknown, count = Decimal(0), 0, 0
                for row in db.execute(f"SELECT json_extract(u.details, '$.cost_usd') AS cost {source}", values):
                    count += 1
                    if row["cost"] is None:
                        unknown += 1
                    else:
                        known += Decimal(row["cost"])
                summary = {"call_count": count, "known_cost_usd": str(known), "unknown_cost_calls": unknown}
            if before is not None:
                source += (" AND " if where else " WHERE ") + "u.ordinal<?"
                values = (*values, before)
            rows = db.execute(f"SELECT u.*,o.session,o.started_at {source} ORDER BY u.ordinal DESC LIMIT ?",
                              (*values, limit + 1)).fetchall()
        items = []
        for row in rows[:limit]:
            detail = decode_usage(row)
            items.append({**detail, "operation_id": row["operation"], "session_id": row["session"],
                          "started_at": row["started_at"], "model": detail.get("model_call", {}).get("model"),
                          "cost_source": ("unknown" if detail["cost_usd"] is None else
                                          "provider_reported" if detail["reported"] else "estimated")})
        return {"items": items, "summary": summary,
                "next_cursor": page_cursor(rows, limit, "ordinal")}

    def read_call(self, operation, owner, call, *, session=None):
        with self.transaction(snapshot=True) as db:
            row = db.execute("""SELECT u.* FROM usage u JOIN operations o ON o.id=u.operation
                                WHERE u.operation=? AND u.owner=? AND u.call=?
                                AND (? IS NULL OR o.session=?)""", (operation, owner, call, session, session)).fetchone()
            if row is None:
                return None
            usage = decode_usage(row)
            model = usage.get("model_call", {})
            result = {"operation_id": operation, "owner": owner, "call_id": call, "usage": usage,
                      "model": model.get("model"), "base_url": model.get("base_url"),
                      "requests": model.get("requests", []), "limits": usage.get("limits"),
                      "input": None, "output": None, "step": None, "tools": None,
                      "reasoning": None, "finish_reason": None, "step_decision": None}
            for event in db.execute("""SELECT name,details FROM events WHERE operation=? AND owner=?
                                       AND name IN ('model_input','model_output','model_step_finished')
                                       AND json_extract(details,'$.call_id')=? ORDER BY ordinal""",
                                    (operation, owner, call)):
                details = json.loads(event["details"])
                if event["name"] == "model_input":
                    result.update(input=details["messages"], step=details.get("step"), tools=details.get("tools"),
                                  history_ranges=details.get("history_ranges"))
                elif event["name"] == "model_output":
                    result.update(output=details["messages"], reasoning=details.get("reasoning"),
                                  finish_reason=details.get("finish_reason"))
                else:
                    result["step_decision"] = {"decision": details["decision"], "reason": details.get("reason")}
            result["published_messages"] = [row[0] for row in db.execute("""
                SELECT json_extract(details,'$.message_id') FROM events WHERE operation=? AND owner='host'
                AND name='message_published' AND json_extract(details,'$.role')='assistant'
                AND json_extract(details,'$.call_id')=? ORDER BY ordinal""", (operation, call))] if owner == "host" else []
            result["tool_executions"] = [
                dict(tool) for tool in db.execute("""
                    SELECT id,tool_call_id,tool,status,duration_ms,
                           json_extract(result,'$.summary') AS receipt_summary,json_extract(error,'$.code') AS error_code
                    FROM tool_calls WHERE operation=? AND model_call_id=? ORDER BY ordinal""", (operation, call))]
            return result

    def event_page(self, *, operation_id=None, session_id=None, after_ordinal=0, limit=OPERATION_PAGE_SIZE):
        where, values = predicate([("e.operation=?", operation_id), ("o.session=?", session_id),
                                   ("e.ordinal>?", after_ordinal)])
        with self.transaction() as db:
            rows = db.execute(f"""SELECT e.ordinal,e.operation,e.owner,e.name,e.at,o.session AS session_id,
                                  CASE WHEN e.name IN ('model_input','model_output')
                                  THEN json_remove(e.details,'$.messages','$.reasoning') ELSE e.details END AS details
                                  FROM events e JOIN operations o ON o.id=e.operation{where}
                                  ORDER BY e.ordinal LIMIT ?""",
                              (*values, limit + 1)).fetchall()
        items = [decode_event(row) for row in rows[:limit]]
        return {"items": items, "has_more": len(rows) > limit,
                "next_ordinal": items[-1]["ordinal"] if items else after_ordinal}

    def log_page(self, *, operation_id=None, session_id=None, after_ordinal=0, limit=OPERATION_PAGE_SIZE,
                 kind=None, type=None, emitter=None, owner=None, level=None, min_level=None, tag=(),
                 at_from=None, at_to=None):
        where, values = predicate([
            ("e.operation=?", operation_id), ("o.session=?", session_id), ("e.ordinal>?", after_ordinal),
            ("m.kind=?", kind), ("m.type=?", type), ("m.emitter=?", emitter),
            ("e.owner=?", owner), ("m.level=?", LEVELS.get(level)), ("m.level>=?", LEVELS.get(min_level)),
            ("e.at>=?", at_from), ("e.at<?", at_to),
            *(("EXISTS(SELECT 1 FROM event_log_tags t WHERE t.ordinal=e.ordinal AND t.tag=?)", key)
              for key in dict.fromkeys(tag)),
        ])
        with self.transaction() as db:
            rows = db.execute(f"""SELECT {_LOG_FIELDS},m.summary AS details
                                  {_LOG_JOIN}{where} ORDER BY e.ordinal LIMIT ?""",
                              (*values, limit + 1)).fetchall()
        items = [decode_log(row) for row in rows[:limit]]
        return {"items": items, "has_more": len(rows) > limit,
                "next_ordinal": items[-1]["ordinal"] if items else after_ordinal}

    def read_log(self, ordinal, *, operation_id=None, session_id=None):
        where, values = predicate([("e.ordinal=?", ordinal), ("e.operation=?", operation_id), ("o.session=?", session_id)])
        with self.transaction() as db:
            row = db.execute(f"SELECT {_LOG_FIELDS},e.details {_LOG_JOIN}{where}", values).fetchone()
        return decode_log(row) if row else None

    def list_log_tags(self, *, operation_id=None, session_id=None):
        where, values = predicate([("e.operation=?", operation_id), ("o.session=?", session_id)])
        with self.transaction() as db:
            rows = db.execute(f"""SELECT DISTINCT d.* FROM log_tags d JOIN event_log_tags t ON t.tag=d.id
                                  JOIN events e ON e.ordinal=t.ordinal JOIN operations o ON o.id=e.operation
                                  {where} ORDER BY d.id""", values).fetchall()
        return [dict(row) for row in rows]

    def operation_state(self, operation):
        with self.transaction() as db:
            row = db.execute("""SELECT id AS operation_id,session AS session_id,status,result,
                                (SELECT max(ordinal) FROM events WHERE operation=o.id) AS latest_ordinal
                                FROM operations o WHERE id=?""", (operation,)).fetchone()
            if row is None:
                return None
            return {**dict(row), "result": json.loads(row["result"]) if row["result"] else None}

    def tool_request(self, operation, model_call_id, tool_call_id, owner, tool, arguments):
        call = uuid4().hex
        with self.transaction() as db:
            db.execute("""INSERT INTO tool_calls(id,operation,model_call_id,tool_call_id,owner,tool,arguments,status)
                          VALUES(?,?,?,?,?,?,?,'requested')""",
                       (call, operation, model_call_id, tool_call_id, owner, tool, encode(arguments)))
        return call

    def tool_transition(self, call, status, *, duration_ms=None, result=None, error=None):
        with self.transaction() as db:
            db.execute("UPDATE tool_calls SET status=?,duration_ms=?,result=?,error=? WHERE id=?",
                       (status, duration_ms, encode(result), encode(error), call))

    def tool_page(self, *, operation_id=None, session_id=None, before=None, limit=OPERATION_PAGE_SIZE):
        if operation_id is None and session_id is None:
            raise ValueError("必须指定操作或会话")
        where, values = predicate([("t.operation=?", operation_id), ("o.session=?", session_id),
                                   ("t.ordinal<?", before)])
        with self.transaction() as db:
            rows = db.execute(f"""SELECT t.*,o.session AS session_id FROM tool_calls t
                                  JOIN operations o ON o.id=t.operation{where}
                                  ORDER BY t.ordinal DESC LIMIT ?""", (*values, limit + 1)).fetchall()
        items = []
        for row in rows[:limit]:
            entry = dict(row)
            entry["operation_id"] = entry.pop("operation")
            for key in ("arguments", "result", "error"):
                entry[key] = json.loads(row[key]) if row[key] is not None else None
            items.append(entry)
        return {"items": items, "next_cursor": page_cursor(rows, limit, "ordinal")}

    def plugin_rows(self):
        with self.transaction() as db:
            return [dict(row) for row in db.execute("SELECT * FROM plugins ORDER BY id")]

    def plugin_state(self, identifier, desired, previous, enabled, failure=None):
        with self.transaction() as db:
            db.execute("INSERT OR REPLACE INTO plugins(id,desired,previous,enabled,failure) VALUES(?,?,?,?,?)",
                       (identifier, desired, previous, enabled, failure))

    def plugin_sources(self):
        with self.transaction() as db:
            return {row["slot"]: dict(row) for row in db.execute("SELECT * FROM plugin_sources")}

    def register_packages(self, states, sources):
        with self.transaction(write=True) as db:
            db.executemany("INSERT OR REPLACE INTO plugins(id,desired,previous,enabled) VALUES(?,?,?,?)", states)
            db.executemany("INSERT INTO plugin_sources(slot,owner,operation,origin,sha256,tree_digest,min_app,max_app)"
                           " VALUES(?,?,?,?,?,?,?,?)", sources)

    def forget_package(self, slot):
        with self.transaction() as db:
            db.execute("DELETE FROM plugin_sources WHERE slot=?", (slot,))

    def private_get(self, owner, key):
        with self.transaction() as db:
            row = db.execute("SELECT value FROM plugin_data WHERE owner=? AND key=?", (owner, key)).fetchone()
            return json.loads(row["value"]) if row else None

    def private_set(self, owner, key, value):
        with self.transaction() as db:
            db.execute("INSERT OR REPLACE INTO plugin_data(owner,key,value) VALUES(?,?,?)",
                       (owner, key, encode(value)))

    def private_compare_set(self, owner, key, expected, value):
        with self.transaction(write=True) as db:
            row = db.execute("SELECT value FROM plugin_data WHERE owner=? AND key=?", (owner, key)).fetchone()
            current = json.loads(row["value"]) if row else None
            if encode(current) != encode(expected):
                return False
            db.execute("INSERT OR REPLACE INTO plugin_data(owner,key,value) VALUES(?,?,?)",
                       (owner, key, encode(value)))
            return True
