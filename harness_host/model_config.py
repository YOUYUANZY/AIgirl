"""归属宿主的模型目录、用途绑定与实例配置。"""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from tomllib import load
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import uuid4
from dataclasses import dataclass

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator
from tomlkit import dumps

from .errors import HostError
from .logs import runtime_log
from .models import CompatibleChatFactory, model_factory, read_model_key
from .native_settings import InstanceCredentials
from .visual_inputs import photo_input
from .reasoning import Protocol, ReasoningCapability, effective_reasoning, reasoning_protocol, reasoning_view
from .sdk import GENERATION_FIELDS, Model, ModelUse, VisionInput


DEFAULT_USE = "default_chat"
BOOT_MODEL = "configured"
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
Key = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,32}(?:\.[a-z0-9_]{1,32})?$")]
RecordID = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
PositiveInt = Annotated[int, Field(strict=True, gt=0)]


def api_address(value):
    try:
        address = urlsplit(value)
        address.port
        if (address.scheme not in {"http", "https"} or not address.hostname or address.username is not None
                or "?" in value or "#" in value or "\\" in value or any(c.isspace() for c in value)):
            raise ValueError
    except ValueError as error:
        raise ValueError("API 根地址须为不含凭据、查询和片段的 HTTP(S) 地址") from error
    return value.rstrip("/")


class ConfigRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")


ApiAddress = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048), AfterValidator(api_address)]


class Connection(ConfigRecord):
    name: Text
    base_url: ApiAddress
    api_key_env: Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")]
    timeout_seconds: PositiveInt
    reasoning_protocol: Protocol = "auto"

    def protocol_for(self, provider_model: str) -> Protocol:
        return reasoning_protocol(self.base_url, self.reasoning_protocol, provider_model)


class Registration(ConfigRecord):
    name: Text
    connection_id: RecordID
    provider_model: Text
    max_output_tokens: PositiveInt | None = None
    context_window_tokens: PositiveInt | None = None
    tools: Annotated[bool, Field(strict=True)] = False
    reasoning: ReasoningCapability | None = None
    vision: VisionInput | None = None


class SavedConfig(ConfigRecord):
    revision: Annotated[int, Field(strict=True, ge=0)] = 0
    connections: dict[RecordID, Connection] = Field(default_factory=dict)
    models: dict[RecordID, Registration] = Field(default_factory=dict)
    bindings: dict[Key, Key | Literal[""]] = Field(default_factory=dict)
    companion_models: list[Key] = Field(default_factory=list)


class Change(ConfigRecord):
    revision: Annotated[int, Field(strict=True, ge=0)]


class BasicModelUpdate(Change):
    base_url: ApiAddress
    model: Text
    timeout_seconds: PositiveInt
    reasoning_protocol: Protocol = "auto"
    tools: Annotated[bool, Field(strict=True)]
    api_key: SecretStr | None = None
    vision: VisionInput | None = None

    @field_validator("api_key")
    @classmethod
    def valid_key(cls, key):
        if key is not None and (not key.get_secret_value() or
                                any(not 33 <= ord(c) <= 126 for c in key.get_secret_value())):
            raise ValueError("API Key 须为非空的可打印 ASCII 字符")
        return key


class SaveConnection(Change):
    action: Literal["save_connection"]
    id: RecordID | None = None
    connection: Connection


class SaveModel(Change):
    action: Literal["save_model"]
    id: RecordID | None = None
    model: Registration


class DeleteRegistration(Change):
    action: Literal["delete_connection", "delete_model"]
    id: RecordID


class BindModel(Change):
    action: Literal["bind"]
    use_id: Key
    model_id: Key | None


class SaveCompanionModels(Change):
    action: Literal["save_companion_models"]
    model_ids: list[Key]


ConfigChange = Annotated[SaveConnection | SaveModel | DeleteRegistration | BindModel | SaveCompanionModels,
                         Field(discriminator="action")]


@dataclass(frozen=True)
class Option:
    name: str
    source: str
    model: Model

    def describe(self, model_id):
        return {"id": model_id, "name": self.name, "source": self.source, "available": self.model.available,
                "kind": "chat", "vision": self.model.vision.model_dump() if self.model.vision else None,
                "capabilities": sorted(self.model.capabilities), "limits": self.model.limits}


@dataclass(frozen=True)
class ModelSnapshot:
    saved: SavedConfig
    uses: dict[str, tuple[str, ModelUse]]
    options: dict[str, Option]
    boot: Model
    error: bool

    def selected(self, use_id):
        if self.error:
            return ""
        return self.saved.bindings.get(use_id, BOOT_MODEL if use_id == DEFAULT_USE and self.boot.available else "")

    def matches(self, use_id, option):
        return self.uses[use_id][1].capabilities <= option.model.capabilities

    def status(self, use_id):
        if self.error:
            return "unavailable"
        model_id = self.selected(use_id)
        if not model_id:
            return "unconfigured"
        option = self.options.get(model_id)
        if option is None or not option.model.available:
            return "unavailable"
        return "ready" if self.matches(use_id, option) else "incompatible"

    def resolve(self, use_id, *, preview=False):
        if use_id not in self.uses:
            raise HostError("model_use_missing", "模型用途当前不可用", 404)
        model_id = self.selected(use_id)
        status = self.status(use_id)
        if status == "ready":
            return model_id, self.options[model_id].model
        if preview:
            return model_id or BOOT_MODEL, Model(self.boot.factory, False)
        if self.error:
            raise HostError("model_config_invalid", "请修复实例模型配置文件后重启", 409)
        if use_id == DEFAULT_USE and status == "unconfigured":
            raise HostError("model_configuration", "请先配置默认聊天模型", 409)
        raise HostError(f"model_use_{status}", f"请检查用途「{self.uses[use_id][1].title}」的模型绑定", 409)

    def companion_ids(self):
        default = self.selected(DEFAULT_USE)
        pinned = self.saved.companion_models
        return [default, *pinned] if default and default not in pinned else list(pinned)

    def reasoning(self, model_id):
        entry = self.saved.models.get(model_id)
        if entry is None:
            return reasoning_view(None, "compatible")
        conn = self.saved.connections[entry.connection_id]
        return reasoning_view(entry.reasoning, conn.protocol_for(entry.provider_model), entry.provider_model)

    def chat_option(self, model_id):
        item = self.options.get(model_id)
        entry = self.saved.models.get(model_id)
        connection = self.saved.connections[entry.connection_id].name if entry else None
        return {"id": model_id, "name": item.name if item else model_id, "connection": connection,
                "available": bool(item and item.model.available and not self.error),
                "interactive": bool(item and item.model.available and "tools" in item.model.capabilities),
                "vision": item.model.vision.model_dump() if item and item.model.vision else None,
                "photo_input": photo_input(item.model.vision, can_read="tools" in item.model.capabilities,
                                           window_tokens=item.model.limits.get("context_window_tokens")) if item else None,
                "reasoning": self.reasoning(model_id)}

    def view(self):
        uses = []
        for use_id, (owner, spec) in self.uses.items():
            uses.append({"id": use_id, "owner": owner, "title": spec.title, "kind": "chat",
                         "capabilities": sorted(spec.capabilities), "status": self.status(use_id),
                         "model_id": self.selected(use_id) or None,
                         "candidates": [key for key, item in self.options.items()
                                        if item.model.available and self.matches(use_id, item)]})
        dormant = [{"id": key, "model_id": value} for key, value in self.saved.bindings.items()
                   if key not in self.uses and value]
        models = []
        for key, item in self.options.items():
            entry = self.saved.models.get(key)
            details = entry.model_dump() if entry else {}
            if entry:
                connection = self.saved.connections[entry.connection_id]
                details["effective_protocol"] = connection.protocol_for(entry.provider_model)
            models.append({**details, **item.describe(key), "reasoning_status": self.reasoning(key)["status"]})
        return {"revision": self.saved.revision, "error": "model_config_invalid" if self.error else None,
                "companion_models": self.saved.companion_models,
                "connections": [{"id": key, **value.model_dump()} for key, value in self.saved.connections.items()],
                "models": models, "uses": uses, "inactive_bindings": dormant}


class ModelCatalog:
    """写入由宿主操作锁串行化，读者取得完整配置快照。"""

    def __init__(self, path: Path, project: Path, boot: Model, plugins, *, fake=False, startup=None, anthropic_limit=None):
        self.anthropic_limit = anthropic_limit
        self.path, self.project, self.boot, self.plugins, self.fake = path, project, boot, plugins, fake
        self.startup = startup or {}
        self.credentials = InstanceCredentials(path.parent, project)
        self._reply_snapshots = {}
        saved, self.error = SavedConfig(), False
        try:
            with path.open("rb") as file:
                loaded = SavedConfig.model_validate(load(file))
            if any(item.connection_id not in loaded.connections for item in loaded.models.values()):
                raise ValueError("模型引用不存在的连接")
            saved = loaded
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as error:
            self.error = True
            runtime_log("ERROR", "MODEL_CONFIG_INVALID", "实例模型配置无法读取", component="host.models",
                        path=str(path), error_type=type(error).__name__)
        self._current = saved, self._managed(saved)
        if not self.error:
            self.credentials.recover(saved.connections.values())

    def _settings(self, saved, model_id):
        model = saved.models[model_id]
        connection = saved.connections[model.connection_id]
        settings = {**connection.model_dump(), "name": model.provider_model, "max_output_tokens": model.max_output_tokens}
        if model.max_output_tokens is None and connection.protocol_for(model.provider_model) == "anthropic":
            settings.update(max_output_tokens=self.anthropic_limit, anthropic_default=True)
        return settings

    def _factory(self, settings, *, single_request=False):
        root = self.credentials.directory(settings["base_url"], settings["api_key_env"])
        return model_factory(root, settings, self.fake, single_request=single_request, instance_key=root != self.project)

    def _managed(self, saved, previous=None):
        old_saved, old_managed = previous or (SavedConfig(), {})
        managed = {}
        for key, entry in saved.models.items():
            if (entry == old_saved.models.get(key)
                    and saved.connections[entry.connection_id] == old_saved.connections.get(entry.connection_id)):
                managed[key] = old_managed[key]
                continue
            settings = self._settings(saved, key)
            vision = entry.vision and entry.vision.for_endpoint(settings["base_url"], entry.provider_model)
            factory = self._factory(settings)
            managed[key] = Option(entry.name, "managed", Model(
                factory, limits={"max_output_tokens": settings["max_output_tokens"],
                                 "context_window_tokens": entry.context_window_tokens},
                capabilities=frozenset({"tools"}) if entry.tools else frozenset(), source=str(self.path),
                generation=GENERATION_FIELDS, vision=vision))
        return managed

    def release(self, model):
        if isinstance(model.factory, CompatibleChatFactory):
            try:
                model.factory.close()
            except Exception as error:
                runtime_log("WARNING", "MODEL_CLIENT_CLOSE_FAILED", "模型传输未正常关闭",
                            component="host.models", error_type=type(error).__name__)

    def close(self):
        self.release(self.boot)
        for item in self._current[1].values():
            self.release(item.model)

    def hold_reply(self, operation, snapshot):
        self._reply_snapshots[operation] = snapshot

    def release_reply(self, operation):
        snapshot = self._reply_snapshots.pop(operation, None)
        if snapshot and snapshot.saved.revision != self._current[0].revision:
            self._retire_unused(snapshot.saved, snapshot.options)

    def _retire_unused(self, previous, options):
        saved, current = self._current
        retained = list(self._reply_snapshots.values())
        for key, item in options.items():
            if item.source == "managed" and item is not current.get(key) and not any(
                    item is snapshot.options.get(key) for snapshot in retained):
                self.release(item.model)
        configs = [saved, *(snapshot.saved for snapshot in retained)]
        live_dirs = {self.credentials.directory(c.base_url, c.api_key_env)
                     for config in configs for c in config.connections.values()}
        old_dirs = {self.credentials.directory(c.base_url, c.api_key_env) for c in previous.connections.values()}
        for directory in old_dirs - live_dirs - {self.project}:
            self.credentials.discard(directory)

    def snapshot(self):
        saved, managed = self._current
        uses = {DEFAULT_USE: ("host", ModelUse("默认聊天"))}
        options = dict(managed)
        if self.boot.available:
            options[BOOT_MODEL] = Option("本地假模型" if self.fake else "启动配置模型", "startup", self.boot)
        for owner, plugin in self.plugins.active.items():
            uses.update({f"{owner}.{key}": (owner, use) for key, use in plugin.registry.model_uses.items()})
            options.update({f"{owner}.{key}": Option(model.title or key, "plugin", model)
                            for key, model in plugin.registry.models.items() if model.shared})
        return ModelSnapshot(saved, uses, options, self.boot, self.error)

    def test_plan(self, model_id, revision, token_limit):
        saved, managed = self._current
        if revision != saved.revision:
            raise HostError("model_config_conflict", "模型配置已更新，请重新载入", 409)
        if self.error or type(token_limit) is not int or token_limit < 1:
            raise HostError("model_test_unavailable", "请检查宿主的模型测试配置", 409)
        if model_id not in managed:
            raise HostError("model_missing", "测试需要已保存的模型登记", 404)
        entry = saved.models[model_id]
        settings = self._settings(saved, model_id)
        cap = min(token_limit, settings["max_output_tokens"] or token_limit)
        protocol = saved.connections[entry.connection_id].protocol_for(entry.provider_model)
        reasoning = effective_reasoning(reasoning_view(entry.reasoning, protocol, entry.provider_model), None)
        return {"model_id": model_id, "revision": revision, "model": entry.provider_model,
                "base_url": settings["base_url"], "effective_protocol": protocol,
                "text": "请只回复 OK。", "max_output_tokens": cap,
                "timeout_seconds": settings["timeout_seconds"], "max_calls": 1, "fake": self.fake,
                **({"reasoning": reasoning} if reasoning else {}),
                "estimated_cost_usd": "0" if self.fake else None}

    def connection(self, connection_id, revision):
        saved, _ = self._current
        if self.error:
            raise HostError("model_config_invalid", "请修复实例模型配置文件后重启", 409)
        if revision != saved.revision:
            raise HostError("model_config_conflict", "模型配置已更新，请重新载入", 409)
        if connection_id not in saved.connections:
            raise HostError("connection_missing", "连接不存在", 404)
        return saved.connections[connection_id]

    def test_model(self, plan):
        saved, managed = self._current
        model_id = plan["model_id"]
        settings = {**self._settings(saved, model_id), "max_output_tokens": plan["max_output_tokens"], "anthropic_default": False}
        spec = managed[model_id].model
        return Model(self._factory(settings, single_request=True),
                     limits={**spec.limits, "max_output_tokens": plan["max_output_tokens"]}, source=spec.source,
                     generation=spec.generation)

    def _editable(self, revision):
        if self.error:
            raise HostError("model_config_invalid", "请修复实例模型配置文件后重启", 409)
        snapshot = self.snapshot()
        if revision != snapshot.saved.revision:
            raise HostError("model_config_conflict", "模型配置已更新，请重新载入", 409)
        return snapshot

    def _basic_values(self, snapshot):
        saved = snapshot.saved
        entry = saved.models.get(snapshot.selected(DEFAULT_USE))
        if entry:
            connection = saved.connections[entry.connection_id]
            return connection.base_url, connection.api_key_env, entry.provider_model, entry.tools, connection.reasoning_protocol
        return ((self.startup.get("base_url") or "").rstrip("/"), self.startup.get("api_key_env"),
                self.startup.get("name", ""), self.startup.get("tools", False), self.startup.get("reasoning_protocol", "auto"))

    def _has_key(self, url, key_name):
        if not key_name:
            return False
        root = self.credentials.directory(url, key_name)
        return bool(read_model_key(root, key_name, instance=root != self.project))

    def basic_view(self):
        snapshot = self.snapshot()
        url, key_name, model, tools, protocol = self._basic_values(snapshot)
        active = snapshot.options.get(snapshot.selected(DEFAULT_USE))
        entry = snapshot.saved.models.get(snapshot.selected(DEFAULT_USE))
        timeout = snapshot.saved.connections[entry.connection_id].timeout_seconds if entry else self.startup.get("timeout_seconds")
        return {"revision": snapshot.saved.revision, "base_url": url, "model": model, "tools": tools, "timeout_seconds": timeout,
                "reasoning_protocol": protocol,
                "effective_protocol": reasoning_protocol(url, protocol, model) if url and model else None,
                "vision": active.model.vision.model_dump() if active and active.model.vision else None,
                "has_key": self._has_key(url, key_name),
                "connection_id": entry.connection_id if entry else None, "default_model": active.name if active else None,
                "error": snapshot.error}

    def save_basic(self, update, references):
        snapshot = self._editable(update.revision)
        saved = snapshot.saved.model_copy(deep=True)
        selected = snapshot.selected(DEFAULT_USE)
        entry = saved.models.get(selected)
        old_url, key_name, old_model, _, old_protocol = self._basic_values(snapshot)
        if update.api_key is None and (old_url != update.base_url or not self._has_key(old_url, key_name)):
            raise HostError("credential_required", "请输入此 API 地址的密钥", 422)
        old_connection = saved.connections[entry.connection_id] if entry else None
        protocol = update.reasoning_protocol
        if "reasoning_protocol" not in update.model_fields_set and old_url == update.base_url:
            protocol = old_protocol
        if update.api_key is not None:
            key_name = self.credentials.stage(update.base_url, update.api_key)
        try:
            if old_connection and old_url == update.base_url:
                connection = old_connection.model_copy(update={"api_key_env": key_name, "timeout_seconds": update.timeout_seconds,
                                                                "reasoning_protocol": protocol})
            else:
                connection = Connection(name="基础 API", base_url=update.base_url, api_key_env=key_name,
                                        timeout_seconds=update.timeout_seconds, reasoning_protocol=protocol)
            model_id = selected if entry else uuid4().hex
            pinned = selected and references(selected)
            shared_model = (selected in saved.companion_models or pinned or
                            any(v == selected for k, v in saved.bindings.items() if k != DEFAULT_USE))
            old_vision = snapshot.options[selected].model.vision if selected in snapshot.options else None
            requested = update.vision if "vision" in update.model_fields_set else old_vision
            vision = requested and requested.for_endpoint(update.base_url, update.model)
            if entry and shared_model and (connection != old_connection or old_model != update.model
                                           or entry.tools != update.tools or entry.vision != vision):
                model_id = uuid4().hex
            if pinned and selected != model_id and selected not in saved.companion_models:
                saved.companion_models.append(selected)
            shared_connection = entry and any(k != model_id and m.connection_id == entry.connection_id for k, m in saved.models.items())
            connection_id = (entry.connection_id if entry and (connection == old_connection or not shared_connection)
                             else uuid4().hex)
            saved.connections[connection_id] = connection
            model = Registration(name=update.model, provider_model=update.model, tools=update.tools, connection_id=connection_id)
            if entry and old_model == update.model and old_url == update.base_url:
                model = entry.model_copy(update={"tools": update.tools, "connection_id": connection_id})
            elif selected == BOOT_MODEL and old_model == update.model and old_url == update.base_url:
                model = model.model_copy(update={k: self.startup[k] for k in ("max_output_tokens", "context_window_tokens")
                                                 if self.startup.get(k) is not None})
            saved.models[model_id] = model.model_copy(update={"vision": vision})
            saved.bindings[DEFAULT_USE] = model_id
            return self._publish(saved, snapshot, references, model_id)
        except Exception:
            if update.api_key is not None:
                self.credentials.discard(self.credentials.directory(update.base_url, key_name))
            raise

    def change(self, change, references):
        snapshot = self._editable(change.revision)
        saved = snapshot.saved.model_copy(deep=True)
        target = getattr(change, "id", None)
        if change.action == "save_connection":
            if target is not None and target not in saved.connections:
                raise HostError("connection_missing", "连接不存在", 404)
            target = target or uuid4().hex
            if target in saved.connections and saved.connections[target].base_url != change.connection.base_url:
                for entry in saved.models.values():
                    if entry.connection_id == target:
                        entry.vision = None
            saved.connections[target] = change.connection
        elif change.action == "save_model":
            if target is not None and target not in saved.models:
                raise HostError("model_missing", "模型不存在", 404)
            if change.model.connection_id not in saved.connections:
                raise HostError("connection_missing", "连接不存在", 404)
            target = target or uuid4().hex
            entry = change.model
            vision = entry.vision and entry.vision.for_endpoint(saved.connections[entry.connection_id].base_url, entry.provider_model)
            saved.models[target] = entry.model_copy(update={"vision": vision})
        elif change.action == "delete_connection":
            if target not in saved.connections:
                raise HostError("connection_missing", "连接不存在", 404)
            models = [model.name for model in saved.models.values() if model.connection_id == target]
            if models:
                raise HostError("connection_in_use", "仍有模型使用该连接：" + "、".join(models), 409)
            del saved.connections[target]
        elif change.action == "delete_model":
            if target not in saved.models:
                raise HostError("model_missing", "模型不存在", 404)
            uses = [snapshot.uses[key][1].title if key in snapshot.uses else key
                    for key, value in saved.bindings.items() if value == target]
            if uses:
                raise HostError("model_in_use", "仍有用途使用该模型：" + "、".join(uses), 409)
            if target in saved.companion_models:
                raise HostError("model_in_use", "请先从主伴侣可选模型中移除该模型", 409)
            del saved.models[target]
        elif change.action == "save_companion_models":
            new_ids = change.model_ids
            if len(set(new_ids)) != len(new_ids):
                raise HostError("chat_model_duplicate", "候选模型不能重复", 422)
            if any(not snapshot.chat_option(model_id)["available"]
                   for model_id in set(new_ids) - set(saved.companion_models)):
                raise HostError("model_missing", "新增的候选模型当前不可用", 409)
            saved.companion_models = new_ids
        elif change.action == "bind":
            target, model_id = change.use_id, change.model_id
            if target not in snapshot.uses:
                if model_id is not None or target not in saved.bindings:
                    raise HostError("model_use_missing", "用途当前不可用", 404)
                del saved.bindings[target]
            elif model_id is None:
                saved.bindings[target] = ""
            else:
                model = snapshot.options.get(model_id)
                if model is None or not model.model.available:
                    raise HostError("model_missing", "模型当前不可用", 404)
                if not snapshot.matches(target, model):
                    raise HostError("model_incompatible", "模型不符合所选用途的能力要求", 409)
                saved.bindings[target] = model_id
        return self._publish(saved, snapshot, references, target)

    def _publish(self, saved, snapshot, references, target):
        next_snapshot = ModelSnapshot(saved, snapshot.uses, snapshot.options, snapshot.boot, False)
        for model_id in set(snapshot.companion_ids()) - set(next_snapshot.companion_ids()):
            names = references(model_id)
            if names:
                raise HostError("model_in_use", "请先切换以下伴侣的模型：" + "、".join(names), 409)
        saved.revision += 1
        previous = self._current
        managed = self._managed(saved, previous)
        self._save(saved)
        self._current = saved, managed
        self._retire_unused(*previous)
        return {"revision": saved.revision, "id": target}

    def _save(self, saved):
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as file:
                temporary = Path(file.name)
                file.write(dumps(saved.model_dump(exclude_none=True)))
                file.flush()
                os.fsync(file.fileno())
            temporary.replace(self.path)
        except OSError as error:
            raise HostError("model_config_write_failed", "保存实例模型配置失败", 500) from error
        finally:
            if temporary is not None and temporary.exists():
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    runtime_log("WARNING", "MODEL_CONFIG_CLEANUP_FAILED", "临时模型配置未清理",
                                component="host.models", path=str(temporary))
