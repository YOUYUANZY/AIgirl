"""发现并装配可信项目源码与本地 ZIP，维护插件配置和运行状态。"""

from dataclasses import dataclass
from hashlib import file_digest, sha256
from importlib.util import module_from_spec, spec_from_file_location
from lzma import LZMAError
from pathlib import Path, PurePosixPath, PureWindowsPath
from re import fullmatch
from shutil import copyfileobj, rmtree
import sys
from threading import RLock
from urllib.parse import quote
from uuid import uuid4
from zipfile import BadZipFile, ZipFile
import json

from .distribution import Distribution, canonical, safe_entries, tree_digest
from .errors import HostError
from .plugin_storage import plugin_directory_name
from .sdk import CAPABILITIES, HOST_API_VERSION, Registrar, _PLACEMENT_SCOPES, identifier, resource_path
from .plugin_workers import PythonWorker, WorkerSpec, parse_worker, validate_workers


PROJECT_SLOT = "project"


class SourceChange(HostError):
    def __init__(self, name, confirmation):
        super().__init__("source_change", f"将官方插件 {name} 替换为本地 ZIP，新代码能读取同 ID 的私有数据。", 409)
        self.confirmation = confirmation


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
    help: dict[str, str] | None
    material_help: dict[str, dict[str, str]]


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


def _parse_help(value) -> dict[str, str]:
    if (not isinstance(value, dict) or "description" not in value
            or value.keys() - {"description", "usage", "example"}
            or any(not isinstance(text, str) or not text.strip() for text in value.values())):
        raise ValueError("插件说明须含 description，可选 usage、example，均为非空文本")
    return {key: text.strip() for key, text in value.items()}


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
    guide = _parse_help(raw["help"]) if "help" in raw else None
    materials = raw.get("material_help", {})
    if not isinstance(materials, dict):
        raise ValueError("material_help 须以材料登记名为键")
    material_help = {identifier(key): _parse_help(value) for key, value in materials.items()}
    return Manifest(name, title, version, api, tuple(requires), backend, frontend, specs, guide, material_help)


class ActivationError(ValueError):
    """宿主生成的可安全显示的插件激活错误。"""

    @property
    def public_reason(self):
        return str(self)


def _validate_registration_capabilities(manifest: Manifest, registry: Registrar):
    """按固定顺序检查激活结束时仍生效的注册项，报告首个不满足的要求。"""
    available = set(manifest.requires)
    if not manifest.frontend:
        available.difference_update({"image_library", "page_data"})
    if manifest.id == "host":
        available.discard("fact_source")

    tool_definitions = any(tool.title or tool.requires_tools or tool.definition_mode != "factory"
                           for tool in registry.tools.values())
    interactive = (any(tool.interactive for tool in registry.tools.values())
                   or any(enabled for _, _, enabled in registry.transforms.values()))
    material_sources = any(spec.source for spec in registry.contexts.values())

    requirements = (
        (registry.turn_offers or registry.event_extensions or any(c.control for c in registry.commands.values()),
         "event_turn", "事件回合须声明 event_turn"),
        (registry.session_jobs, "session_job", "后台任务须声明 session_job"),
        (registry.image_libraries, "image_library", "登记图片素材库需要 image_library 和前端页面"),
        (registry.quote_actions, "message_quote", "引用动作须声明 message_quote 能力"),
        (registry.log_tags or registry.log_events, "event", "登记日志类型或标签须声明 event 能力"),
        (registry.model_uses, "model_use", "登记模型用途须声明 model_use 能力"),
        (registry.turn_policies, "turn_policy", "登记编排策略须声明 turn_policy 能力"),
        (registry.facts, "fact_source", "事实来源须声明 fact_source 并使用插件自身的名称空间"),
        (tool_definitions, "tool_definitions", "登记工具标题、声明式定义或依赖须声明 tool_definitions 能力"),
        (interactive, "interactive_reply", "登记即时工具或逐泡转换须声明 interactive_reply 能力"),
        (material_sources, "material_sources", "公开材料来源须声明 material_sources 能力"),
        (any(spec.history_projector is not None for spec in registry.contexts.values()), "material_projection",
         "材料历史标注须声明 material_projection 能力"),
        (registry.transcribers, "transcription", "登记语音转写须声明 transcription 能力"),
        (registry.page_readers, "page_data", "只读页面数据须声明 page_data 并提供前端"),
    )
    for registered, capability, reason in requirements:
        if registered and capability not in available:
            raise ActivationError(reason)


class Plugins:
    """维护插件来源、启停配置和启动时发布的插件注册。"""

    def __init__(self, root, store, failed, event, *, distribution: Distribution, project_plugins: Path | None = None):
        self.distribution = distribution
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
            if (directory.parent / "version.txt").is_file():
                self.sources = {k: v for k, v in self.sources.items() if k == "market"}
        saved = {row["id"]: row for row in self.store.plugin_rows()}
        sources = self.store.plugin_sources()
        for name in sorted(saved.keys() | self.sources.keys()):
            row = saved.get(name, {})
            desired, previous = row.get("desired"), row.get("previous")
            enabled, failure = bool(row.get("enabled")), row.get("failure")
            if name == "market" and desired not in (None, PROJECT_SLOT):
                self.failed(name, ActivationError("内置市场不能从用户安装槽位加载"))
                continue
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
                self.active[name] = self._activate(name, desired, sources.get(desired))
            except (Exception, SystemExit) as error:
                failure, failed_operation = self.failed(name, error)
                if desired in sources:
                    self.event(sources[desired]["operation"], name, "distribution_stage",
                               {"stage": "activation_failed", "operation_id": failed_operation})
                if previous and previous != desired:
                    try:
                        self.active[name] = self._activate(name, previous, sources.get(previous))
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
                if desired in sources and previous != desired:
                    self.event(sources[desired]["operation"], name, "distribution_stage",
                               {"stage": "activated", "version": self.active[name].manifest.version})
                # ZIP 保留上次回退的诊断，源码修复后清除激活失败状态。
                retained = None if desired == PROJECT_SLOT else desired
                failure = None if desired == PROJECT_SLOT else failure
                if retained != previous or failure != row.get("failure"):
                    self.store.plugin_state(name, desired, retained, True, failure)
                    self._remove(name, previous)

    def _installed_path(self, name, slot):
        if not fullmatch(r"[a-f0-9]{32}", slot):
            raise ValueError("无效的插件安装槽位")
        path = self.root / plugin_directory_name(name) / slot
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

    def _activate(self, name, slot, source):
        if source and source["origin"] == "official":
            if reason := self.distribution.plugin_incompatibility(source):
                raise ActivationError(reason)
        try:
            root = self._candidate_root(name, slot)
            manifest = read_manifest(root)
        except (OSError, ValueError) as error:
            raise ActivationError("无法读取有效的 plugin.json") from error
        if name == "market":
            if slot != PROJECT_SLOT or manifest.backend or manifest.frontend != "ui/index.html":
                raise ActivationError("内置市场仅允许受信任页面")
            lock = root.parent / "market.lock.json"
            if lock.is_file() or (root.parent.parent / "version.txt").is_file():
                if json.loads(lock.read_text("utf8")) != {"version": manifest.version, "sha256": tree_digest(root)}:
                    raise ActivationError("内置市场文件与发行记录不一致")
            elif root != Path(__file__).resolve().parents[1] / "plugins/market":
                raise ActivationError("缺少内置市场发行记录")
        path = self._check_package(root, name, manifest)
        return self._load(root, slot, manifest, path)

    @staticmethod
    def _check_package(root, name, manifest):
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
        return path

    def _load(self, root, slot, manifest, path):
        name = manifest.id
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
                _validate_registration_capabilities(manifest, registry)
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
            context = _PLACEMENT_SCOPES[placement.position]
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

    def _protect_changes(self, name, source):
        root = self._candidate_root(name, source["slot"])
        if source["owner"] != name or tree_digest(root) != source["tree_digest"]:
            raise HostError("package_modified", "已安装包有本地改动，请保留修改后再自行卸载或重装。", 409)

    def selection(self, name):
        row = next((r for r in self.store.plugin_rows() if r["id"] == name), None)
        return sha256(canonical(row)).hexdigest()

    def install(self, archive, operation, confirmation=None):
        return self._register([(archive, None)], operation, confirmation=confirmation)[0][0]

    def install_official(self, packages, operation, *, max_bytes, validate):
        registered = self._register(packages, operation, max_bytes=max_bytes, validate=validate)
        return [{"id": manifest.id, "version": manifest.version, "enabled": enabled}
                for manifest, enabled in registered]

    def _register(self, packages, operation, *, confirmation=None, max_bytes=None, validate=None):
        staged, states, sources, results, obsolete = [], [], [], [], []
        with self._lock:
            saved = {row["id"]: row for row in self.store.plugin_rows()}
            origins = self.store.plugin_sources()
            try:
                for archive, official in packages:
                    with ZipFile(archive) as package:
                        entries = safe_entries(package, max_bytes) if official else package.infolist()
                        try:
                            manifest = parse_manifest(package.read("plugin.json").decode("utf8"))
                        except KeyError as error:
                            raise ValueError("插件包根目录缺少 plugin.json") from error
                        name = manifest.id
                        if name == "market":
                            raise HostError("builtin_plugin", "内置市场仅随本体更新。", 409)
                        if official:
                            targets = {w.target for w in manifest.workers}
                            if (any(getattr(manifest, k) != official[k] for k in ("id", "version", "title", "host_api"))
                                    or list(manifest.requires) != official["requires"]
                                    or targets != ({official["worker_target"]} if official["worker_target"] else set())):
                                raise ValueError("包内清单与发布信息不一致")
                        row = saved.get(name, {})
                        if official:
                            digest = official["sha256"]
                        else:
                            archive.seek(0)
                            digest = file_digest(archive, "sha256").hexdigest()
                        if row.get("desired") not in (None, PROJECT_SLOT):
                            old = origins.get(row["desired"])
                            if official and not old:
                                raise HostError("package_untracked", "缺少原包摘要，请先备份插件文件并自行卸载。", 409)
                            if not official and old and old["origin"] == "official":
                                expected = sha256(canonical([row, digest])).hexdigest()
                                if confirmation != expected:
                                    raise SourceChange(name, expected)
                            if official or (old and old["origin"] == "official"):
                                self._protect_changes(name, old)
                        slot = uuid4().hex
                        target = self._installed_path(name, slot)
                        target.mkdir(parents=True)
                        staged.append((name, slot))
                        self._unpack(package, entries, target, manifest)
                        if official:
                            self._check_package(target, name, manifest)
                        else:
                            validate_workers(target, manifest.workers, manifest.backend, manifest.frontend)
                        sources.append((slot, name, operation, "official" if official else "local",
                                        digest, tree_digest(target), official["min_app"] if official else None,
                                        official["max_app"] if official else None))
                    active = self.active.get(name)
                    previous = active.slot if active and active.slot != PROJECT_SLOT else row.get("previous")
                    enabled = bool(row["enabled"]) if row.get("desired") else True
                    states.append((name, slot, previous, enabled))
                    results.append((manifest, enabled))
                    if row.get("desired") != previous:
                        obsolete.append((name, row["desired"]))
                # 只在所有包都已准备好后确认当前快照，按一次用户操作写入来源和目标槽位。
                if validate:
                    validate()
                self.store.register_packages(states, sources)
            except BaseException as error:
                for name, slot in staged:
                    self._remove(name, slot)
                if isinstance(error, LZMAError):
                    raise BadZipFile("插件包内的 LZMA 数据损坏") from error
                raise
            for name, slot in obsolete:
                self._remove(name, slot)
            return results

    @staticmethod
    def _unpack(package, entries, target, manifest):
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
            self.store.forget_package(slot)
            if path.parent != self.legacy_root and path.parent.is_dir() and not any(path.parent.iterdir()):
                path.parent.rmdir()
        except (OSError, ValueError) as error:
            self.failed(name, error, "cleanup")

    def status(self):
        result = []
        sources = self.store.plugin_sources()
        def origin(name, slot):
            if not slot:
                return None
            if slot == PROJECT_SLOT:
                return "builtin" if name == "market" else "project"
            return sources[slot]["origin"] if slot in sources else "local"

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
            described = manifest if desired else running.manifest
            result.append({
                "origin": origin(name, desired), "running_origin": origin(name, running.slot if running else None),
                **({k: sources[desired][k] for k in ("min_app", "max_app")}
                   if desired in sources and sources[desired]["origin"] == "official" else {}),
                "id": name, "title": manifest.title if manifest and manifest.id == name else name,
                **({"help": described.help} if described and described.id == name and described.help else {}),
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

    def extensions(self, transcription_grants):
        pages, actions, tools, models, roles = [], [], [], [], []
        commands, placements, transcribers = [], [], []
        for name, plugin in self.active.items():
            if plugin.manifest.frontend and name != "market":
                frontend = quote(PurePosixPath(plugin.manifest.frontend).name)
                pages.append({"id": name, "title": plugin.manifest.title, "requires": plugin.manifest.requires,
                              "url": f"/native/plugins/{name}/assets/{plugin.slot}/{frontend}"})
            actions.extend({"id": f"{name}.{entry}", "title": action.title}
                           for entry, action in plugin.registry.actions.items())
            roles.extend({"id": f"{name}.{entry}", "title": role.title}
                         for entry, role in plugin.registry.roles.items())
            tools.extend(f"{name}__{entry}" for entry in plugin.registry.tools)
            for entry, spec in plugin.registry.transcribers.items():
                provider = f"{name}.{entry}"
                item = {"id": provider, "title": spec.title}
                if spec.upload_target:
                    item.update(upload_target=spec.upload_target,
                                upload_allowed=transcription_grants.get(provider) == spec.upload_target)
                transcribers.append(item)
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
