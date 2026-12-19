"""表情包插件的页面、素材提供方和即时聊天工具。"""

import json
from functools import partial
from harness_host.sdk import ImageCandidate
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from . import library


class Query(BaseModel):
    query: str = Field("", max_length=240, description="要表达的意思或当前对白")
    tags: list[str] = Field(default_factory=list, max_length=12, description="需要同时具备的普通标签")


DESCRIPTION = "按意思或标签找本伴侣可用的表情，数量和排序由伴侣设置决定。可留空浏览。结合实际可见的图片、用法和对白挑选，合适时用 send_media 发送一张，否则继续聊天。"


def finder(ctx):
    def search(query="", tags=None):
        tags = tuple(tags or ())
        items, show_images, fallback = library.candidates(ctx, query, tags)
        details, parts = [], []
        for item in items:
            read = partial(library.candidate_asset, ctx, item["id"], tags)
            parts.append(ImageCandidate(item["id"], item["description"] or "表情图片",
                                        resolve=partial(read, preview=False),
                                        preview=partial(read, preview=True) if show_images else None))
            details.append(
                {
                    "name": item["name"],
                    "description": item["description"],
                    "tags": item["tags"],
                    "meanings": [library.explanation(lore) for lore in item["lores"]],
                }
            )
        if fallback:
            details[0]["selection_note"] = "文字零命中，以下为符合筛选条件的看图候选。"
        return json.dumps(details, ensure_ascii=False), parts

    return StructuredTool.from_function(
        search,
        name="search",
        description=DESCRIPTION,
        args_schema=Query,
        response_format="content_and_artifact",
        handle_validation_error=True,
    )


def available(ctx):
    if ctx.mode != "interactive_tool_selection":
        return False
    with library.database(ctx) as db:
        if not db:
            return False
        pref = db.execute("SELECT enabled FROM preferences WHERE session=?", (ctx.session_id,)).fetchone()
        if pref and not pref[0]:
            return False
        rows = db.execute("""SELECT audience FROM pictures p WHERE NOT requires_lore OR EXISTS (
                           SELECT 1 FROM links JOIN lore ON lore.id=links.lore, json_each(lore.audience) AS member
                           WHERE links.picture=p.id AND member.value IN ('*',?))""", (ctx.session_id,))
        return any(library.can_send_image(json.loads(row["audience"]), ctx.session_id) for row in rows)


def activate(registry):
    registry.image_library(
        resolve=library.resolve,
        describe=library.describe,
        thumbnail=library.thumbnail,
        import_file=library.import_file,
    )
    registry.page_data(library.catalog)
    registry.command("edit", "session", library.update)
    registry.command("manage", "global", library.update)
    registry.command("message", "message", library.message_action)
    registry.on("message_published", library.published)
    registry.tool(
        "search",
        finder,
        description=DESCRIPTION,
        title="找表情",
        args_schema=Query,
        interactive=True,
        produces_media=True,
        definition_mode="declared",
        available=available,
        requires_tools={"interactive": ["send_media"]},
    )
