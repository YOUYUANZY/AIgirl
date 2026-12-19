"""发现并装配可信项目源码与本地 ZIP，维护插件配置和运行状态。"""

from dataclasses import dataclass
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path, PurePosixPath, PureWindowsPath
from re import fullmatch
from shutil import copyfileobj, rmtree
import sys
from threading import RLock
from urllib.parse import quote
from uuid import uuid4
from zipfile import ZipFile
import json

from .sdk import CAPABILITIES, HOST_API_VERSION, Registrar, identifier, resource_path
from .plugin_workers import PythonWorker, WorkerSpec, parse_worker, validate_workers


PROJECT_SLOT = "project"


@dataclass(frozen=True)
class Manifest:
    """宿主读取的插件包清单。"""

    id: str
    title: str
    version: str
    host_api: int
    requires: tuple[str, ...]
    backend: str | None
    frontend: str | None
    workers: tuple[WorkerSpec, ...]


@dataclass(frozen=True)
class ActivePlugin:
    """一次成功激活后向宿主发布的扩展。"""

    manifest: Manifest
    root: Path
    registry: Registrar
    slot: str
    module_name: str | None

    @property
    def id(self):
        return self.manifest.id


def read_manifest(root):
    return parse_manifest(resource_path(root, "plugin.json").read_text(encoding="utf-8"))


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("插件清单包含重复字段")
    return fields


def parse_manifest(content):
    raw = json.loads(content, object_pairs_hook=_unique_fields)
    if not isinstance(raw, dict):
        raise ValueError("插件清单须为 JSON 对象")
    name, title, version, api = (raw.get(key) for key in ("id", "title", "version", "host_api"))
    identifier(name)
    if (not isinstance(title, str) or not title.strip() or not isinstance(version, str)
            or not fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9.-]+)?", version)
            or type(api) is not int):
        raise ValueError("清单缺少有效的 title、version 或 host_api")
    requires = raw.get("requires", [])
    if not isinstance(requires, list) or any(not isinstance(item, str) for item in requires):
        raise ValueError("requires 须为能力名称数组")
    backend, frontend = raw.get("backend"), raw.get("frontend")
    if not backend and not frontend:
        raise ValueError("缺少后端或前端入口")
    if backend is not None and (not isinstance(backend, str) or not backend.endswith(".py")):
        raise ValueError("backend 须指向 Python 文件")
    if frontend is not None and (not isinstance(frontend, str) or not frontend.endswith(".html")):
        raise ValueError("frontend 须指向 HTML 文件")
    workers = raw.get("python_workers", {})
    if "python_workers" in raw or "python_worker" in requires:
        if not (backend and "python_worker" in requires and isinstance(workers, dict) and workers):
            raise ValueError("Python 组件需要 backend、python_worker 能力和非空 python_workers 声明")
    specs = tuple(parse_worker(identifier(key), spec) for key, spec in workers.items())
    return Manifest(name, title, version, api, tuple(requires), backend, frontend, specs)


class ActivationError(ValueError):
    """宿主生成的可安全显示的插件激活错误。"""

    @property
    def public_reason(self):
        return str(self)


class Plugins:
    """维护插件来源、启停配置和启动时发布的插件注册。"""

    def __init__(self, root, store, failed, event, *, project_plugins: Path | None = None):
        self.root = (root / "plugins").resolve()
        self.legacy_root = root / "packages"
        self.store = store
        self.failed = failed
        self.event = event
        self.active = {}
        self.project_plugins = project_plugins.resolve() if project_plugins is not None else None
        self.sources: dict[str, Path] = {}
        self._lock = RLock()
        self.root.mkdir(parents=True, exist_ok=True)

    def start(self):
        directory = self.project_plugins
        if directory is not None and directory.is_dir():
            self.sources = {
                entry.name: entry for entry in directory.iterdir()
                if entry.is_dir() and entry.resolve().parent == directory and (entry / "plugin.json").is_file()
            }
        saved = {row["id"]: row for row in self.store.plugin_rows()}
        for name in sorted(saved.keys() | self.sources.keys()):
            row = saved.get(name, {})
            desired, previous = row.get("desired"), row.get("previous")
            enabled, failure = bool(row.get("enabled")), row.get("failure")
            if desired in (None, PROJECT_SLOT):
                self._remove(name, previous)
                previous = None
                if desired is None and name in self.sources:
                    desired, enabled, failure = PROJECT_SLOT, True, None
                if desired != row.get("desired") or row.get("previous"):
                    self.store.plugin_state(name, desired, previous, enabled, failure)

            for slot in dict.fromkeys((desired, previous)):
                if slot not in (None, PROJECT_SLOT):
                    self._migrate_package(name, slot)

            if not enabled or desired is None or (desired == PROJECT_SLOT and name not in self.sources):
                continue

            # 新版本完整激活才发布注册。失败时尝试上一个可用版本。
            try:
                self.active[name] = self._activate(name, desired)
            except (Exception, SystemExit) as error:
                failure, failed_operation = self.failed(name, error)
                if previous and previous != desired:
                    try:
                        self.active[name] = self._activate(name, previous)
                    except (Exception, SystemExit) as rollback_error:
                        reason, _ = self.failed(name, rollback_error)
                        failure += f"；回退失败，{reason}"
                    else:
                        self.store.plugin_state(name, previous, previous, True, failure)
                        self.event(failed_operation, name, "activation_rolled_back",
                                   {"version": self.active[name].manifest.version}, tags=("host.fallback",))
                        self._remove(name, desired)
                        continue
                self.store.plugin_state(name, desired, previous, True, failure)
            else:
                # ZIP 保留上次回退的诊断，源码修复后清除激活失败状态。
                retained = None if desired == PROJECT_SLOT else desired
                failure = None if desired == PROJECT_SLOT else failure
                if retained != previous or failure != row.get("failure"):
                    self.store.plugin_state(name, desired, retained, True, failure)
                    self._remove(name, previous)

    def _installed_path(self, name, slot):
        identifier(name)
        if not fullmatch(r"[a-f0-9]{32}", slot):
            raise ValueError("无效的插件安装槽位")
        # Windows 设备名曾可用作 ZIP 插件 ID，沿用 ID 并转义目录名。
        directory = "_" + name if PureWindowsPath(name).is_reserved() else name
        path = self.root / directory / slot
        if path.resolve() != path:
            raise ValueError("插件安装路径含重定向")
        return path

    def _legacy_path(self, slot):
        path = self.legacy_root / slot
        if path.resolve() != path:
            raise ValueError("旧插件安装路径含重定向")
        return path

    def _candidate_root(self, name, slot):
        if slot == PROJECT_SLOT:
            return self.sources[name]
        path = self._installed_path(name, slot)
        if path.is_dir():
            return path
        legacy = self._legacy_path(slot)
        return legacy if legacy.is_dir() else path

    def _migrate_package(self, name, slot):
        try:
            target = self._installed_path(name, slot)
            if target.is_dir():
                return
            legacy = self._legacy_path(slot)
            if legacy.is_dir():
                target.parent.mkdir(exist_ok=True)
                legacy.rename(target)
        except (OSError, ValueError) as error:
            self.failed(name, error, "migrate")

    def _activate(self, name, slot):
        try:
            root = self._candidate_root(name, slot)
            manifest = read_manifest(root)
        except (OSError, ValueError) as error:
            raise ActivationError("无法读取有效的 plugin.json") from error
        if manifest.id != name:
            raise ActivationError("plugin.json 的 id 须和项目目录名或安装 ID 一致")
        if manifest.host_api != HOST_API_VERSION:
            raise ActivationError(f"宿主 API 不匹配，宿主版本 {HOST_API_VERSION}")
        missing = set(manifest.requires) - CAPABILITIES
        if missing:
            raise ActivationError(f"宿主能力缺失：{', '.join(sorted(missing))}")
        if manifest.frontend and "page" not in manifest.requires:
            raise ActivationError("前端插件须在 requires 中声明 page")
        if "operation_view" in manifest.requires and (not manifest.frontend or "operation_read" not in manifest.requires):
            raise ActivationError("操作记录页面须提供前端入口并声明 operation_read")

        try:
            if manifest.frontend:
                resource_path(root, manifest.frontend)
            path = resource_path(root, manifest.backend) if manifest.backend else None
        except ValueError as error:
            raise ActivationError("声明的 Python 或 HTML 入口文件缺失或越界") from error
        if "tool_config" in manifest.requires and "tool_catalog" not in manifest.requires:
            raise ActivationError("工具配置需要 tool_catalog")
        try:
            validate_workers(root, manifest.workers, manifest.backend, manifest.frontend)
        except (ValueError, OSError) as error:
            reason = str(error) if isinstance(error, ValueError) else "无法读取 Python 组件文件"
            raise ActivationError(reason) from error
        registry = Registrar(workers={spec.name: PythonWorker(root / "workers" / spec.name)
                                      for spec in manifest.workers})
        module_name = None
        if path:
            module_name = f"_harness_plugin_{slot}_{uuid4().hex}"
            spec = spec_from_file_location(module_name, path, submodule_search_locations=[str(path.parent)])
            module = module_from_spec(spec)
            sys.modules[module_name] = module
            try:
                spec.loader.exec_module(module)
                module.activate(registry)
                self._validate_extensions(registry)
                if registry.session_jobs and "session_job" not in manifest.requires:
                    raise ActivationError("后台任务须声明 session_job")
                if registry.image_libraries and ("image_library" not in manifest.requires or not manifest.frontend):
                    raise ActivationError("登记图片素材库需要 image_library 和前端页面")
                if registry.quote_actions and "message_quote" not in manifest.requires:
                    raise ActivationError("引用动作须声明 message_quote 能力")
                if (registry.log_tags or registry.log_events) and "event" not in manifest.requires:
                    raise ActivationError("登记日志类型或标签须声明 event 能力")
                if registry.model_uses and "model_use" not in manifest.requires:
                    raise ActivationError("登记模型用途须声明 model_use 能力")
                if registry.turn_policies and "turn_policy" not in manifest.requires:
                    raise ActivationError("登记编排策略须声明 turn_policy 能力")
                if registry.facts and ("fact_source" not in manifest.requires or manifest.id == "host"):
                    raise ActivationError("事实来源须声明 fact_source 并使用插件自身的名称空间")
                if ("tool_definitions" not in manifest.requires and
                        any(tool.title or tool.requires_tools or tool.definition_mode != "factory"
                            for tool in registry.tools.values())):
                    raise ActivationError("登记工具标题、声明式定义或依赖须声明 tool_definitions 能力")
                if ("interactive_reply" not in manifest.requires
                        and (any(spec.interactive for spec in registry.tools.values())
                             or any(interactive for _, _, interactive in registry.transforms.values()))):
                    raise ActivationError("登记即时工具或逐泡转换须声明 interactive_reply 能力")
                if any(spec.source for spec in registry.contexts.values()) and "material_sources" not in manifest.requires:
                    raise ActivationError("公开材料来源须声明 material_sources 能力")
                if registry.transcribers and "transcription" not in manifest.requires:
                    raise ActivationError("登记语音转写须声明 transcription 能力")
                if registry.page_readers and ("page_data" not in manifest.requires or not manifest.frontend):
                    raise ActivationError("只读页面数据须声明 page_data 并提供前端")
            except BaseException:
                # 激活可能已打开资源，按生命周期回收后再尝试旧版。
                self._dispose(ActivePlugin(manifest, root, registry, slot, module_name))
                raise
        return ActivePlugin(manifest, root, registry, slot, module_name)

    def _validate_extensions(self, registry):
        for role in registry.roles.values():
            if role.model_use is not None and (role.model is not None or role.model_use not in registry.model_uses):
                raise ActivationError("角色须选择本插件已登记的模型用途或直接模型")
        if any(not registry.log_tags.keys() >= set(definition.tags) for definition in registry.log_events.values()):
            raise ActivationError("日志类型引用了未登记的标签")
        if registry.tool_views.keys() - registry.tools.keys():
            raise ActivationError("工具视图须引用本插件已登记的工具")
        for placement in registry.placements.values():
            spec = registry.commands.get(placement.command)
            context = {"composer.actions": "session", "session.panel": "session",
                       "message.actions": "message", "settings.entries": "global"}[placement.position]
            if spec is None or spec.scope not in {"global", context}:
                raise ActivationError("界面位置须引用范围匹配的本插件命令")
            if spec.validator is not None and not spec.validator.is_valid(placement.arguments):
                raise ActivationError("界面入口参数不符合命令 schema")

    def stop(self):
        for plugin in reversed(tuple(self.active.values())):
            self.active.pop(plugin.id)
            self._dispose(plugin)

    def _dispose(self, plugin):
        try:
            for handler in reversed(tuple(plugin.registry.disposers.values())):
                try:
                    handler()
                except (Exception, SystemExit) as error:
                    self.failed(plugin.id, error, "dispose")
        finally:
            for spec in plugin.manifest.workers:
                try:
                    plugin.registry.python_worker(spec.name).close()
                except OSError as error:
                    self.failed(plugin.id, error, "dispose")
        if plugin.module_name:
            for loaded in list(sys.modules):
                if loaded == plugin.module_name or loaded.startswith(plugin.module_name + "."):
                    sys.modules.pop(loaded)

    def install(self, archive):
        with self._lock, ZipFile(archive) as package:
            entries = package.infolist()
            manifest_entry = next((entry for entry in entries
                                   if not entry.is_dir() and Path(entry.filename) == Path("plugin.json")), None)
            if manifest_entry is None:
                raise ValueError("插件包根目录缺少 plugin.json")
            manifest = parse_manifest(package.read(manifest_entry).decode("utf-8"))
            slot = uuid4().hex
            target = self._installed_path(manifest.id, slot)
            target.mkdir(parents=True)
            # 宿主只加载已登记的槽位。完整解包后再提交安装记录。
            try:
                for entry in entries:
                    name = PurePosixPath(entry.filename)
                    path = (target / name).resolve()
                    if manifest.workers and (entry.filename != name.as_posix() + ("/" if entry.is_dir() else "")
                                             or any(part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
                                                    for part in name.parts)):
                        raise ValueError("组件包路径无效")
                    if ("\\" in entry.filename or ":" in entry.filename or name.is_absolute()
                            or ".." in name.parts or not path.is_relative_to(target)):
                        raise ValueError("插件包含有越界路径")
                    if not entry.is_dir():
                        path.parent.mkdir(parents=True, exist_ok=True)
                        with path.open("xb") as output, package.open(entry) as source:
                            copyfileobj(source, output)
                validate_workers(target, manifest.workers, manifest.backend, manifest.frontend)
                row = next((item for item in self.store.plugin_rows() if item["id"] == manifest.id), None)
                active = self.active.get(manifest.id)
                previous = active.slot if active and active.slot != PROJECT_SLOT else row and row["previous"]
                enabled = bool(row["enabled"]) if row and row["desired"] else True
                self.store.plugin_state(manifest.id, slot, previous, enabled)
            except BaseException:
                self._remove(manifest.id, slot)
                raise

            # 清理本次替换的未运行候选。当前版本保留至下次启动完成。
            if row and row["desired"] != previous:
                self._remove(manifest.id, row["desired"])
            return manifest

    def configure(self, name, enabled):
        """保存 name 的 enabled 状态，传入 None 则排队卸载代码，私有数据保留。"""
        with self._lock:
            row = next((item for item in self.store.plugin_rows() if item["id"] == name and item["desired"]), None)
            if row is None or (row["desired"] == PROJECT_SLOT and name not in self.sources):
                raise LookupError("没有找到该插件")
            if enabled is None:
                if row["desired"] == PROJECT_SLOT:
                    raise ValueError("请通过停用或调整项目源码目录管理此插件")
                running = self.active.get(name)
                retained = running.slot if running and running.slot != PROJECT_SLOT else row["previous"]
                self.store.plugin_state(name, None, retained, False)
                for slot in {row["desired"], row["previous"]} - {retained}:
                    self._remove(name, slot)
            else:
                self.store.plugin_state(name, row["desired"], row["previous"], enabled)

    def _remove(self, name, slot):
        if slot in (None, PROJECT_SLOT):
            return
        try:
            path = self._candidate_root(name, slot)
            if path.is_dir():
                rmtree(path)
            if path.parent != self.legacy_root and path.parent.is_dir() and not any(path.parent.iterdir()):
                path.parent.rmdir()
        except (OSError, ValueError) as error:
            self.failed(name, error, "cleanup")

    def status(self):
        result = []
        for row in self.store.plugin_rows():
            name, desired = row["id"], row["desired"]
            running = self.active.get(name)
            if not desired and not running:
                continue
            source = "project" if desired == PROJECT_SLOT else "zip"
            if source == "project" and name not in self.sources:
                continue
            manifest = None
            if desired:
                try:
                    manifest = read_manifest(self._candidate_root(name, desired))
                except (OSError, ValueError):
                    pass
            result.append({
                "id": name, "title": manifest.title if manifest and manifest.id == name else name,
                "version": manifest.version if manifest else None, "installed": source == "zip" and desired is not None,
                "source": source, "running_source": ("project" if running.slot == PROJECT_SLOT else "zip") if running else None,
                "enabled": bool(row["enabled"]), "running_version": running.manifest.version if running else None,
                "pending_restart": (running.slot if running else None) != (desired if row["enabled"] else None)
                                   and row["failure"] is None,
                "failure": row["failure"],
            })
        return result

    def quote_action(self):
        for owner in sorted(self.active):
            title = self.active[owner].registry.quote_actions.get("quote")
            if title:
                return {"owner": owner, "title": title}
        return None

    def extensions(self):
        pages, actions, tools, models, roles = [], [], [], [], []
        commands, placements, transcribers = [], [], []
        for name, plugin in self.active.items():
            if plugin.manifest.frontend:
                frontend = quote(PurePosixPath(plugin.manifest.frontend).name)
                pages.append({"id": name, "title": plugin.manifest.title, "requires": plugin.manifest.requires,
                              "url": f"/native/plugins/{name}/assets/{plugin.slot}/{frontend}"})
            actions.extend({"id": f"{name}.{entry}", "title": action.title}
                           for entry, action in plugin.registry.actions.items())
            roles.extend({"id": f"{name}.{entry}", "title": role.title}
                         for entry, role in plugin.registry.roles.items())
            tools.extend(f"{name}__{entry}" for entry in plugin.registry.tools)
            transcribers.extend({"id": f"{name}.{entry}", "title": spec.title}
                                for entry, spec in plugin.registry.transcribers.items())
            models.extend(f"{name}.{entry}" for entry in plugin.registry.models)
            commands.extend({"id": f"{name}.{entry}", "owner": name, "scope": spec.scope}
                            for entry, spec in plugin.registry.commands.items())
            placements.extend({"id": f"{name}.{entry}", "owner": name, "placement": placement.position,
                               "label": placement.label, "command": f"{name}.{placement.command}",
                               "arguments": placement.arguments}
                              for entry, placement in plugin.registry.placements.items())
        quote_action = self.quote_action()
        return {**({"message_quote": quote_action} if quote_action else {}),
                "image_libraries": [name for name, plugin in self.active.items() if plugin.registry.image_libraries],
                "pages": pages, "actions": actions, "roles": roles, "tools": tools, "models": models,
                "commands": commands, "placements": placements, "transcribers": transcribers}

    def frontend(self, name, slot, path):
        plugin = self.active.get(name)
        if not plugin or plugin.slot != slot or not plugin.manifest.frontend:
            return None
        base = (plugin.root / plugin.manifest.frontend).parent.resolve()
        try:
            return resource_path(base, path)
        except ValueError:
            return None
