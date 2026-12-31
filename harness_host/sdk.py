"""插件 API v2。外部插件通过这里声明扩展和使用宿主上下文。"""

from contextvars import ContextVar
from datetime import datetime
from dataclasses import dataclass, field
from functools import cached_property
import json
from pathlib import Path
import re
from types import MappingProxyType
from typing import TYPE_CHECKING, Annotated, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field
from uuid import UUID, uuid4
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator
from referencing import Registry

from harness import PartDraft

from .errors import HostError as PluginError
from .plugin_workers import PythonWorker
from .turn_facts import FactDependency, FactRead, FactSource, available_sources, describe, public_schema
from .logs import LEVELS, LogMetadata, LogTag, summarize, validate_plugin_details
from .model_requests import record_model_request as record_model_request
from .queries import HISTORY_PAGE_SIZE, HistoryQuery, HistorySearch, utc_bound, LogQuery, LogScope, OperationQuery, ToolQuery, UsageQuery


if TYPE_CHECKING:
    from .plugin_storage import PluginStorage


HOST_API_VERSION = 2
OPERATION_READ = "operation_read"
_proposal = ContextVar("turn_proposal", default=None)
_dispatch = ContextVar("plugin_tool_dispatch", default=None)
CAPABILITIES = frozenset({"tool", "page", "action", "event", "history", "plugin_storage", "python_worker",
                          "session_job", "event_turn", "tool_subturn", "dispatch_input", "model_use_status",
                          "media", "usage", "role", "model", "context", "transform", OPERATION_READ,
                          "command", "placement", "draft", "draft_insert", "tool_view", "tool_calls", "turn_preview",
                          "cancellation", "structured_logs", "operation_view", "model_use",
                          "model_config", "model_connection_catalog", "turn_policy", "material_sources", "material_projection", "page_data",
                          "page_download", "page_state", "interactive_reply", "transcription", "turn_policy_state", "context_window", "history_search",
                          "fact_source", "turn_facts", "window_projection", "tool_catalog", "tool_config", "tool_definitions", "message_quote", "image_library", "candidate_images"})
IDENTIFIER = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*\Z")
_PLACEMENT_SCOPES = MappingProxyType({
    "composer.actions": "session",
    "message.actions": "message",
    "session.panel": "session",
    "settings.entries": "global",
})
PLACEMENTS = frozenset(_PLACEMENT_SCOPES)
HOST_EVENTS = frozenset({"reply_published", "message_published", "operation_finished", "session_deleted"})
TRANSFORM_STAGES = frozenset({"before_store", "display", "speech"})
MATERIAL_POSITIONS = frozenset({"before_history", "before_current_input"})
GENERATION_FIELDS = frozenset({"temperature", "top_p", "frequency_penalty", "presence_penalty", "max_output_tokens"})
MEDIA_TYPES = {"image": frozenset({"image/png", "image/jpeg", "image/webp", "image/gif"}),
               "audio": frozenset({"audio/wav", "audio/mpeg", "audio/ogg"})}


def identifier(value):
    if not isinstance(value, str) or len(value) > 30 or not IDENTIFIER.fullmatch(value):
        raise ValueError("标识须以小写字母开头，使用小写英文字母、数字或单下划线")
    return value


def resource_path(root: Path, name: str) -> Path:
    """在 root 内解析相对资源 name，越界或缺失时抛出异常。"""
    target = (root / name).resolve()
    if not target.is_relative_to(root.resolve()) or not target.is_file():
        raise ValueError("资源缺失或超出包目录")
    return target


@dataclass(frozen=True)
class Role:
    """插件声明的角色配置。"""

    title: str
    model: str | None = None
    system: str = ""
    model_use: str | None = None


@dataclass(frozen=True)
class Action:
    """插件声明的消息操作。"""

    title: str
    invoke: Callable


@dataclass(frozen=True)
class Selection:
    """由宿主按本轮实际选择匹配的插件条件。"""

    session_ids: frozenset[str] | None = None
    role_ids: frozenset[str] | None = None
    modes: frozenset[str] | None = None

    @classmethod
    def parse(cls, when):
        values = {}
        for key, items in (when or {}).items():
            if key not in cls.__dataclass_fields__ or isinstance(items, (str, bytes)):
                raise ValueError("无效的插件选择条件")
            values[key] = frozenset(UUID(item).hex if key == "session_ids" else item for item in items)
        return cls(**values)

    def matches(self, session, role, mode):
        return all(allowed is None or value in allowed for allowed, value in
                   ((self.session_ids, session), (self.role_ids, role), (self.modes, mode)))


@dataclass(frozen=True)
class Provider:
    """插件工具工厂或材料供应方。"""

    callback: Callable
    selection: Selection
    preview: bool = False
    description: str | None = None
    source: "MaterialSource | None" = None
    interactive: bool = False
    available: Callable | None = None
    args_schema: object = None
    title: str | None = None
    definition_mode: str = "factory"
    requires_tools: dict = field(default_factory=dict)
    produces_media: bool | None = None
    history_projector: Callable | None = None


@dataclass(frozen=True)
class Transcriber:
    title: str
    handler: Callable
    upload_target: str | None = None


def transcription_target(value: str) -> str:
    """公开接收方可包含工作空间标识，禁止在此处传入完整 URL 或认证信息。"""
    if (not isinstance(value, str) or len(value) > 255 or
            not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*(?:/[a-zA-Z0-9][a-zA-Z0-9._-]*)*", value)):
        raise ValueError("转写接收方须为公开服务标识")
    return value


@dataclass(frozen=True)
class MaterialSource:
    """公开的材料来源及预览权限说明。"""

    title: str
    position: str = "before_history"
    readable: bool = True
    copyable: bool = False

    def __post_init__(self):
        if (not isinstance(self.title, str) or not self.title.strip() or self.position not in MATERIAL_POSITIONS
                or type(self.readable) is not bool or type(self.copyable) is not bool
                or (self.copyable and not self.readable)):
            raise ValueError("公开材料声明无效")


@dataclass(frozen=True)
class MaterialUse:
    """本轮编排声明会消费的公开来源和通用材料位置。"""

    sources: frozenset[str] = frozenset()
    positions: frozenset[str] = frozenset()
    excluded_sources: frozenset[str] = frozenset()
    history_projection: bool | None = None

    def __post_init__(self):
        if self.history_projection is not None and type(self.history_projection) is not bool:
            raise ValueError("历史标注选择须为布尔值或空")
        if not self.positions <= MATERIAL_POSITIONS or any(not isinstance(item, str)
                                                            for item in self.sources | self.excluded_sources):
            raise ValueError("编排材料选择无效")


@dataclass(frozen=True)
class TurnSettings:
    """策略解析后的标题、修订、可选生成参数和本轮策略数据。"""

    title: str
    revision: int | None = None
    generation: dict = field(default_factory=dict)
    data: object = None
    material_use: MaterialUse | None = None
    context_window_tokens: int | None = None
    facts: tuple[FactDependency, ...] = ()
    reply_delivery: Literal["auto", "tools"] = "auto"


@dataclass(frozen=True)
class TurnInput:
    """宿主本轮可引用的输入，文本可按来源声明对策略隐藏。"""

    ref: str
    kind: str
    role: str
    text: str | None
    title: str
    source: str | None = None
    item_id: str | None = None
    position: str | None = None
    status: str = "ready"
    copyable: bool = False


@dataclass(frozen=True)
class PromptMessage:
    """策略拥有的独立正文条目。"""

    role: str
    text: str
    title: str
    source_refs: tuple[str, ...] = ()
    name: str | None = None


@dataclass(frozen=True)
class PolicyState:
    """策略在请求前原子比较并保存的插件私有数据。"""

    key: str
    expected: object
    value: object


@dataclass(frozen=True)
class TurnAssembly:
    """策略选出的有序引用和正文，以及本轮未取得的来源。"""

    items: tuple[str | PromptMessage, ...]
    missing_sources: tuple[str, ...] = ()
    diagnostics: tuple[dict, ...] = ()
    state: PolicyState | None = None
    project: Callable | None = None
    sample: dict | None = None


@dataclass(frozen=True)
class TurnPolicy:
    resolve: Callable
    assemble: Callable


@dataclass(frozen=True)
class ImageCandidate:
    """即时工具提供的一张可选图片；回调须在读取时复核当前资格。"""

    asset_id: str
    content: str
    resolve: Callable[[], PartDraft | None]
    preview: Callable[[], bytes | None] | None = None


class VisionInput(BaseModel):
    """已在指定 API 根地址和模型上登记的聊天图片输入能力。"""

    model_config = ConfigDict(frozen=True, extra="forbid")
    base_url: str
    provider_model: str
    mode: Literal["text", "tool", "user"]
    source: Literal["manual", "directory"] = "manual"
    tokens_per_image: Annotated[int, Field(strict=True, gt=0)] | None = None

    def for_endpoint(self, base_url, model):
        endpoint = urlsplit(base_url or "")
        if (endpoint.scheme in {"http", "https"} and endpoint.hostname and not endpoint.username
                and not endpoint.password and not endpoint.query and not endpoint.fragment
                and self.base_url.rstrip("/") == base_url.rstrip("/") and self.provider_model == model):
            return self
        return None


@dataclass(frozen=True)
class Model:
    """宿主可发现的模型工厂和无需创建客户端即可获知的能力。"""

    factory: Callable
    available: bool = True
    limits: dict = field(default_factory=dict)
    capabilities: frozenset[str] = frozenset()
    shared: bool = False
    title: str | None = None
    source: str | None = None
    generation: frozenset[str] = frozenset()
    capabilities_declared: bool = True
    vision: VisionInput | None = None

    def __post_init__(self):
        fields = {"input_token_budget", "max_output_tokens", "context_window_tokens"}
        if self.limits.keys() - fields or any(value is not None and (type(value) is not int or value < 1)
                                              for value in self.limits.values()):
            raise ValueError("模型限制须为已知字段和正整数或空值")
        object.__setattr__(self, "limits", dict(self.limits))
        if not self.generation <= GENERATION_FIELDS:
            raise ValueError("未知的模型生成参数")


def model_capabilities(values):
    if isinstance(values, str):
        raise ValueError("模型能力须为列表")
    return frozenset(identifier(value) for value in values)


@dataclass(frozen=True)
class ModelUse:
    title: str
    capabilities: frozenset[str] = frozenset()

    def __post_init__(self):
        if not isinstance(self.title, str) or not self.title.strip() or len(self.title) > 80:
            raise ValueError("模型用途须有可读名称，最多 80 字")


@dataclass(frozen=True)
class TurnOffer:
    title: str
    basis: Literal["standing", "user_action"]

    def __post_init__(self):
        if not isinstance(self.title, str) or not self.title.strip() or self.basis not in ("standing", "user_action"):
            raise ValueError("事件回合需要用途标题和授权方式")


@dataclass(frozen=True)
class TurnRequest:
    request_id: str
    valid_from: datetime
    valid_until: datetime
    expected_last_message_id: str | None
    grant_revision: str
    basis_id: str | None = None


@dataclass(frozen=True)
class Command:
    """插件登记的可由宿主调用的命令。"""

    scope: str
    handler: Callable
    validator: Draft202012Validator | None
    control: bool = False


@dataclass(frozen=True)
class Placement:
    """由宿主渲染的插件命令入口。"""

    position: str
    label: str
    command: str
    arguments: dict


@dataclass(frozen=True)
class LogEvent:
    level: str
    tags: tuple[str, ...]
    validator: Draft202012Validator
    summary_fields: tuple[str, ...]


@dataclass(frozen=True)
class ImageLibrary:
    resolve: Callable
    describe: Callable
    import_file: Callable
    thumbnail: Callable


class Registrar:
    """暂存一次插件激活的登记。登记方法返回撤销函数。"""

    def __init__(self, *, workers: dict[str, PythonWorker] | None = None):
        self._workers = workers or {}
        self.tools = {}
        self.transcribers = {}
        self.actions = {}
        self.events = {}
        self.models = {}
        self.model_uses = {}
        self.session_jobs = {}
        self.turn_offers = {}
        self.event_extensions = set()
        self.roles = {}
        self.contexts = {}
        self.turn_policies = {}
        self.facts = {}
        self.page_readers = {}
        self.transforms = {}
        self.commands = {}
        self.placements = {}
        self.quote_actions = {}
        self.image_libraries = {}
        self.listeners = {}
        self.disposers = {}
        self.tool_views = {}
        self.log_tags = {}
        self.log_events = {}

    def python_worker(self, name: str) -> PythonWorker:
        """取得当前插件包声明的组件，调用 start() 才启动进程。"""
        if name not in self._workers:
            raise ValueError("未声明的 Python 组件")
        return self._workers[name]

    def image_library(self, *, resolve, describe, import_file, thumbnail):
        callbacks = ImageLibrary(resolve, describe, import_file, thumbnail)
        if not all(callable(fn) for fn in (resolve, describe, import_file, thumbnail)):
            raise ValueError("图片素材库须提供全部回调")
        return self._register(self.image_libraries, "images", callbacks)

    def message_quote(self, title):
        """登记为当前会话草稿选择引用目标的消息动作。"""
        if not isinstance(title, str) or not title.strip():
            raise ValueError("引用动作须提供标题")
        return self._register(self.quote_actions, "quote", title.strip())

    def _register(self, registry, name, value):
        """把值 value 登记到 registry 的 name，返回幂等的撤销函数。"""
        identifier(name)
        if name in registry:
            raise ValueError(f"重复登记 {name}")
        registry[name] = value

        def revoke():
            if registry.get(name) is value:
                registry.pop(name)

        return revoke

    def _extension(self, kind, event, registry, name, value):
        if type(event) is not bool:
            raise ValueError("event 须为布尔值")
        revoke = self._register(registry, name, value)
        if not event:
            return revoke
        self.event_extensions.add((kind, name))

        def remove():
            if registry.get(name) is value:
                self.event_extensions.discard((kind, name))
                revoke()

        return remove

    def tool(self, name, factory, *, when=None, description=None, interactive=False, available=None, args_schema=None,
             title=None, definition_mode="factory", requires_tools=None, produces_media=None, event=False):
        """登记工具 name、执行工厂 factory、选择条件 when 和预览 description，返回撤销函数。"""
        if description is not None and not isinstance(description, str):
            raise ValueError("工具描述须为字符串")
        if produces_media is not None and type(produces_media) is not bool:
            raise ValueError("produces_media 须为布尔值")
        if type(interactive) is not bool:
            raise ValueError("interactive 须为布尔值")
        if available is not None and not callable(available):
            raise ValueError("工具可用性须为回调")
        if title is not None and (not isinstance(title, str) or not title.strip()):
            raise ValueError("工具标题应为非空文字")
        if definition_mode not in {"factory", "declared"}:
            raise ValueError("无效的工具定义模式")
        if definition_mode == "declared" and (not description or not isinstance(args_schema, type)
                                                or not hasattr(args_schema, "model_fields")):
            raise ValueError("声明式工具须提供描述和 Pydantic 参数模型")
        dependencies = {}
        for mode, names in (requires_tools or {}).items():
            if mode not in {"interactive", "synchronous"} or not isinstance(names, (list, tuple)):
                raise ValueError("工具依赖须按交付模式提供名称列表")
            for target in names:
                if not isinstance(target, str) or len(target.split("__")) > 2:
                    raise ValueError("无效的工具依赖名称")
                for segment in target.split("__"):
                    identifier(segment)
            dependencies[mode] = tuple(dict.fromkeys(names))
        return self._extension("tool", event, self.tools, name, Provider(factory, Selection.parse(when), description=description,
                             interactive=interactive, available=available, args_schema=args_schema, title=title,
                             definition_mode=definition_mode, requires_tools=dependencies, produces_media=produces_media))

    def transcriber(self, name, title, handler, *, upload_target=None):
        if not isinstance(title, str) or not title.strip() or not callable(handler):
            raise ValueError("语音转写须声明名称和处理回调")
        if upload_target is not None:
            transcription_target(upload_target)
        return self._register(self.transcribers, name, Transcriber(title, handler, upload_target))

    def action(self, name, title, invoke):
        return self._register(self.actions, name, Action(title, invoke))

    def on_published(self, name, listener):
        return self._register(self.events, name, listener)

    def model(self, name, factory, *, available=True, limits=None, capabilities=None, shared=False, title=None,
              generation=()):
        if type(shared) is not bool or (title is not None and (not isinstance(title, str) or not title.strip())):
            raise ValueError("模型共享声明无效")
        return self._register(self.models, name, Model(factory, available, limits or {},
                                                        model_capabilities(capabilities if capabilities is not None else ()), shared, title,
                                                        generation=frozenset(generation), capabilities_declared=capabilities is not None))

    def model_use(self, name, title, *, capabilities=()):
        """登记由宿主配置的聊天模型用途，返回撤销函数。"""
        return self._register(self.model_uses, name, ModelUse(title, model_capabilities(capabilities)))

    def role(self, name, role):
        return self._register(self.roles, name, role)

    def context(self, name, provider, *, when=None, source=None, event=False, history_projector=None):
        """登记 name 的材料 provider，when 可声明选择条件及 preview=True，返回撤销函数。"""
        options = dict(when or {})
        preview = options.pop("preview", False)
        if type(preview) is not bool:
            raise ValueError("preview 须为布尔值")
        if source is not None and not isinstance(source, MaterialSource):
            raise ValueError("公开材料来源须使用 MaterialSource")
        if history_projector is not None and (not callable(history_projector) or not preview or not source or not source.readable):
            raise ValueError("历史标注工厂须可调用，且来源须公开、可读并支持预览")
        spec = Provider(provider, Selection.parse(options), preview, source=source, history_projector=history_projector)
        return self._extension("context", event, self.contexts, name, spec)

    def fact(self, key, *, version, title, schema, resolve, when=None, event=False):
        if type(version) is not int or version < 1 or not isinstance(title, str) or not title.strip() or not callable(resolve):
            raise ValueError("事实来源须有主版本、标题及解析函数")
        spec = FactSource(version, title, public_schema(schema), resolve, Selection.parse(when))
        return self._extension("fact", event, self.facts, key, spec)

    def turn_policy(self, name, resolve, assemble, *, event=False):
        """登记可在聊天回合中选用的策略。"""
        return self._extension("turn_policy", event, self.turn_policies, name, TurnPolicy(resolve, assemble))

    def page_data(self, reader, *, resource=None):
        """登记页面专用只读数据回调。"""
        if not callable(reader) or (resource is not None and not callable(resource)):
            raise ValueError("页面读取器须为回调")
        remove = self._register(self.page_readers, "read", reader)
        if resource is None:
            return remove
        remove_resource = self._register(self.page_readers, "resource", resource)
        def revoke():
            remove_resource()
            remove()
        return revoke

    def transform(self, name, handler, *, stage="before_store", interactive=False, event=False):
        if stage not in TRANSFORM_STAGES or type(interactive) is not bool or (interactive and stage != "before_store"):
            raise ValueError("未知的正文转换阶段")
        return self._extension("transform", event, self.transforms, name, (stage, handler, interactive))

    def command(self, name, scope, handler, *, input_schema=None, control=False):
        if type(control) is not bool or (control and scope != "session"):
            raise ValueError("控制命令须限定当前会话")
        if scope not in {"global", "session", "message"}:
            raise ValueError("未知的命令范围")
        if input_schema is not None:
            Draft202012Validator.check_schema(input_schema)
        validator = Draft202012Validator(input_schema) if input_schema is not None else None
        return self._register(self.commands, name, Command(scope, handler, validator, control))

    def placement(self, placement, name, label, command, *, arguments=None):
        if placement not in PLACEMENTS or not isinstance(label, str) or not label.strip():
            raise ValueError("未知界面位置或空标签")
        identifier(command)
        if arguments is not None and not isinstance(arguments, dict):
            raise ValueError("界面入口参数须为 JSON 对象")
        # 拷贝登记时有效的参数，发布界面入口前确认它能走 HTTP 契约。
        payload = json.loads(json.dumps(arguments or {}, allow_nan=False))
        return self._register(self.placements, name, Placement(placement, label, command, payload))

    def tool_view(self, tool_id, present_call, present_result):
        return self._register(self.tool_views, tool_id, (present_call, present_result))

    def log_tag(self, name, *, label, description):
        """登记本插件日志标签。"""
        if any(not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable()
               for value, limit in ((label, 80), (description, 240))):
            raise ValueError("日志标签须有可读的名称和用途说明")
        return self._register(self.log_tags, name, (label, description))

    def log_event(self, name, *, level, details_schema, tags=(), summary_fields=()):
        """定义正式日志类型、等级和公开标量摘要。"""
        if not isinstance(level, str) or level not in LEVELS:
            raise ValueError("未知的日志等级")
        if isinstance(tags, str) or isinstance(summary_fields, str):
            raise ValueError("日志标签和摘要字段须使用列表")
        tags = tuple(dict.fromkeys(identifier(tag) for tag in tags))
        summary_fields = tuple(dict.fromkeys(summary_fields))
        schema = json.loads(json.dumps(details_schema, allow_nan=False))
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise ValueError("日志 details 必须是对象")
        Draft202012Validator.check_schema(schema)
        if len(summary_fields) > 16 or any(key not in schema.get("properties", {}) for key in summary_fields):
            raise ValueError("摘要字段须在 schema 显式声明，最多 16 项")
        validator = Draft202012Validator(schema, registry=Registry())
        return self._register(self.log_events, name, LogEvent(level, tags, validator, summary_fields))

    def on(self, event_name, listener):
        if event_name not in HOST_EVENTS:
            raise ValueError("未知的宿主事件")
        return self._subscribe(self.listeners.setdefault(event_name, {}), listener)

    def session_job(self, name, next_due, run, *, turn=None):
        """登记按伴侣调度的检查和任务。检查只返回带时区的时刻或 None。"""
        if not callable(next_due) or not callable(run):
            raise ValueError("后台任务需要检查与执行函数")
        if turn is not None and not isinstance(turn, TurnOffer):
            raise ValueError("事件回合须登记 TurnOffer")
        pair = (next_due, run)
        revoke = self._register(self.session_jobs, name, pair)
        if turn is None:
            return revoke
        self.turn_offers[name] = turn

        def remove():
            if self.session_jobs.get(name) is pair:
                self.turn_offers.pop(name)
                revoke()

        return remove

    def on_dispose(self, handler):
        return self._subscribe(self.disposers, handler)

    def _subscribe(self, callbacks, listener):
        entry = "callback_" + uuid4().hex[:20]
        return self._register(callbacks, entry, listener)


class Context:
    """公开的本轮插件上下文，宿主绑定所有者、会话和操作。"""

    def __init__(self, host, plugin, operation, session, run_model, mode, *, turn=None, message_id=None,
                 readonly=False, history_upper=None, trigger="normal"):
        self._host = host
        self._trigger = trigger
        self._external_targets = set()
        self._confirmed_basis = False
        self._plugin = plugin
        self._run_model = run_model
        self.operation_id = operation
        self.session_id = session
        self.mode = mode
        self._turn = turn
        self.message_id = message_id
        self._readonly = readonly
        self._history_upper = history_upper
        self._facts = None
        self.preview_binding = None
        self._fact_scope = ("native", "synchronous")

    def describe_facts(self):
        self._require_facts()
        if self._facts is not None:
            return describe(self._facts.sources)
        return describe(available_sources(dict(self._host.plugins.active), self.session_id, *self._fact_scope, trigger=self.trigger))

    def _require_facts(self):
        if "turn_facts" not in self._plugin.manifest.requires:
            raise PluginError("capability_missing", "插件未声明 turn_facts", 403)

    def read_facts(self, selection):
        self._require_facts()
        if self._facts is None:
            raise PluginError("fact_snapshot_missing", "当前阶段尚无编排快照", 409)
        query = FactRead.model_validate(selection)
        if self.mode != "turn_policy" and not query.id.startswith("host."):
            raise PluginError("fact_undeclared", "扩展来源须由编排策略声明", 422)
        return self._facts.read(query)

    def _set_model_runner(self, run_model):
        self._run_model = run_model

    def history(self, message_id=None):
        if self.session_id is None:
            return []
        return self._host.store.history(self.session_id, UUID(message_id).hex if message_id else None,
                                        upper=self._history_upper)

    @property
    def companion_name(self):
        return self._host.store.session_name(self.session_id) if self.session_id else None

    def history_page(self, *, before=None, after=None, limit=HISTORY_PAGE_SIZE):
        """按 before/after 游标取 limit 条当前会话消息，返回 items 和 next_cursor。"""
        query = HistoryQuery(before=before, after=after, limit=limit)
        if self.session_id is None:
            return {"items": [], "next_cursor": None}
        return self._host.store.history_page(self.session_id, **query.filters(), upper=self._history_upper)

    def search_history(self, *, keyword=None, start=None, end=None, limit=3):
        if "history_search" not in self._plugin.manifest.requires:
            raise PluginError("capability_missing", "插件未声明聊天检索能力", 403)
        if self.session_id is None:
            raise PluginError("session_required", "查聊天记录需要选中伴侣", 422)
        filters = HistorySearch(keyword=keyword, start=start, end=end, limit=limit)
        return self._host.store.search_history(self.session_id, filters.keyword, utc_bound(filters.start),
                                               utc_bound(filters.end), filters.limit, self._history_upper)

    def operation(self, operation_id):
        if self.session_id is None:
            return None
        return self._host.store.operation(UUID(operation_id).hex, session=self.session_id)

    def list_operations(self, **filters):
        """以 filters 中的 before、limit、session_id、status 和起止时间查询操作页。"""
        self._require_operation_read()
        return self._host.store.operation_page(**OperationQuery.model_validate(filters).filters())

    def list_usage(self, **filters):
        """按 filters 中的会话、模型、归属、时间、before 和 limit 读取账本和完整合计。"""
        self._require_operation_read()
        return self._host.store.usage_page(**UsageQuery.model_validate(filters).filters())

    def read_call(self, operation_id, *, owner, call_id):
        """读取 operation_id、owner、call_id 定位的调用，缺失或不在授权会话时返回 None。"""
        if OPERATION_READ in self._plugin.manifest.requires:
            return self._host.store.read_call(UUID(operation_id).hex, owner, call_id)
        if self.session_id is None:
            return None
        return self._host.store.read_call(UUID(operation_id).hex, owner, call_id, session=self.session_id)

    def list_tool_calls(self, *, operation_id=None, session_id=None, before=None, limit=None):
        fields = {"limit": limit} if limit is not None else {}
        query = ToolQuery(operation_id=operation_id, session_id=session_id, before=before, **fields).filters()
        if not query.get("session_id") and (self.session_id or not operation_id):
            query["session_id"] = self.session_id
        if not self.session_id or self.session_id != query.get("session_id"):
            self._require_operation_read()
        return self._host.tool_page(**query)

    def read_operation(self, operation_id):
        """读取任意 operation_id 的事件和账本，缺失时返回 None。"""
        self._require_operation_read()
        return self._host.store.operation(UUID(operation_id).hex)

    def _log_filters(self, query):
        filters = query.filters()
        if OPERATION_READ not in self._plugin.manifest.requires:
            if self.session_id is None or filters.get("session_id", self.session_id) != self.session_id:
                self._require_operation_read()
            filters["session_id"] = self.session_id
        return filters

    def list_logs(self, **filters):
        return self._host.store.log_page(**self._log_filters(LogQuery.model_validate(filters)))

    def read_log(self, ordinal, **scope):
        if type(ordinal) is not int or ordinal < 1:
            raise ValueError("无效的日志序号")
        return self._host.store.read_log(ordinal, **self._log_filters(LogScope.model_validate(scope)))

    def list_log_tags(self, **scope):
        return self._host.store.list_log_tags(**self._log_filters(LogScope.model_validate(scope)))

    def _require_operation_read(self):
        if OPERATION_READ not in self._plugin.manifest.requires:
            raise PermissionError("插件须声明 operation_read 能力")

    @cached_property
    def storage(self) -> "PluginStorage":
        """本插件在当前实例内的设置、持久目录和缓存。"""
        from .plugin_storage import PluginStorage

        self._capability("plugin_storage")
        return PluginStorage(self._host.root, self._plugin.id, readonly=self._readonly)

    def turn_policy_references(self, policy, option=None):
        """列出使用本插件策略及可选选项的伴侣。"""
        if policy not in self._plugin.registry.turn_policies:
            raise ValueError("只能查询本插件已登记的编排策略")
        return self._host.store.turn_policy_references(f"{self._plugin.id}.{policy}", option)

    def event(self, name, details):
        self._require_writable()
        self._host.write_log(self.operation_id, self._plugin.id, name, details, None)

    def log(self, name, details, *, tags=()):
        """在正式可写上下文中记录已登记事件，返回诊断回执。"""
        self._require_writable()
        if "event" not in self._plugin.manifest.requires:
            raise PermissionError("插件须声明 event 能力")
        owner = self._plugin.id
        emitter = f"plugin.{owner}"
        registry = self._plugin.registry
        definition = registry.log_events.get(name) if isinstance(name, str) else None
        try:
            if not self.operation_id or self._host.plugins.active.get(owner) is not self._plugin or definition is None:
                raise ValueError("未登记的事件或无效操作上下文")
            local_tags = tuple(dict.fromkeys(identifier(tag) for tag in tags))
            if isinstance(tags, str) or not set(local_tags).issubset(definition.tags):
                raise ValueError("事件使用了未声明的标签")
            validate_plugin_details(details)
            if not definition.validator.is_valid(details):
                raise ValueError("无效的日志载荷")
            registered = tuple(LogTag(f"{emitter}.{tag}", *registry.log_tags[tag], owner) for tag in local_tags)
            metadata = LogMetadata(emitter, "plugin", f"{emitter}.{name}", definition.level,
                                   summary=summarize(details, definition.summary_fields), tags=registered)
        except Exception:
            return self._host.reject_log(self.operation_id, owner, "log_invalid",
                                         event_type=f"{emitter}.{name}" if definition else None)
        return self._host.write_log(self.operation_id, owner, name, details, metadata)

    def report_usage(self, call_id, *, kind, cost_usd=None, reported=False, input_tokens=None, output_tokens=None):
        """按 call_id 防重上报 kind、费用来源和输入输出 Token，返回首次结算。"""
        self._require_writable()
        if self._run_model is None:
            raise ValueError("当前回调没有费用结算权限")
        return self._host.report_usage(self.operation_id, self._plugin.id, call_id, kind=kind,
                                       cost_usd=cost_usd, reported=reported,
                                       input_tokens=input_tokens, output_tokens=output_tokens)

    def _capability(self, name):
        if name not in self._plugin.manifest.requires:
            raise PluginError("capability_missing", "插件未声明 " + name, 403)

    def cancel_job(self, name, operation_id):
        """仅允许会话命令请求停止本插件、本伴侣的指定后台操作。"""
        self._require_writable()
        self._capability("session_job")
        self._capability("cancellation")
        current = self._host.jobs.current
        if (self.mode != "command" or not current or current.session != self.session_id
                or current.path != f"job/{self._plugin.id}.{identifier(name)}" or current.id != operation_id):
            raise PluginError("job_inactive", "本次任务已结束或不属于当前伴侣", 409)
        return self._host.request_cancel(current.id)

    def model_use_status(self, use):
        """读取本插件用途和有效限制，不创建客户端。"""
        self._capability("model_use_status")
        use_id = self._plugin.id + "." + identifier(use)
        snapshot = getattr(self._run_model, "snapshot", None) or self._host.models.snapshot()
        if use_id not in snapshot.uses:
            raise PluginError("model_use_missing", "模型用途当前不可用", 404)
        model_id = snapshot.selected(use_id)
        option = snapshot.options.get(model_id)
        from .turns import model_limits
        limits = model_limits(self._host.step_source, model_id, option.model if option else None)
        return {"use_id": use_id, "model_id": model_id or None, "status": snapshot.status(use_id),
                "max_steps": self._host.max_steps, "step_source": self._host.step_source,
                "model_name": option.name if option else None, "limits": limits}

    @property
    def trigger(self):
        return self._trigger

    @property
    def turn_jobs(self):
        """仅发起插件可在预览、筛选和正式回合中识别本次涉及的任务。"""
        self._capability("event_turn")
        proposal = _proposal.get()
        if self.trigger != "event":
            return ()
        if proposal and proposal[0] == self._plugin.id:
            return proposal[1]
        request = self.turn_request
        return (request["job"],) if request else ()

    @property
    def turn_request(self):
        self._capability("event_turn")
        if self.trigger == "event":
            return self._host.event_turns.request_for(self._plugin.id, self.operation_id)
        return None

    def turn_grants(self):
        self._capability("event_turn")
        return self._host.event_turns.grants(self._plugin, self.session_id)

    def issue_basis(self, job, intent_id, valid_until):
        self._require_writable()
        self._capability("event_turn")
        source = None if self._confirmed_basis else self.dispatch_input()
        if not self._confirmed_basis and not source:
            raise PluginError("basis_required", "需要当步用户输入或宿主确认", 403)
        return self._host.event_turns.issue(self, job, intent_id, valid_until, source)

    def revoke_turn(self, job, request_id=None, basis_id=None):
        self._require_writable()
        self._capability("event_turn")
        dispatch = _dispatch.get()
        if not (self.mode in ("control", "turn_job") or
                dispatch and dispatch[:2] == (self.operation_id, self._plugin.id)):
            raise PluginError("turn_control_required", "需要本插件的正式派发", 403)
        self._host.event_turns.revoke(self, job, request_id, basis_id)

    def declare_external(self, target):
        self._capability("event_turn")
        if not isinstance(target, str) or not target.strip():
            raise ValueError("外发目标须为非空文字")
        self._external_targets.add(target)

    def authorize_external(self, target, call_id):
        self._require_writable()
        if self.trigger == "event":
            self._capability("event_turn")
            self._host.event_turns.external(self, target, call_id)

    def dispatch_input(self):
        self._capability("dispatch_input")
        current = _dispatch.get()
        if current and current[:2] == (self.operation_id, self._plugin.id) and current[2]:
            return dict(current[2])
        return None

    @staticmethod
    def estimate_tokens(text: str) -> int:
        """用宿主窗口的离线分词器估算文本开销。"""
        from .context_window import estimate
        return estimate(text)

    def run_model(self, messages, *, model_id=None, use=None, tools=None, max_steps=None):
        """以默认模型或指定 model_id 执行 messages，返回新增消息并共享操作步骤。"""
        self._require_writable()
        if self._run_model is None:
            raise ValueError("当前回调没有模型执行权限")
        if _dispatch.get() == ():
            raise PluginError("subturn_unavailable", "专用工具不能再次调用模型", 403)
        if tools is not None or max_steps is not None:
            self._capability("tool_subturn")
            active = _dispatch.get()
            if (self.mode not in ("command", "session_job") and
                    (not active or active[:2] != (self.operation_id, self._plugin.id))):
                raise PluginError("subturn_unavailable", "当前入口不能执行工具子回合", 403)
            if model_id is not None or use is None or type(max_steps) is not int or max_steps < 1:
                raise ValueError("工具子回合需指定插件模型用途及正整数步骤上限")
            return self._run_model(messages, self._plugin.id, None, use=identifier(use),
                                   tools=list(tools or ()), max_steps=max_steps)
        if use is not None:
            if model_id is not None:
                raise ValueError("请选择模型用途或显式模型 ID")
            return self._run_model(messages, self._plugin.id, None, use=identifier(use))
        return self._run_model(messages, self._plugin.id, model_id)

    def list_models(self):
        return self._host.list_models(self._plugin.id)

    def list_tools(self):
        return [dict(item) for item in self.turn.tools] if self.turn else []

    @property
    def turn(self):
        """返回本次聊天或预览的只读回合快照，其他操作返回 None。"""
        return self._turn

    @property
    def cancel_requested(self):
        return self._host.cancel_requested(self.operation_id)

    def check_cancelled(self, detail: str = "操作已停止") -> None:
        """在可停止的位置检查本次操作，收到停止请求时抛出 operation_cancelled。"""
        if self.operation_id is not None:
            self._host._check_cancel(self.operation_id, detail)

    def _require_writable(self):
        if self._readonly:
            raise PermissionError("当前插件回调只允许查询")

    def published_image(self, media_id):
        """读取当前消息中指定图片的已发布快照。"""
        if "image_library" not in self._plugin.manifest.requires or not self.message_id:
            raise PluginError("image_target_invalid", "需要当前图片消息", 403)
        for message in self.history(self.message_id):
            for part in message["parts"]:
                if part["kind"] == "image" and part.get("media_id") == media_id:
                    row = self._host.store.media(media_id)
                    if row:
                        return self.media_from_bytes("image", part["content"], row["mime"], row["bytes"])
        raise PluginError("image_missing", "此消息中没有选中的图片", 404)

    def media(self, filename, kind, content, mime):
        path = resource_path(self._plugin.root, filename)
        return self.media_from_bytes(kind, content, mime, path.read_bytes())

    def media_from_bytes(self, kind, content, mime, data):
        """把 kind、可读说明 content、mime 和 data 字节封装为待发布部件。"""
        if mime not in MEDIA_TYPES.get(kind, ()) or not isinstance(data, bytes) or not data:
            raise ValueError("不支持该媒体种类、MIME 或内容")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("媒体须有可读说明")
        return PartDraft(kind, content, {"mime": mime, "bytes": data})
