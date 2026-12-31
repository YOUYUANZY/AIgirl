"""提供原生桌面、会话、插件管理和公开查询的本地 HTTP 接口。"""

from contextlib import asynccontextmanager
from pathlib import Path
from tomllib import load
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zipfile import BadZipFile
import re
import sysconfig

from fastapi import BackgroundTasks, FastAPI, File, Form, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .chat_models import ChatModelSelection
from .distribution import StrictRecord, Version, Positive
from .market import Market, Selection
from .plugins import SourceChange
from .updates import Updates
from . import appearance, avatars, image_inputs
from .logs import runtime_log
from .model_config import BasicModelUpdate, ConfigChange, DEFAULT_USE, RecordID
from .native_settings import PacingUpdate, PromptUpdate, SidebarUpdate, TranscriptionUpdate
from .sdk import CAPABILITIES, HOST_API_VERSION, MEDIA_TYPES
from .queries import EventQuery, HistoryQuery, LogOrdinal, LogQuery, LogScope, OperationRead, ToolQuery, UsageQuery
from .service import Host, HostError, Operation
from .turn_policy import PolicyPreview, PolicySelection
from .tool_config import ToolConfigChange


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
WEB = Path(__file__).resolve().parent / "web"
RECORDING_MAX_BYTES = 8 * 1024 * 1024
RECORDING_TYPES = frozenset({"audio/webm", "audio/wav"})


def nonblank(value):
    if not value.strip():
        raise ValueError("请输入消息正文")
    return value


class NewSession(BaseModel):
    """创建伴侣和唯一时间线的请求。"""

    name: Text


class QuoteInput(BaseModel):
    text: str = ""
    image: image_inputs.ImageRef | None = None
    photo: str | None = Field(default=None, repr=False)

    @model_validator(mode="after")
    def require_content(self):
        if self.photo is not None and self.image is not None:
            raise ValueError("每条消息可附一张图片")
        if self.image is None and self.photo is None:
            nonblank(self.text)
        return self

    def image_ref(self, host):
        if self.photo is not None:
            return image_inputs.PhotoUpload.decode(self.photo, host.photo_max_pixels)
        return self.image.model_dump(exclude_none=True) if self.image else None

    reply_to_message_id: UUID | None = None

    @property
    def quote_id(self) -> str | None:
        return self.reply_to_message_id.hex if self.reply_to_message_id else None


class Send(QuoteInput):
    """执行和发布一个原生回合的请求。"""

    role: str = "native"


class SynchronousSend(Send):
    expect_basic: bool = False


class TurnPreview(Send):
    assembly: PolicyPreview | None = None
    delivery: Literal["synchronous", "interactive"] = "synchronous"


class InteractiveInput(QuoteInput):
    role: Text | None = None
    expect_interactive: bool = False


class ReplyResumption(BaseModel):
    previous_reply_operation_id: UUID


class Enable(BaseModel):
    """保存插件下一次启动使用的配置。"""

    enabled: bool


class RestartUpdate(StrictRecord):
    version: Version
    confirmed: Literal[True]


class DownloadUpdate(RestartUpdate):
    revision: Positive


class Invoke(BaseModel):
    """调用插件消息操作的请求。"""

    message_id: UUID


class EventLimits(StrictRecord):
    attempts: int | None = Field(default=None, ge=0)
    contacts: int | None = Field(default=None, ge=0)
    media: int | None = Field(default=None, ge=0)


class EventPermission(StrictRecord):
    action: Literal["preview", "enable", "disable", "pause", "resume"]
    jobs: list[str] = Field(default_factory=list)
    role: str = "native"
    limits: EventLimits = Field(default_factory=EventLimits)
    tools: list[str] | None = None
    revision: str | None = None
    confirmed: bool = False
    resident: bool = False


class EventSetting(BaseModel, extra="forbid"):
    paused: bool | None = Field(default=None, strict=True)
    resident: bool | None = Field(default=None, strict=True)
    session_id: UUID | None = None
    message_id: UUID | None = None


class CommandRequest(BaseModel):
    """从原生入口调用作用域已登记的插件命令。"""

    session_id: UUID | None = None
    message_id: UUID | None = None
    arguments: dict = Field(default_factory=dict)
    confirm_basis: bool = Field(default=False, strict=True)
    basis_summary: str | None = Field(default=None, max_length=500)


class HistoryRead(HistoryQuery):
    """消息列表可选的分页范围和显示派生方式。"""

    view: Literal["stored", "display"] = "stored"


class ToolRead(ToolQuery):
    view: Literal["display", "stored"] = "display"


class DesktopEvent(BaseModel):
    """可关联到宿主操作的桌面渲染或媒体播放事件。"""

    name: Literal["history_rendered", "playback_ended", "playback_failed", "session_removed"]
    item: UUID


class ModelTest(BaseModel):
    model_id: RecordID
    revision: Annotated[int, Field(strict=True, ge=0)]
    confirmed: Literal[True]


class ConnectionCatalogRequest(BaseModel):
    connection_id: RecordID
    revision: Annotated[int, Field(strict=True, ge=0)]
    mode: Literal["test", "list"]


def operation_for(request, session=None):
    supplied = request.headers.get("X-Operation-ID")
    sequence = request.headers.get("X-Operation-Request")
    source = request.headers.get("X-Operation-Source", "native_api")
    try:
        operation = UUID(supplied).hex if supplied else uuid4().hex
        number = int(sequence) if sequence else None
        if (number is not None and not 0 < number < 2**31) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", source):
            raise ValueError
    except ValueError as error:
        raise HostError("invalid_operation", "操作编号、请求序号或来源格式错误") from error
    request.state.operation = operation
    return Operation(operation, source, number, request.url.path, session)


def create_app(data_root, model, *, max_steps, fake=False, model_ready=True, model_limits=None, step_source="host",
               project_plugins: Path | None = None, config_root: Path | None = None,
               model_test_max_output_tokens=None, model_tools=False, reply_poll_interval_ms=None, reply_idle_poll_interval_ms=None,
               startup_model=None, chat_pacing=None):
    with (WEB.parents[1] / "config.toml").open("rb") as file:
        defaults = load(file)["harness_host"]
    if reply_poll_interval_ms is None:
        reply_poll_interval_ms = defaults["reply_poll_interval_ms"]
    if type(reply_poll_interval_ms) is not int or not 1 <= reply_poll_interval_ms <= 2**31 - 1:
        raise ValueError("harness_host.reply_poll_interval_ms 须为 1 至 2147483647 的整数")
    if reply_idle_poll_interval_ms is None:
        reply_idle_poll_interval_ms = defaults["reply_idle_poll_interval_ms"]
    if type(reply_idle_poll_interval_ms) is not int or not 1 <= reply_idle_poll_interval_ms <= 2**31 - 1:
        raise ValueError("harness_host.reply_idle_poll_interval_ms 须为 1 至 2147483647 的整数")
    sample_limits = (defaults["fact_sample_items"], defaults["fact_sample_chars"])
    if any(type(value) is not int or value < 1 for value in sample_limits):
        raise ValueError("事实取样上限须为正整数")
    anthropic_limit = defaults.get("anthropic_max_output_tokens")
    if anthropic_limit is not None and (type(anthropic_limit) is not int or anthropic_limit < 1):
        raise ValueError("harness_host.anthropic_max_output_tokens 须为正整数")
    host = Host(data_root.resolve(), model, max_steps, model_ready=model_ready,
                model_limits=model_limits, step_source=step_source, project_plugins=project_plugins,
                config_root=config_root, fake=fake, model_test_max_output_tokens=model_test_max_output_tokens,
                anthropic_limit=anthropic_limit,
                model_tools=model_tools, fact_sample_limits=sample_limits,
                chat_pacing=defaults["chat_pacing"] if chat_pacing is None else chat_pacing,
                startup_model=defaults.get("model", {}) if startup_model is None else startup_model)

    host.photo_max_pixels = defaults["photo_max_pixels"]
    host.photo_model_edge = defaults["photo_model_edge"]
    background_max_edge = defaults["background_max_edge"]
    if type(background_max_edge) is not int or not 1 <= background_max_edge <= 16383:
        raise ValueError("背景图长边须为 1 至 16383 的整数")
    if any(type(value) is not int or value < 1 for value in (host.photo_max_pixels, host.photo_model_edge)):
        raise ValueError("照片像素上限及模型预览长边须为正整数")

    distribution = host.distribution
    market = Market(host, distribution)
    host.updates = Updates(host, distribution)

    @asynccontextmanager
    async def lifespan(app):
        host.updates.start_jobs()
        runtime_log("INFO", "HOST_READY", "宿主已启动", component="host.lifecycle")
        try:
            yield
        finally:
            await run_in_threadpool(host.begin_shutdown)
            await run_in_threadpool(host.interactive.close)
            await run_in_threadpool(host.jobs.stop)
            await run_in_threadpool(host.plugins.stop)
            await run_in_threadpool(host.models.close)
            runtime_log("INFO", "HOST_STOPPED", "宿主已停止", component="host.lifecycle")

    app = FastAPI(title="AIgirl Harness Native", version="1", lifespan=lifespan)
    app.state.host = host
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.mount("/native/ui", StaticFiles(directory=WEB), name="native-ui")

    @app.exception_handler(HostError)
    async def host_error(request, error):
        if hasattr(request.state, "send_operation") and error.code in {
            "quote_target_missing", "quote_unavailable", "operation_conflict"
        }:
            try:
                await run_in_threadpool(host.store.record_rejection, request.state.send_operation, error.code)
            except Exception:
                host.reject_log(request.state.operation, "host", "log_write_failed", event_type="send_rejected")
            request.state.rejection = {"code": error.code, "reply_to_message_id": request.state.quote_id}
        extra = {"confirmation": error.confirmation} if isinstance(error, SourceChange) else {}
        return JSONResponse({"code": error.code, "detail": str(error), **extra,
                             "operation_id": getattr(request.state, "operation", None)}, status_code=error.status)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, error):
        if request.url.path in {"/native/tool-config", "/native/tool-config/preview"}:
            first = error.errors()[0]
            location = ".".join(str(k) for k in first["loc"] if k != "body")
            return JSONResponse({"code": "tool_config_invalid", "detail": "工具配置输入无效：" + location,
                                 "operation_id": None}, status_code=422)
        if request.url.path.startswith("/native/settings/"):
            return JSONResponse({"code": "settings_input_invalid", "detail": "请检查设置字段的格式",
                                 "operation_id": None}, status_code=422)
        if request.url.path.startswith("/native/model-config"):
            return JSONResponse({"code": "model_config_input_invalid", "detail": "模型配置参数无效",
                                 "operation_id": None}, status_code=422)
        if re.fullmatch(r"/native/sessions/[^/]+/(messages|inputs|turn-preview)", request.url.path) and request.method == "POST":
            return JSONResponse({"code": "invalid_photo_message", "detail": "请检查消息字段，每条消息可附一张图片"},
                                status_code=422)
        return await request_validation_exception_handler(request, error)

    @app.middleware("http")
    async def record_response(request, call_next):
        # 插件安装等写操作只接收宿主页面或无浏览器来源的本地调用。
        origin = request.headers.get("Origin")
        if host.updates.frozen and request.method not in {"GET", "HEAD"} and request.url.path != "/native/updates/ready":
            return JSONResponse({"code": "update_pending", "detail": "正在切换版本，请等待重新打开。",
                                 "operation_id": None}, status_code=409)
        if (request.method in {"POST", "PUT", "PATCH", "DELETE"} and origin
                and origin != f"{request.url.scheme}://{request.url.netloc}"):
            return JSONResponse({"code": "origin_invalid", "detail": "写操作须来自本机宿主页面",
                                 "operation_id": None}, status_code=403)
        response = await call_next(request)
        operation = getattr(request.state, "operation", None)
        if operation:
            await run_in_threadpool(host.event, operation, "host", "http_response",
                                    {"path": request.url.path, "status": response.status_code,
                                     **getattr(request.state, "rejection", {})})
        return response

    @app.get("/", include_in_schema=False)
    def desktop():
        """返回打包桌面加载的宿主页面。"""
        return FileResponse(WEB / "index.html")

    @app.get("/native/tool-catalog")
    def tool_catalog(session_id: UUID | None = None, role: str = "native",
                     delivery: Literal["interactive", "synchronous"] = "interactive"):
        return host.tool_config.catalog(session_id.hex if session_id else None, role, delivery)

    @app.post("/native/tool-config/preview")
    def preview_tool_config(body: ToolConfigChange):
        return host.tool_config.preview(body)

    @app.post("/native/tool-config")
    def save_tool_config(body: ToolConfigChange, request: Request):
        target = body.session_id.hex if body.scope == "session" else None
        return host.tool_config.save(operation_for(request, target), body)

    @app.get("/native/status")
    def status():
        """返回版本、能力、假模型状态及本次启动运行的扩展。"""
        snapshot = host.models.snapshot()
        default_id = snapshot.selected(DEFAULT_USE)
        try:
            grants = host.transcriptions.read()
        except HostError as error:
            # 损坏的授权记录不能阻断聊天启动，也不能被当作允许上传。
            runtime_log("ERROR", "TRANSCRIPTION_READ_FAILED", str(error), component="host.settings")
            grants = {}
        extensions = host.plugins.extensions(grants)
        extensions["roles"] = host.interactive_roles(extensions["roles"], snapshot)
        pacing = host.pacing.current
        return {"host_api": HOST_API_VERSION, "capabilities": sorted(CAPABILITIES), "fake": fake,
                "market_url": "/native/plugins/market/assets/project/index.html" if "market" in host.plugins.active else None,
                "app_version": distribution.version, "managed": bool(host.updates.session),
                "build_kind": "release" if (distribution.project / "version.txt").is_file() else "development",
                "platform": sysconfig.get_platform().replace("-", "_"),
                "model_ready": snapshot.status(DEFAULT_USE) == "ready", "model_config_error": snapshot.error,
                "default_model": snapshot.options[default_id].name if default_id in snapshot.options else None,
                "reply_poll_interval_ms": reply_poll_interval_ms, "reply_idle_poll_interval_ms": reply_idle_poll_interval_ms,
                "photo_max_bytes": image_inputs.MAX_IMAGE_BYTES,
                "split_chat_lines": pacing.split_lines, "timeline_gap_minutes": pacing.timeline_gap_minutes,
                "recording_max_bytes": RECORDING_MAX_BYTES, **extensions}

    @app.get("/native/settings/avatars")
    def avatar_versions():
        return {"versions": avatars.versions(host.store)}

    @app.get("/native/settings/avatars/{owner}")
    def avatar(owner: avatars.Owner):
        return Response(avatars.read(host.store, owner), media_type="image/png",
                        headers={"Cache-Control": "no-store"})

    @app.put("/native/settings/avatars/{owner}")
    def update_avatar(owner: avatars.Owner, body: avatars.AvatarUpdate, request: Request):
        operation = operation_for(request, owner.hex if isinstance(owner, UUID) else None)

        def save():
            result = avatars.save(host.store, operation.session, body.photo, host.photo_max_pixels)
            return {"operation_id": operation.id, **result, "model_calls": 0}

        return host.operate(operation, save, serial=False, replay=True)

    @app.get("/native/settings/appearance")
    def get_appearance():
        return appearance.read(host.store)

    @app.get("/native/settings/appearance/background/{owner}")
    def background(owner: appearance.Owner):
        return Response(appearance.background(host.store, owner), media_type="image/webp",
                        headers={"Cache-Control": "no-store"})

    @app.put("/native/settings/appearance")
    def update_appearance(body: appearance.Update, request: Request):
        operation = operation_for(request, body.session)

        def save():
            result = appearance.save(host.store, body, host.photo_max_pixels, background_max_edge)
            return {"operation_id": operation.id, **result, "model_calls": 0}

        return host.operate(operation, save, serial=False, replay=True)

    @app.get("/native/settings/sidebar")
    def sidebar():
        return {"pinned": host.sidebar.read()}

    @app.put("/native/settings/sidebar")
    def pin_page(body: SidebarUpdate, request: Request):
        operation = operation_for(request)

        def save():
            plugin = host.plugins.active.get(body.page)
            if not plugin or not plugin.manifest.frontend:
                raise HostError("sidebar_page_missing", "此插件当前没有可打开的页面", 404)
            pinned = host.sidebar.save(body)
            host.event(operation.id, "host", "sidebar_updated", body.model_dump())
            return {"pinned": pinned, "operation_id": operation.id, "model_calls": 0}

        return host.operate(operation, save, serial=False, replay=True)

    @app.put("/native/settings/transcriptions/{provider}")
    def set_transcription_upload(provider: str, body: TranscriptionUpdate, request: Request):
        operation = operation_for(request)

        def save():
            _, spec = host.transcriber(provider)
            if not spec.upload_target:
                raise HostError("transcriber_local", "此转写提供方无需上传授权", 409)
            if body.upload_target != spec.upload_target:
                raise HostError("transcription_target_changed", "接收方已变化，请刷新后重新选择", 409)
            host.transcriptions.save(provider, body)
            return {"operation_id": operation.id, "provider": provider, "upload_target": spec.upload_target,
                    "upload_allowed": body.allowed, "model_calls": 0}

        return host.operate(operation, save, serial=False, replay=True)

    @app.get("/native/settings/chat-pacing")
    def chat_pacing_settings():
        return host.pacing.view()

    @app.put("/native/settings/chat-pacing")
    def save_chat_pacing(body: PacingUpdate, request: Request):
        operation = operation_for(request)
        return host.operate(operation, lambda: {"operation_id": operation.id, **host.pacing.save(body),
                                               "model_calls": 0}, serial=False, replay=True)

    @app.get("/native/settings/model")
    def basic_model():
        with host.chat_model_lock:
            return host.models.basic_view()

    @app.put("/native/settings/model")
    def save_basic_model(body: BasicModelUpdate, request: Request):
        operation = operation_for(request)
        def save():
            with host.chat_model_lock:
                result = host.models.save_basic(body, host.store.chat_model_references)
            host.event(operation.id, "host", "model_config_saved", {"action": "save_basic", **result})
            return {"operation_id": operation.id, **result, "model_calls": 0}
        return host.operate(operation, save, replay=True)

    @app.get("/native/settings/chat-prompt")
    def chat_prompt():
        return host.chat_prompt.view()

    @app.put("/native/settings/chat-prompt")
    def save_chat_prompt(body: PromptUpdate, request: Request):
        operation = operation_for(request)
        return host.operate(operation, lambda: {"operation_id": operation.id, "revision": host.chat_prompt.save(body),
                                               "model_calls": 0}, replay=True)

    @app.get("/native/model-config")
    def model_config():
        return host.models.snapshot().view()

    @app.post("/native/model-config")
    def configure_model(body: ConfigChange, request: Request):
        operation = operation_for(request)
        return host.operate(operation, lambda: host.change_models(operation, body), replay=True)

    @app.get("/native/model-config/test")
    def model_test_plan(model_id: RecordID, revision: Annotated[int, Query(ge=0)]):
        return host.models.test_plan(model_id, revision, host.model_test_max_output_tokens)

    @app.post("/native/model-config/connection-catalog")
    def connection_catalog(body: ConnectionCatalogRequest, request: Request):
        return host.connection_catalog(operation_for(request), body.connection_id, body.revision, test=body.mode == "test")

    @app.post("/native/model-config/test")
    def test_model(body: ModelTest, request: Request):
        operation = operation_for(request)
        return host.operate(operation, lambda: host.test_model(operation, body.model_id, body.revision), replay=True)

    @app.get("/native/sessions")
    def sessions():
        """返回所有伴侣和各自唯一时间线。"""
        return host.store.sessions()

    @app.post("/native/sessions", status_code=201)
    def new_session(body: NewSession, request: Request):
        """由 body 新建伴侣，使用 request 关联操作和结果。"""
        op = operation_for(request)
        return host.operate(op, lambda: {"operation_id": op.id, **host.store.create_session(body.name)}, replay=True)

    @app.delete("/native/sessions/{session}")
    def delete_session(session: UUID, request: Request):
        """永久删除 session 及其聊天媒体，使用 request 关联操作结果。"""
        op = operation_for(request, session.hex)
        return host.operate(op, lambda: host.delete_session(op), replay=True, serial=False)

    @app.patch("/native/sessions/{session}")
    def rename_session(session: UUID, body: NewSession, request: Request):
        """将 session 改为 body 的名称，通过 request 关联结果。"""
        op = operation_for(request, session.hex)
        return host.operate(op, lambda: host.rename_session(op, body.name), replay=True)

    @app.get("/native/sessions/{session}/messages")
    def history(session: UUID, response: Response, query: Annotated[HistoryRead, Query()]):
        """根据 query 返回 session 历史，在 response 中给出可选续页游标。"""
        host._session(session.hex)
        display = query.view == "display"
        if query.before or query.after or query.limit is not None:
            try:
                page = host.store.history_page(session.hex, display=display, **query.filters())
            except LookupError as error:
                raise HostError("message_cursor_missing", str(error), 404) from error
            if page["next_cursor"] is not None:
                response.headers["X-Next-Cursor"] = page["next_cursor"]
            rows = page["items"]
        else:
            rows = host.store.history(session.hex, display=display)
        return host.display_messages(rows) if display else rows

    @app.get("/native/sessions/{session}/messages/{message}")
    def read_message(session: UUID, message: UUID, view: Literal["stored", "display", "speech"] = "stored"):
        """读取 session 中的 message，根据 view 返回正式记录或派生内容。"""
        rows = host.store.history(session.hex, message.hex, display=view == "display")
        if not rows:
            raise HostError("message_missing", "消息已删除或不存在", 404)
        if view == "display":
            return host.display_messages(rows)[0]
        return rows[0] if view == "stored" else host.render(rows[0], view)

    @app.post("/native/sessions/{session}/messages")
    def send(session: UUID, body: SynchronousSend, request: Request):
        """在 session 用 body 的原生角色和文字发送，request 关联幂等操作。"""
        op = operation_for(request, session.hex)
        request.state.send_operation, request.state.quote_id = op, body.quote_id
        return host.send_synchronous(op, body.text, body.role, expect_basic=body.expect_basic, reply_to=body.quote_id, image_ref=body.image_ref(host))

    @app.post("/native/sessions/{session}/inputs", status_code=202)
    def accept_input(session: UUID, body: InteractiveInput, request: Request):
        op = operation_for(request, session.hex)
        request.state.send_operation, request.state.quote_id = op, body.quote_id
        return host.interactive.accept(op, text=body.text, role=body.role,
                                       expect_interactive=body.expect_interactive, reply_to=body.quote_id, image_ref=body.image_ref(host))

    @app.get("/native/event-turns")
    def event_settings():
        return host.event_turns.state()

    @app.post("/native/event-turns")
    def set_event_settings(body: EventSetting, request: Request):
        op = operation_for(request, body.session_id.hex if body.session_id else None)

        def apply():
            if body.model_fields_set == {"paused"} and body.paused is not None:
                host.event_turns.pause(body.paused)
            elif body.model_fields_set == {"resident"} and body.resident is not None:
                host.event_turns.set_resident(body.resident)
            elif body.model_fields_set == {"session_id", "message_id"} and body.session_id and body.message_id:
                host.event_turns.mark_read(body.session_id.hex, body.message_id.hex)
            else:
                raise HostError("event_control_invalid", "每次只能更改一项设置或确认一条已读消息", 422)
            return host.event_turns.state()

        return host.operate(op, apply, serial=False, replay=True)

    @app.post("/native/sessions/{session}/event-turns/{plugin}")
    def event_permission(session: UUID, plugin: str, body: EventPermission, request: Request):
        if body.action == "preview":
            return host.event_turns.control(session.hex, plugin, body)
        op = operation_for(request, session.hex)
        def apply():
            host.event_turns.control(session.hex, plugin, body)
            # 操作详情是同伴侣下多个扩展共享的审计记录，不持久化授权凭据。
            return {"action": body.action, "jobs": body.jobs, "plugin": plugin}

        receipt = host.operate(op, apply, serial=False, replay=True)
        if receipt != {"action": body.action, "jobs": body.jobs, "plugin": plugin}:
            raise HostError("operation_conflict", "此编号已用于其他授权操作", 409)
        return {"grants": host.event_turns.grants(host.plugins.active[plugin], session.hex),
                "preview": None, "paused": host.event_turns.paused()}

    @app.get("/native/sessions/{session}/reply-state")
    def reply_state(session: UUID):
        return host.interactive.state(session.hex)

    @app.post("/native/sessions/{session}/reply-resumptions", status_code=202)
    def resume_reply(session: UUID, body: ReplyResumption, request: Request):
        op = operation_for(request, session.hex)
        return host.interactive.accept(op, previous=body.previous_reply_operation_id.hex)

    @app.post("/native/sessions/{session}/transcriptions/{provider}")
    async def transcribe(session: UUID, provider: str, request: Request, upload_target: str | None = None,
                         confirm_upload: Literal["true", "false"] = "false"):
        if any(len(request.query_params.getlist(key)) > 1 for key in ("upload_target", "confirm_upload")):
            raise HostError("transcription_query_invalid", "录音授权参数重复", 422)
        op = operation_for(request, session.hex)
        mime = request.headers.get("Content-Type", "").partition(";")[0].strip().lower()
        if mime not in RECORDING_TYPES:
            raise HostError("recording_format", "录音须为 WebM 或 WAV", 415)
        audio = bytearray()
        async for chunk in request.stream():
            if len(audio) + len(chunk) > RECORDING_MAX_BYTES:
                raise HostError("recording_too_large", "录音超过 8 MiB", 413)
            audio.extend(chunk)
        if not audio:
            raise HostError("recording_empty", "录音为空", 422)

        def submit():
            return host.transcribe(op, provider, bytes(audio), mime, upload_target=upload_target,
                                   confirm_upload=confirm_upload == "true")

        return await run_in_threadpool(host.operate, op, submit, cancellable=True, serial=False)

    @app.post("/native/sessions/{session}/turn-preview")
    def preview(session: UUID, body: TurnPreview):
        """以 body 的文字及角色预览 session 中的回合组装。"""
        return host.preview(session.hex, body.text, body.role, body.assembly, body.delivery, reply_to=body.quote_id, image_ref=body.image_ref(host))

    @app.get("/native/sessions/{session}/turn-policy")
    def turn_policy(session: UUID):
        return host.turn_policy(session.hex)

    @app.get("/native/sessions/{session}/chat-model")
    def chat_model(session: UUID):
        return host.chat_model(session.hex)

    @app.put("/native/sessions/{session}/chat-model")
    def select_chat_model(session: UUID, body: ChatModelSelection, request: Request):
        op = operation_for(request, session.hex)
        return host.operate(op, lambda: host.select_chat_model(op, body), replay=True, serial=False)

    @app.put("/native/sessions/{session}/turn-policy")
    def select_turn_policy(session: UUID, body: PolicySelection, request: Request):
        op = operation_for(request, session.hex)
        return host.operate(op, lambda: host.select_turn_policy(op, body), replay=True, serial=False)

    @app.get("/native/turn-catalog")
    def turn_catalog(session: UUID | None = None, role: str = "native", delivery: Literal["synchronous","interactive"] = "synchronous"):
        return host.turn_catalog(session.hex if session else None, role, delivery)

    @app.get("/native/sessions/{session}/material-sources")
    def material_sources(session: UUID, role: str = "native"):
        return host.material_sources(session.hex, role)

    @app.post("/native/plugins/{name}/images")
    async def import_image(name: str, request: Request, filename: Annotated[str, Query(min_length=1, max_length=255)],
                           session_id: UUID | None = None):
        session = session_id.hex if session_id else None
        if session:
            host._session(session)
        op = operation_for(request, session)
        library, ctx = image_inputs.provider(host, name, session, operation=op.id)
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > image_inputs.MAX_IMAGE_BYTES:
                raise HostError("image_too_large", "图片超过 8 MiB", 413)
            data.extend(chunk)
        def save():
            result = library.import_file(ctx, filename, bytes(data))
            return {"operation_id": op.id, "result": result}
        return await run_in_threadpool(host.operate, op, save, serial=False)

    @app.get("/native/plugins/{name}/images/{asset}/thumbnail")
    def image_thumbnail(name: str, asset: image_inputs.AssetID):
        library, ctx = image_inputs.provider(host, name, None)
        data, mime = library.thumbnail(ctx, asset)
        if mime not in MEDIA_TYPES["image"] or not isinstance(data, bytes):
            raise HostError("invalid_thumbnail", "预览格式无效", 422)
        return Response(data, media_type=mime, headers={"X-Content-Type-Options": "nosniff"})

    @app.get("/native/media/{media}")
    def read_media(media: UUID):
        """以保存的 MIME 返回 media 字节，找不到时返回 404。"""
        row = host.store.media(media.hex)
        if row is None:
            raise HostError("media_missing", "历史媒体不存在", 404)
        return Response(row["bytes"], media_type=row["mime"])

    @app.post("/native/media/{media}/play")
    def play_media(media: UUID, request: Request):
        """为实际开始播放的历史 media 记录独立 request 操作。"""
        op = operation_for(request)
        def play():
            if host.store.media(media.hex) is None:
                raise HostError("media_missing", "历史媒体不存在", 404)
            return {"operation_id": op.id, "media_id": media.hex}
        return host.operate(op, play)

    @app.get("/native/market")
    def market_snapshot():
        return market.snapshot()

    @app.post("/native/market/refresh")
    def refresh_market(request: Request):
        op = operation_for(request)
        result = host.operate(op, lambda: market.refresh(op), serial=False)
        return {**market.snapshot(), **result}

    @app.post("/native/market/install")
    def market_install(request: Request, body: Selection):
        op = operation_for(request)
        return host.operate(op, lambda: market.install(op, body), serial=False, cancellable=True)

    @app.get("/native/distribution/progress/{operation_id}")
    def progress(operation_id: UUID):
        return distribution.progress.get(operation_id.hex, {"received": 0, "total": None})

    @app.get("/native/updates")
    def update_status():
        return host.updates.status()

    @app.post("/native/updates/check")
    def update_check(request: Request):
        op = operation_for(request)
        return host.operate(op, lambda: host.updates.check(op), serial=False, cancellable=True)

    @app.post("/native/updates/download")
    def update_download(request: Request, body: DownloadUpdate):
        op = operation_for(request)
        return host.operate(op, lambda: host.updates.download(op, body.revision, body.version),
                            serial=False, cancellable=True)

    @app.post("/native/updates/restart")
    def update_restart(request: Request, body: RestartUpdate, tasks: BackgroundTasks):
        op = operation_for(request)
        result = host.operate(op, lambda: host.updates.restart(op, body.version), serial=False, cancellable=True)
        tasks.add_task(host.updates.close_window)
        return result

    @app.post("/native/updates/ready")
    def update_ready(request: Request):
        result = host.updates.confirm_ready(request.headers.get("X-Update-Session"))
        host.event_turns._desktop("desktop_settings")
        return result

    @app.get("/native/plugins")
    def plugins():
        """列出插件的已保存配置、当前运行版本、等待重启和诊断。"""
        return host.plugins.status()

    @app.post("/native/plugins", status_code=201)
    def install(request: Request, package: Annotated[UploadFile, File()],
                confirmation: Annotated[str | None, Form()] = None):
        """接收 multipart package，保存到插件包目录并记录 request 操作。"""
        op = operation_for(request)
        def save():
            try:
                manifest = host.plugins.install(package.file, op.id, confirmation)
            except (BadZipFile, OSError, ValueError) as error:
                raise HostError("invalid_package", "本地插件包或清单无效") from error
            return {"operation_id": op.id, "id": manifest.id, "version": manifest.version,
                    "host_api": manifest.host_api}
        return host.operate(op, save)

    @app.put("/native/plugins/{name}")
    def configure(name: str, body: Enable, request: Request):
        """为 name 保存 body 的启用配置，request 用于关联操作。"""
        return plugin_config(name, body.enabled, request)

    @app.delete("/native/plugins/{name}")
    def uninstall(name: str, request: Request):
        """为 name 排队卸载代码，通过 request 关联操作编号。"""
        return plugin_config(name, None, request)

    def plugin_config(name, enabled, request):
        op = operation_for(request)
        def save():
            try:
                host.plugins.configure(name, enabled)
                if not enabled:
                    host.event_turns.disabled(name)
            except LookupError as error:
                raise HostError("plugin_missing", str(error), 404) from error
            except ValueError as error:
                raise HostError("project_plugin", str(error), 409) from error
            return {"operation_id": op.id, "id": name, "enabled": enabled, "restart_required": True}
        return host.operate(op, save, serial=False)

    @app.get("/native/plugins/{name}/assets/{slot}/{path:path}", include_in_schema=False)
    def plugin_asset(name: str, slot: str, path: str):
        """从 name 当前运行 slot 读取编译后的前端 path。"""
        asset = host.plugins.frontend(name, slot, path)
        if asset is None:
            raise HostError("asset_missing", "插件前端资源不可用", 404)
        # 前端入口即使直接打开也运行在隔离沙箱。
        return FileResponse(asset, headers={"Content-Security-Policy": "sandbox allow-scripts; connect-src 'none'; "
                                                                          "base-uri 'none'; form-action 'none'"})

    @app.get("/native/sessions/{session}/pages/{name}")
    def page_state(session: UUID, name: str):
        """向宿主桥接返回 name 页面在 session 中可读的自有数据。"""
        return host.page_state(name, session.hex)

    @app.get("/native/plugins/{name}/page-data")
    def plugin_page_data(name: str, session_id: UUID | None = None, resource: str | None = None):
        return host.read_plugin_page(name, session_id.hex if session_id else None, resource)

    @app.post("/native/sessions/{session}/actions/{name}")
    def action(session: UUID, name: str, body: Invoke, request: Request):
        """在 session 对 body 的消息执行 name 动作，关联 request 操作。"""
        op = operation_for(request, session.hex)
        return host.operate(op, lambda: host.action(op, name, body.message_id.hex), replay=True)

    @app.post("/native/commands/{name}")
    def command(name: str, body: CommandRequest, request: Request):
        """以 request 指定的操作调用插件命令 name，目标和参数来自 body。"""
        op = operation_for(request, body.session_id.hex if body.session_id else None)
        message = body.message_id.hex if body.message_id else None
        owner, _, key = name.partition(".")
        plugin = host.plugins.active.get(owner)
        spec = plugin and plugin.registry.commands.get(key)
        control = bool(spec and spec.control)
        if body.confirm_basis and (not control or not (body.basis_summary or "").strip()):
            raise HostError("basis_required", "需要确认具体的会话操作", 422)
        return host.operate(op, lambda: host.command(op, name, body.arguments, message, confirm_basis=body.confirm_basis),
                            replay=True, cancellable=True, serial=not control)

    @app.get("/native/operations")
    def operations(response: Response, query: Annotated[OperationRead, Query()]):
        """按 query 筛选及分页返回操作摘要，在 response 中携带续页游标。"""
        try:
            filters = query.filters()
            page = host.store.operation_page(summary=filters.pop("view") == "summary", **filters)
        except LookupError as error:
            raise HostError("operation_cursor_missing", "操作游标不存在", 404) from error
        if page["next_cursor"] is not None:
            response.headers["X-Next-Cursor"] = page["next_cursor"]
        return page["items"]

    @app.get("/native/usage")
    def usage(query: Annotated[UsageQuery, Query()]):
        """按 query 返回逐调用账本、完整筛选合计和续页游标。"""
        return host.store.usage_page(**query.filters())

    @app.get("/native/events")
    def events(query: Annotated[EventQuery, Query()]):
        """按 query 返回诊断增量和继续读取所需的序号。"""
        return host.store.event_page(**query.filters())

    @app.get("/native/logs")
    def logs(query: Annotated[LogQuery, Query()]):
        """按限定范围读取结构化日志摘要。"""
        return host.store.log_page(**query.filters())

    @app.get("/native/logs/tags")
    def log_tags(scope: Annotated[LogScope, Query()]):
        """返回范围内有记录的日志标签。"""
        return host.store.list_log_tags(**scope.filters())

    @app.get("/native/logs/{ordinal}")
    def log_detail(ordinal: LogOrdinal, scope: Annotated[LogScope, Query()]):
        record = host.store.read_log(ordinal, **scope.filters())
        if record is None:
            raise HostError("log_missing", "日志不存在或不在查询范围内", 404)
        return record

    @app.get("/native/tool-calls")
    def tool_calls(query: Annotated[ToolRead, Query()]):
        """按 query 返回工具执行记录和由插件派生的历史卡片。"""
        if not query.operation_id and not query.session_id:
            raise HostError("tool_scope_required", "必须指定操作或会话", 422)
        filters = query.filters()
        reader = host.store.tool_page if filters.pop("view") == "stored" else host.tool_page
        return reader(**filters)

    @app.get("/native/operations/{operation}/call")
    def read_call(operation: UUID, owner: str, call_id: str):
        """返回 operation 中由 owner 与 call_id 定位的调用，缺失返回 404。"""
        result = host.store.read_call(operation.hex, owner, call_id)
        if result is None:
            raise HostError("call_missing", "调用不存在", 404)
        return result

    @app.get("/native/operations/{operation}/state")
    def operation_state(operation: UUID):
        """查询 operation 的运行状态、已提交结果和可用停止控制。"""
        return host.operation_state(operation.hex)

    @app.post("/native/operations/{operation}/cancel", status_code=202)
    def cancel(operation: UUID):
        """请求 operation 合作停止，返回该操作的实际当前状态。"""
        return host.request_cancel(operation.hex)

    @app.post("/native/operations/{operation}/desktop-events", status_code=204, response_class=Response)
    def desktop_event(operation: UUID, body: DesktopEvent):
        """把 body 的桌面事件关联到既有 operation，返回 204。"""
        if not host.store.has_operation(operation.hex):
            raise HostError("operation_missing", "操作不存在", 404)
        host.event(operation.hex, "desktop", body.name, {"id": body.item.hex}, emitter="desktop")
        return Response(status_code=204)

    @app.get("/native/operations/{operation}")
    def read_operation(operation: UUID, view: Literal["full", "summary"] = "full"):
        """返回 operation 的终态、事件、费用明细和合计。"""
        reader = host.store.operation_summary if view == "summary" else host.store.operation
        record = reader(operation.hex)
        if record is None:
            raise HostError("operation_missing", "操作不存在", 404)
        return record

    return app
