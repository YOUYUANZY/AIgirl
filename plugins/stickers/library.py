"""本地表情图库。原图与元数据同事务保存，面向伴侣的读取先筛知情范围。"""

from contextlib import contextmanager, closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tomllib import load
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
import json
import sqlite3
from urllib.parse import quote
from uuid import uuid4

from PIL import Image, UnidentifiedImageError
from harness_host.sdk import PluginError

SCHEMA = """
CREATE TABLE IF NOT EXISTS pictures(id TEXT PRIMARY KEY, name TEXT, description TEXT DEFAULT '', tags TEXT DEFAULT '[]',
    audience TEXT DEFAULT '[]', favorite INTEGER DEFAULT 0, requires_lore INTEGER DEFAULT 0,
    original BLOB, mime TEXT, thumbnail BLOB, thumb_mime TEXT);
CREATE TABLE IF NOT EXISTS lore(id TEXT PRIMARY KEY, name TEXT, meaning TEXT, aliases TEXT, example TEXT,
    avoid TEXT, audience TEXT, origin TEXT, source_message TEXT);
CREATE TABLE IF NOT EXISTS links(picture TEXT REFERENCES pictures ON DELETE CASCADE, lore TEXT REFERENCES lore ON DELETE CASCADE,
    reading TEXT, PRIMARY KEY(picture,lore));
CREATE TABLE IF NOT EXISTS picture_categories(picture TEXT PRIMARY KEY REFERENCES pictures ON DELETE CASCADE, category TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS preferences(session TEXT PRIMARY KEY, enabled INTEGER);
CREATE TABLE IF NOT EXISTS selection_preferences(session TEXT PRIMARY KEY, options TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS uses(session TEXT, picture TEXT REFERENCES pictures ON DELETE CASCADE, ordinal INTEGER DEFAULT 0,
    less INTEGER DEFAULT 0, PRIMARY KEY(session,picture));
CREATE TABLE IF NOT EXISTS feedback(session TEXT, message TEXT, picture TEXT, reason TEXT, PRIMARY KEY(session,message,picture));
"""
FIELDS = "id,name,description,tags,audience,favorite,requires_lore"
FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}
STICKER_EDGE = 224
CATEGORY_TAGS = {
    "开心": {"开心", "高兴"},
    "难过": {"难过", "伤心"},
    "生气": {"生气", "愤怒"},
    "惊讶": {"惊讶", "吃惊"},
    "喜欢": {"喜欢", "喜爱"},
    "无语": {"无语"},
}
CATEGORIES = [*CATEGORY_TAGS, "其他"]


def category_from_tags(tags):
    matches = [name for name, aliases in CATEGORY_TAGS.items() if aliases.intersection(tags)]
    return matches[0] if len(matches) == 1 else "其他"


def save_category(db, key, category):
    if category is None:
        db.execute("DELETE FROM picture_categories WHERE picture=?", (key,))
    elif category in CATEGORIES:
        db.execute("INSERT OR REPLACE INTO picture_categories VALUES(?,?)", (key, category))
    else:
        raise invalid("请选择图库中的基础分类")


def invalid(detail):
    return PluginError("invalid_sticker", detail, 422)


@contextmanager
def database(ctx, *, write=False):
    path = ctx.paths.data_dir / "stickers.sqlite3"
    if not write and not path.exists():
        yield None
        return
    # Keep Windows device/UNC prefixes in the filename; a URI authority would change their meaning.
    source = path if write else "file:" + quote(str(path), safe="/:") + "?mode=ro"
    with closing(sqlite3.connect(source, uri=not write, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        if write:
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
        else:
            db.execute("BEGIN")
        with db:
            yield db


def words(value):
    if (
        not isinstance(value, list)
        or len(value) > 100
        or any(not isinstance(x, str) or len(x) > 100 for x in value)
    ):
        raise invalid("标签、别称或范围格式无效")
    return list(dict.fromkeys(x.strip() for x in value if x.strip()))


def field(args, key, limit=1200):
    value = args.get(key, "")
    if not isinstance(value, str) or len(value) > limit:
        raise invalid("文字过长或格式无效")
    return value.strip()


def picture(db, key):
    row = db.execute(f"SELECT {FIELDS} FROM pictures WHERE id=?", (key,)).fetchone() if db else None
    if row is None:
        raise PluginError("image_missing", "表情已移除", 404)
    return dict(row)


def gif_repeat_count(im):
    loop = im.info.get("loop")
    # Animated PNG and WebP store total plays. GIF stores repeats after the first play.
    if im.format in {"PNG", "WEBP"} and loop:
        return loop - 1 if loop > 1 else None
    return loop


def make_thumbnail(im):
    loop = gif_repeat_count(im)
    frames, durations = [], []
    for n in range(121):
        try:
            im.seek(n)
        except EOFError:
            break
        if n == 120 or (n + 1) * im.width * im.height > 40_000_000:
            raise invalid("动画超过 120 帧或总像素过大")
        frame = im.convert("RGBA")
        frame.thumbnail((STICKER_EDGE, STICKER_EDGE))
        frames.append(frame)
        durations.append(max(20, min(60000, int(im.info.get("duration", 100)))))
    out = BytesIO()
    if len(frames) > 1:
        frames[0].save(
            out,
            "GIF",
            save_all=True,
            append_images=frames[1:],
            duration=durations,
            loop=loop,
            disposal=2,
        )
        thumb_mime = "image/gif"
    else:
        frames[0].save(out, "PNG")
        thumb_mime = "image/png"
    return out.getvalue(), thumb_mime


def import_file(ctx, filename, data):
    if not data or len(data) > 8 * 1024 * 1024:
        raise invalid("图片为空或超过 8 MiB")
    key = sha256(data).hexdigest()
    with database(ctx) as db:
        if db and db.execute("SELECT 1 FROM pictures WHERE id=?", (key,)).fetchone():
            return {"id": key, "duplicate": True}
    try:
        with Image.open(BytesIO(data)) as im:
            mime = FORMATS.get(im.format)
            if not mime or im.width * im.height > 16_000_000:
                raise invalid("支持 PNG、JPEG、WebP、GIF，单帧最多 1600 万像素")
            preview, thumb_mime = make_thumbnail(im)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, SyntaxError) as error:
        raise invalid("无法解码图片") from error
    with database(ctx, write=True) as db:
        result = db.execute(
            """INSERT OR IGNORE INTO pictures(id,name,original,mime,thumbnail,thumb_mime,audience)
            VALUES(?,?,?,?,?,?,'{"excluded":[]}')""",
            (key, Path(filename).stem[:160] or "表情", data, mime, preview, thumb_mime),
        )
        return {"id": key, "duplicate": not bool(result.rowcount)}


def thumbnail(ctx, key):
    with database(ctx) as db:
        picture(db, key)
        return tuple(db.execute("SELECT thumbnail,thumb_mime FROM pictures WHERE id=?", (key,)).fetchone())


def resolve(ctx, key, lore=None):
    with database(ctx) as db:
        item = picture(db, key)
        if lore and not db.execute("SELECT 1 FROM links WHERE picture=? AND lore=?", (key, lore)).fetchone():
            raise invalid("这张图关联的梗已变更，请重新选择")
        return publication_part(ctx, db, key, item)


def publication_part(ctx, db, key, item):
    data, mime = db.execute("SELECT original,mime FROM pictures WHERE id=?", (key,)).fetchone()
    with Image.open(BytesIO(data)) as original:
        if max(original.size) > STICKER_EDGE:
            data, mime = db.execute("SELECT thumbnail,thumb_mime FROM pictures WHERE id=?", (key,)).fetchone()
            if mime == "image/gif":
                with Image.open(BytesIO(data)) as cached:
                    if cached.info.get("loop") != gif_repeat_count(original):
                        # Old cached GIFs used the source format's unconverted loop field.
                        data, mime = make_thumbnail(original)
    return ctx.media_from_bytes("image", item["description"] or "表情图片", mime, data)


def allowed(scope, session):
    audience = json.loads(scope)
    return "*" in audience or session in audience


def can_send_image(scope, session):
    if isinstance(scope, list):
        # Older libraries used an empty default or an explicit allowlist.
        return not scope or "*" in scope or session in scope
    return "*" not in scope["excluded"] and session not in scope["excluded"]


def image_scope_edit(args):
    if "excluded" in args:
        if "audience" in args:
            raise invalid("请只指定一种图片发送范围")
        return json.dumps({"excluded": words(args["excluded"])})
    if "audience" in args:
        return json.dumps(words(args["audience"]))
    return None


def known_lore(row, session):
    item = dict(row)
    item["aliases"] = json.loads(item["aliases"])
    item["audience"] = json.loads(item["audience"])
    if item["origin"] != session:
        item.pop("source_message", None)
        item.pop("origin", None)
    return item


def readings(db, key, session):
    rows = db.execute(
        "SELECT lore.*,links.reading FROM links JOIN lore ON lore.id=links.lore WHERE picture=? ORDER BY lore.name",
        (key,),
    )
    return [known_lore(row, session) for row in rows if allowed(row["audience"], session)]


def explanation(item):
    return "；".join(
        filter(
            None,
            [
                item["name"] + "：" + item["meaning"],
                "、".join(item["aliases"]),
                item["reading"],
                item["example"],
                "容易用错：" + item["avoid"] if item["avoid"] else "",
            ],
        )
    )


def describe(ctx, key, lore=None):
    with database(ctx) as db:
        if not db:
            return ""
        visible = readings(db, key, ctx.session_id)
    if lore:
        visible = [item for item in visible if item["id"] == lore]
    return (
        (("本次指的梗：" if lore else "可能的用法：") + " / ".join(map(explanation, visible)))
        if visible
        else ""
    )


def picture_items(db, session, *, categories=False):
    items = []
    overrides = {}
    if categories and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='picture_categories'").fetchone():
        overrides = dict(db.execute("SELECT picture,category FROM picture_categories"))
    usage = {key: (ordinal, less) for key, ordinal, less in db.execute(
        "SELECT picture,ordinal,less FROM uses WHERE session=?", (session,))}
    links = {}
    for row in db.execute("SELECT links.picture,lore.*,links.reading FROM links JOIN lore ON lore.id=links.lore ORDER BY lore.name"):
        if allowed(row["audience"], session):
            lore = known_lore(row, session)
            links.setdefault(lore.pop("picture"), []).append(lore)
    for row in db.execute(f"SELECT {FIELDS} FROM pictures ORDER BY rowid DESC"):
        item = dict(row)
        item["tags"] = json.loads(item["tags"])
        if categories:
            item["manual_category"] = overrides.get(item["id"])
            item["category"] = item["manual_category"] or category_from_tags(item["tags"])
        item["audience"] = json.loads(item["audience"])
        item["lores"] = links.get(item["id"], [])
        item["recent"], item["less"] = usage.get(item["id"], (0, 0))
        items.append(item)
    return items


Positive = Annotated[int, Field(strict=True, gt=0)]


class SelectionOptions(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    count: Positive
    order: tuple[Literal["less", "match", "rotation"], ...]
    word_weight: Positive
    pair_weight: Positive
    vision: Literal["auto", "text"]

    @field_validator("order")
    @classmethod
    def all_priorities(cls, order):
        if len(order) != 3 or set(order) != {"less", "match", "rotation"}:
            raise ValueError("请各选择一次少发反馈、文字相关度和轮换")
        return order


with Path(__file__).with_name("config.toml").open("rb") as config_file:
    DEFAULT_SELECTION = SelectionOptions.model_validate(load(config_file)["selection"])


def selection_options(db, session):
    if db and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='selection_preferences'").fetchone():
        row = db.execute("SELECT options FROM selection_preferences WHERE session=?", (session,)).fetchone()
        if row:
            return SelectionOptions.model_validate_json(row[0])
    return DEFAULT_SELECTION


def enabled(db, session):
    row = db.execute("SELECT enabled FROM preferences WHERE session=?", (session,)).fetchone()
    return bool(row[0]) if row else True


def catalog(ctx):
    session = ctx.session_id
    with database(ctx) as db:
        settings = {"selection": selection_options(db, session).model_dump(), "selection_defaults": DEFAULT_SELECTION.model_dump()}
        if not db:
            return {"items": [], "lores": [], "enabled": True, "categories": CATEGORIES, **settings}
        items = picture_items(db, session, categories=True)
        lores = [
            known_lore(row, session)
            for row in db.execute("SELECT * FROM lore ORDER BY name")
            if allowed(row["audience"], session)
        ]
        return {"items": items, "lores": lores, "enabled": enabled(db, session), "categories": CATEGORIES, **settings}


def rank(query, text, options):
    query, text = query.casefold().strip(), text.casefold()
    return (sum(options.word_weight for term in query.split() if term in text)
            + sum(options.pair_weight for i in range(len(query) - 1) if query[i:i + 2] in text))


def candidates(ctx, query, tags):
    with database(ctx) as db:
        if not db or not enabled(db, ctx.session_id):
            return [], False, False
        options = selection_options(db, ctx.session_id)
        items = picture_items(db, ctx.session_id)
    vision = ctx.turn.vision if ctx.turn else None
    show_images = bool(vision and vision.mode != "text" and options.vision == "auto")
    required_tags = set(tags)
    browse = not query.strip()
    matched, other = [], []
    for item in items:
        if (not can_send_image(item["audience"], ctx.session_id) or not required_tags.issubset(item["tags"])
                or (item["requires_lore"] and not item["lores"])):
            continue
        details = [explanation(lore) for lore in item["lores"]]
        score = rank(query, " ".join([item["name"], item["description"], *item["tags"], *details]), options)
        factors = {"less": item["less"], "match": -score, "rotation": (bool(item["recent"]), item["recent"])}
        key = (*[factors[name] for name in options.order], item["id"])
        if score or browse:
            matched.append((key, item))
        elif show_images:
            other.append((key, item))
    fallback = not matched and bool(other)
    pool = other if fallback else matched
    pool.sort(key=lambda pair: pair[0])
    return [item for _, item in pool[:options.count]], show_images, fallback


def candidate_asset(ctx, key, tags, *, preview):
    with database(ctx) as db:
        if not db or not enabled(db, ctx.session_id):
            return None
        row = db.execute(f"SELECT {FIELDS} FROM pictures WHERE id=?", (key,)).fetchone()
        if (not row or not can_send_image(json.loads(row["audience"]), ctx.session_id)
                or not set(tags).issubset(json.loads(row["tags"]))
                or (row["requires_lore"] and not readings(db, key, ctx.session_id))):
            return None
        if preview:
            if selection_options(db, ctx.session_id).vision == "text":
                return None
            return db.execute("SELECT thumbnail FROM pictures WHERE id=?", (key,)).fetchone()[0]
        part = publication_part(ctx, db, key, row)
        part.payload["image_ref"] = {"owner": "stickers", "id": key}
        return part


def update(ctx, args):
    action = args.get("action")
    session = ctx.session_id
    with database(ctx, write=True) as db:
        if action == "selection":
            if not session:
                raise invalid("请选择要设置的伴侣")
            try:
                options = SelectionOptions.model_validate(args.get("selection"))
            except ValidationError:
                raise invalid("请使用正整数、有效的看图方式，并将三个排序依据各选择一次") from None
            db.execute("INSERT OR REPLACE INTO selection_preferences(session,options) VALUES(?,?)",
                       (session, options.model_dump_json()))
        elif action == "enabled":
            db.execute(
                "INSERT OR REPLACE INTO preferences VALUES(?,?)", (session, int(args.get("value") is True))
            )
        elif action == "picture":
            key = args.get("id")
            current = picture(db, key)
            if "category" in args:
                save_category(db, key, args["category"])
            name = field(args, "name", 160) or current["name"]
            db.execute(
                "UPDATE pictures SET name=?,description=?,tags=?,audience=?,favorite=?,requires_lore=? WHERE id=?",
                (
                    name,
                    field(args, "description") if "description" in args else current["description"],
                    json.dumps(words(args["tags"])) if "tags" in args else current["tags"],
                    image_scope_edit(args) or current["audience"],
                    int(args["favorite"] is True) if "favorite" in args else current["favorite"],
                    int(args["requires_lore"] is True) if "requires_lore" in args else current["requires_lore"],
                    key,
                ),
            )
        elif action == "bulk":
            keys = words(args.get("ids", []))
            scope = image_scope_edit(args)
            for key in keys:
                item = picture(db, key)
                if "category" in args:
                    save_category(db, key, args["category"])
                tags = list(dict.fromkeys(json.loads(item["tags"]) + words(args.get("add", []))))
                remove = words(args.get("remove", []))
                db.execute(
                    "UPDATE pictures SET tags=? WHERE id=?",
                    (json.dumps([x for x in tags if x not in remove]), key),
                )
                if scope is not None:
                    db.execute(
                        "UPDATE pictures SET audience=? WHERE id=?", (scope, key)
                    )
        elif action == "rename_tag":
            old, new = field(args, "old", 100), field(args, "new", 100)
            if not old:
                raise invalid("请选择标签")
            for row in db.execute("SELECT id,tags FROM pictures").fetchall():
                tags = json.loads(row["tags"])
                if old in tags:
                    tags = list(dict.fromkeys(new if tag == old else tag for tag in tags if tag != old or new))
                    db.execute("UPDATE pictures SET tags=? WHERE id=?", (json.dumps(tags), row["id"]))
        elif action == "lore":
            key = args.get("id")
            picture(db, key)
            lid = args.get("lore") or uuid4().hex
            previous = db.execute("SELECT * FROM lore WHERE id=?", (lid,)).fetchone()
            if args.get("lore") and not previous:
                raise invalid("关联的梗不存在")
            if args.get("reuse"):
                if not previous or not allowed(previous["audience"], session):
                    raise invalid("请选择当前可用的梗")
            else:
                name, meaning = field(args, "name", 160), field(args, "meaning")
                if not name or not meaning:
                    raise invalid("请填写梗名和背景")
                scope = words(args.get("audience", [session]))
                if not scope:
                    raise invalid("请选择知情范围")
                origin = previous["origin"] if previous else session
                source = previous["source_message"] if previous else None
                if ctx.message_id and args.get("cite") and origin == session:
                    source = ctx.message_id
                db.execute(
                    """INSERT INTO lore VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,meaning=excluded.meaning,aliases=excluded.aliases,example=excluded.example,
                    avoid=excluded.avoid,audience=excluded.audience,source_message=excluded.source_message""",
                    (
                        lid,
                        name,
                        meaning,
                        json.dumps(words(args.get("aliases", []))),
                        field(args, "example"),
                        field(args, "avoid"),
                        json.dumps(scope),
                        origin,
                        source,
                    ),
                )
            db.execute("INSERT OR REPLACE INTO links VALUES(?,?,?)", (key, lid, field(args, "reading")))
        elif action == "unlink":
            db.execute("DELETE FROM links WHERE picture=? AND lore=?", (args.get("id"), args.get("lore")))
        elif action == "remove":
            db.execute("DELETE FROM pictures WHERE id=?", (args.get("id"),))
        else:
            raise invalid("未知图库操作")
    return {"saved": True}


def message_action(ctx, args):
    part = ctx.published_image(args.get("media"))
    action = args.get("action")
    key = sha256(part.payload["bytes"]).hexdigest()
    for message in ctx.history(ctx.message_id):
        for image in message["parts"]:
            ref = image.get("image_ref") or {}
            if image.get("media_id") == args.get("media") and ref.get("owner") == "stickers":
                with database(ctx) as db:
                    if db and db.execute("SELECT 1 FROM pictures WHERE id=?", (ref["id"],)).fetchone():
                        key = ref["id"]
                        if action == "collect":
                            return {"id": key, "duplicate": True}
    if action == "collect":
        result = import_file(ctx, part.content[:100] + ".png", part.payload["bytes"])
        if not result["duplicate"]:
            with database(ctx, write=True) as db:
                db.execute("UPDATE pictures SET description=? WHERE id=?", (part.content, result["id"]))
        return result
    if action in {"once", "less"}:
        with database(ctx, write=True) as db:
            db.execute(
                "INSERT OR REPLACE INTO feedback VALUES(?,?,?,?)", (ctx.session_id, ctx.message_id, key, action)
            )
            if action == "less":
                picture(db, key)
                db.execute(
                    """INSERT INTO uses(session,picture,less) VALUES(?,?,1)
                    ON CONFLICT(session,picture) DO UPDATE SET less=1""",
                    (ctx.session_id, key),
                )
        return {"saved": True}
    if action == "lore":
        return update(ctx, {"id": key, **args})
    raise invalid("未知消息操作")


def published(ctx, event):
    messages = ctx.history(event["message_id"])
    ids = [
        ref["id"]
        for message in messages
        for part in message["parts"]
        if (ref := part.get("image_ref")) and ref["owner"] == "stickers"
    ]
    if ids:
        with database(ctx, write=True) as db:
            for key in ids:
                db.execute(
                    """INSERT INTO uses(session,picture,ordinal) SELECT ?,id,? FROM pictures WHERE id=?
                    ON CONFLICT(session,picture) DO UPDATE SET ordinal=max(ordinal,excluded.ordinal)""",
                    (ctx.session_id, event["ordinal"], key),
                )
