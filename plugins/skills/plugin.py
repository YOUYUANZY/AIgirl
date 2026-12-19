"""在已有的回合材料和插件页协议间连接技能库。"""

from pathlib import Path

from pydantic import ValidationError

from harness_host.sdk import Context, MaterialSource, PluginError, Registrar
from .guides import Guide, Library, Record, Settings, Text, compose


class Save(Record):
    revision: int
    id: Text | None = None
    guide: Guide


class Target(Record):
    revision: int
    id: Text


class Choose(Target):
    previous: bool | None
    enabled: bool | None


def conflict():
    return PluginError("skills_conflict", "技能或启停选择已更新，请重新载入后再操作", 409)


def read(context: Context) -> Library:
    return Library.model_validate(context.get("library") or {})


class Skills:
    def __init__(self, settings: Settings):
        self.settings = settings

    def material(self, context: Context):
        tools = {item["tool_id"] for item in context.list_tools()}
        if not tools:
            return None
        active = read(context).active(self.settings, context.session_id)
        if len(compose(active)) > self.settings.max_enabled_chars:
            return None
        return compose([guide for guide in active if tools.issuperset(guide.tools)]) or None

    def page(self, context: Context):
        library = read(context)
        choices = library.choices.get(context.session_id, {})
        guides = []
        for key, guide in library.guides(self.settings).items():
            original = self.settings.builtin.get(key)
            guides.append({"id": key, **guide.model_dump(), "original": original.body if original else None,
                           "choice": choices.get(key)})
        return {
            "revision": library.revision, "session_id": context.session_id, "guides": guides,
            "limit": self.settings.max_enabled_chars, "global_chars": library.size(self.settings, None),
            "session_chars": library.size(self.settings, context.session_id),
        }

    def change(self, context: Context, request: Save | Target):
        original = context.get("library")
        library = Library.model_validate(original or {})
        if request.revision != library.revision:
            raise conflict()
        session = context.session_id
        before = library.size(self.settings, session)
        key = request.id
        if isinstance(request, Choose):
            if key not in library.guides(self.settings):
                raise PluginError("skill_missing", "技能已不存在，请重新载入", 409)
            if library.choices.get(session, {}).get(key) != request.previous:
                raise conflict()
            library.choose(session, key, request.enabled)
        elif isinstance(request, Save):
            key = library.save(self.settings, key, request.guide)
        else:
            library.delete(self.settings, key)
        size = library.size(self.settings, session)
        limit = self.settings.max_enabled_chars
        if size > limit and size >= before:
            raise PluginError("skills_over_limit", f"启用技能共 {size} 字，超过 {limit} 字上限，请缩短或关闭部分技能", 422)
        if not context.compare_set("library", original, library.model_dump()):
            raise conflict()
        return {"id": key, "revision": library.revision, "model_calls": 0}

    def command(self, schema):
        def handle(context: Context, arguments):
            try:
                request = schema.model_validate(arguments)
            except ValidationError as exc:
                raise PluginError("skills_invalid", "请检查技能名称、正文、工具和操作范围", 422) from exc
            return self.change(context, request)
        return handle


def activate(registry: Registrar):
    skills = Skills(Settings.read(Path(__file__).parent))
    registry.context("guides", skills.material, when={"preview": True},
                     source=MaterialSource("技能", position="before_history"))
    registry.page_data(skills.page)
    registry.command("save", "global", skills.command(Save))
    registry.command("delete", "global", skills.command(Target))
    registry.command("choose", "session", skills.command(Choose))
