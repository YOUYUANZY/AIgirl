"""从固定官方仓库读取不可变 GitHub Release，按附件长度和 SHA-256 验证清单与安装包。"""
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
from stat import S_IFMT, S_IFREG, S_IFDIR
from tempfile import NamedTemporaryFile
from threading import Lock
import tomllib
from typing import Annotated, Literal
import re
from urllib.parse import urlsplit, urljoin
from zipfile import ZipFile

import httpx
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from .errors import HostError


SOURCES = {"app": "YOUYUANZY/AIgirl", "plugins": "YOUYUANZY/AIgirl-plugins"}
RELEASE = r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"
Version = Annotated[str, Field(pattern=RELEASE, max_length=40)]
Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$", max_length=30)]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Label = Annotated[str, Field(min_length=1, max_length=120)]
Positive = Annotated[int, Field(ge=1, le=2**53-1)]


_version = TypeAdapter(Version)


def version_tuple(version: str):
    return tuple(map(int, _version.validate_python(version).split(".")))


def tree_digest(root: Path) -> str:
    """对安装槽位中的文件清单及内容取摘要。跳过 Python 自身生成的缓存。"""
    entries = {}
    for file in sorted(root.rglob("*")):
        name = file.relative_to(root)
        if file.resolve() != file.absolute():
            raise ValueError("组件目录含文件重定向")
        if file.is_file() and "__pycache__" not in name.parts and file.suffix != ".pyc":
            entries[name.as_posix()] = sha256(file.read_bytes()).hexdigest()
    return sha256(canonical(entries)).hexdigest()


class StrictRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=False)


class Asset(StrictRecord):
    version: Version
    sha256: Digest
    bytes: Positive
    changes: str = Field(max_length=4096)
    host_api: Positive
    data_compatible: bool
    platform: Literal["win_amd64"]
    worker_target: Label | None


class PluginAsset(Asset):
    id: Name
    release_revision: Positive
    title: Label
    description: str = Field(min_length=1, max_length=800)
    requirements: str = Field(max_length=1024)
    license: Label
    requires: list[Label]
    recommended: bool
    min_app: Version
    max_app: Version | None
    source_commit: str = Field(pattern=r"^[a-f0-9]{40}$")

    @model_validator(mode="after")
    def check_range(self):
        if self.id == "market" or (self.max_app and version_tuple(self.max_app) <= version_tuple(self.min_app)):
            raise ValueError("内置组件或无效的本体版本范围")
        return self


class Feed(StrictRecord):
    schema_version: Literal[1] = Field(alias="schema")
    revision: Positive


class Catalog(Feed):
    kind: Literal["plugins"]
    items: list[PluginAsset] = Field(max_length=4096)

    @model_validator(mode="after")
    def unique_packages(self):
        if len({(i.id, i.version) for i in self.items}) != len(self.items):
            raise ValueError("市场条目重复")
        if any(i.release_revision > self.revision for i in self.items):
            raise ValueError("目录不能指向尚未发布的修订")
        return self


class AppFeed(Feed, Asset):
    kind: Literal["app"]
    capabilities: list[Label]
    min_launcher: Positive


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("重复字段")
    return dict(pairs)


def verify(raw: bytes, kind: str) -> dict:
    try:
        payload = json.loads(raw.decode(), object_pairs_hook=_unique)
        if not isinstance(payload, dict) or type(payload["schema"]) is not int:
            raise ValueError("清单格式无效")
        (Catalog if kind == "plugins" else AppFeed).model_validate(payload)
        return payload
    except (KeyError, TypeError, ValueError, RecursionError) as error:
        raise HostError("distribution_invalid", "官方清单格式无效。", 422) from error


MANIFESTS = {"plugins": "catalog.v1.json", "app": "app.v1.json"}


class Attachment(BaseModel):
    model_config = ConfigDict(strict=True)
    id: Positive | None = None
    name: str
    size: Positive
    digest: str = Field(pattern=r"^sha256:[a-f0-9]{64}$")
    state: Literal["uploaded"]


class Release(BaseModel):
    model_config = ConfigDict(strict=True)
    id: Positive
    tag_name: str
    immutable: bool
    draft: bool
    prerelease: bool
    assets: list[Attachment]

    @classmethod
    def parse(cls, raw, kind):
        try:
            info = cls.model_validate(raw)
            tag = r"catalog-v[1-9][0-9]*" if kind == "plugins" else "v" + RELEASE[1:]
            if (not info.immutable or info.draft or info.prerelease or not re.fullmatch(tag, info.tag_name)
                    or len({a.name for a in info.assets}) != len(info.assets)):
                raise ValueError("不是不可变正式版或附件重复")
            return info
        except ValueError as error:
            raise HostError("distribution_release", "需要官方不可变正式版和完整的 SHA-256 附件信息。", 422) from error

    def attachment(self, name):
        for asset in self.assets:
            if asset.name == name:
                return asset
        raise HostError("distribution_missing", f"正式版缺少附件 {name}。", 422)

    def match(self, name, size, digest):
        asset = self.attachment(name)
        if asset.size != size or asset.digest != "sha256:" + digest:
            raise HostError("distribution_integrity", f"附件 {name} 与 GitHub 的大小或摘要不符。", 422)

    def check_manifest(self, raw, kind):
        self.match(MANIFESTS[kind], len(raw), sha256(raw).hexdigest())
        payload = verify(raw, kind)
        expected = f'catalog-v{payload["revision"]}' if kind == "plugins" else f'v{payload["version"]}'
        if self.tag_name != expected:
            raise HostError("distribution_tag", "清单版本与发布标签不符。", 422)
        for item in payload.get("items", [payload]):
            if kind == "app" or item["release_revision"] == payload["revision"]:
                self.match(package_name(kind, item), item["bytes"], item["sha256"])
        return payload


def package_name(kind, item):
    if kind == "plugins":
        return f'{item["id"]}-{item["version"]}.zip'
    return f'AIgirl-{item["version"]}-windows-x64.zip'


def check_revision(prior: dict | None, new: dict):
    if not prior:
        return
    if prior["revision"] > new["revision"] or (prior["revision"] == new["revision"] and prior != new):
        raise HostError("distribution_replay", "收到旧清单或相同修订号的不同内容。", 409)
    old = {(i.get("id"), i["version"]): i["sha256"] for i in prior.get("items", [prior])}
    for item in new.get("items", [new]):
        if old.get((item.get("id"), item["version"]), item["sha256"]) != item["sha256"]:
            raise HostError("distribution_conflict", "同一版本的包摘要发生了变化。", 409)


def safe_entries(archive: ZipFile, max_bytes: int):
    entries = archive.infolist()
    if not entries or len(entries) > 50000 or sum(e.file_size for e in entries) > max_bytes:
        raise ValueError("安装包条目数或解压体积超限")
    seen = set()
    for entry in entries:
        filename = entry.filename
        path = PurePosixPath(filename)
        key = path.as_posix().casefold()
        if (entry.orig_filename != filename or not path.parts or path.is_absolute()
                or filename != path.as_posix() + ("/" if entry.is_dir() else "")
                or any(ch in filename for ch in '\\:*?"<>|') or not filename.isprintable()
                or any(p == ".." or p.endswith((" ", ".")) or PureWindowsPath(p).is_reserved() for p in path.parts)
                or key in seen or entry.flag_bits & 1 or entry.external_attr & 0x400
                or S_IFMT(entry.external_attr >> 16) not in {0, S_IFREG, S_IFDIR}):
            raise ValueError("安装包路径、类型或条目无效")
        seen.add(key)
    return entries


class Distribution:
    """本机隔离验收可显式使用回环镜像。线上只访问指定 GitHub 仓库。"""

    def __init__(self, project: Path, data: Path):
        self.project = project.resolve()
        self.data = data.resolve()
        self.cache = self.data / "distribution"
        self.lock = Lock()
        fallback = Path(__file__).resolve().parents[1] / "config.toml"
        with fallback.open("rb") as file:
            self.settings = tomllib.load(file)["distribution"]
        local = self.project / "config.toml"
        if local != fallback and local.is_file():
            with local.open("rb") as file:
                self.settings.update(tomllib.load(file).get("distribution", {}))
        version = self.project / "version.txt"
        self.version = version.read_text("utf8").strip() if version.is_file() else "0.0.0"
        self.progress = {}

    def plugin_incompatibility(self, item) -> str | None:
        current = self.settings["development_version"] if self.version == "0.0.0" else self.version
        try:
            version = version_tuple(current)
        except ValueError:
            return "未识别的本体版本"
        if version < version_tuple(item["min_app"]):
            return "请先更新 AIgirl 至 " + item["min_app"] + " 或更高版本"
        if item["max_app"] and version >= version_tuple(item["max_app"]):
            return "此插件仅兼容早于 " + item["max_app"] + " 的本体"
        return None

    def url(self, kind, item=None, *, release: Release | None = None):
        feed = self.settings[kind + "_url"]
        address = urlsplit(feed)
        local = address.scheme == "http" and address.hostname == "127.0.0.1"
        if ((not local and feed != f"https://api.github.com/repos/{SOURCES[kind]}/releases/latest")
                or address.username or address.password or address.query or address.fragment):
            raise HostError("distribution_source", "分发地址与官方来源不匹配。", 400)
        if item is None:
            return feed
        if release is None:
            release, _ = self._cached(kind)
        tag = f'catalog-v{item["release_revision"]}' if kind == "plugins" else f'v{item["version"]}'
        if release is None or release.tag_name != tag:
            raise HostError("distribution_tag", "发行版本已变化，请刷新后重试。", 409)
        name = package_name(kind, item)
        release.match(name, item["bytes"], item["sha256"])
        return self._asset_url(kind, release.attachment(name))

    def _asset_url(self, kind, asset: Attachment):
        feed = self.url(kind)
        if feed.startswith("http://"):
            return urljoin(feed, asset.name)
        if asset.id is None:
            raise HostError("distribution_release", "GitHub 发布信息缺少附件编号。", 422)
        return urljoin(feed, f"assets/{asset.id}")

    def _read(self, url, limit, consume, check):
        try:
            remote = url.startswith("https://api.github.com/") and "/releases/assets/" in url
            headers = {"Accept-Encoding": "identity"}
            if url.startswith("https://api.github.com/"):
                headers["Accept"] = "application/octet-stream" if remote else "application/vnd.github+json"
            with httpx.Client(timeout=self.settings["timeout_seconds"], trust_env=False, headers=headers) as client:
                for _ in range(4):
                    check()
                    with client.stream("GET", url) as response:
                        if response.is_redirect:
                            url = urljoin(url, response.headers["location"])
                            target = urlsplit(url)
                            if (not remote or target.scheme != "https" or target.username or target.password
                                    or target.port not in (None, 443)
                                    or target.hostname not in {"release-assets.githubusercontent.com",
                                                                "objects.githubusercontent.com"}):
                                raise HostError("distribution_redirect", "下载跳转不属于预期附件源。", 400)
                            continue
                        if response.status_code != 200:
                            raise HostError("distribution_http", f"下载服务返回 HTTP {response.status_code}。", 502)
                        if int(response.headers.get("content-length", 0)) > limit:
                            raise HostError("distribution_size", "文件大小超过上限。", 413)
                        size = 0
                        for chunk in response.iter_raw(65536):
                            check()
                            size += len(chunk)
                            if size > limit:
                                raise HostError("distribution_size", "文件大小超过上限。", 413)
                            consume(chunk)
                        return
            raise HostError("distribution_redirect", "下载跳转次数过多。", 502)
        except (OSError, httpx.HTTPError, ValueError, KeyError) as error:
            raise HostError("distribution_network", "下载中断，请检查网络连接和磁盘空间。", 502) from error

    def path(self, kind):
        return self.cache / (kind + ".json")

    def cached(self, kind):
        return self._cached(kind)[1]

    def _cached(self, kind):
        path = self.path(kind)
        if not path.is_file():
            return None, None
        try:
            data = json.loads(path.read_bytes(), object_pairs_hook=_unique)
            release = Release.parse(data["release"], kind)
            return release, release.check_manifest(canonical(data["manifest"]), kind)
        except (OSError, KeyError, TypeError, ValueError, RecursionError) as error:
            raise HostError("distribution_cache", "读取已验证清单失败。", 500) from error

    def _release(self, kind, url, check, on_request):
        raw = bytearray()
        on_request(url)
        self._read(url, self.settings["manifest_bytes"], raw.extend, check)
        try:
            return Release.parse(json.loads(raw, object_pairs_hook=_unique), kind)
        except (ValueError, RecursionError) as error:
            raise HostError("distribution_release", "GitHub 发布信息无效。", 422) from error

    def refresh(self, kind, check=lambda: None, *, on_request=lambda url: None):
        release = self._release(kind, self.url(kind), check, on_request)
        asset = release.attachment(MANIFESTS[kind])
        url = self._asset_url(kind, asset)
        limit = min(asset.size, self.settings["manifest_bytes"])
        raw = bytearray()
        on_request(url)
        self._read(url, limit, raw.extend, check)
        payload = release.check_manifest(raw, kind)
        if canonical(payload) != raw:
            raise HostError("distribution_invalid", "发布清单须为规范化 JSON。", 422)
        with self.lock:
            check_revision(self.cached(kind), payload)
            self.cache.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=self.cache, delete=False) as file:
                tmp = Path(file.name)
                file.write(canonical({"release": release.model_dump(), "manifest": payload}))
            try:
                check()
                tmp.replace(self.path(kind))
            finally:
                tmp.unlink(missing_ok=True)
        return payload

    def check_previous(self, revision, items, check, on_request):
        # 增量目录可以保留原有附件。每个历史标签仅查一次，且只能引用该次发布的原件。
        releases = {}
        for item in items:
            original = item["release_revision"]
            if original == revision:
                continue
            tag = f"catalog-v{original}"
            if original not in releases:
                url = urljoin(self.url("plugins"), "tags/" + tag)
                release = self._release("plugins", url, check, on_request)
                if release.tag_name != tag:
                    raise HostError("distribution_tag", "插件原始版本标签不符。", 422)
                releases[original] = release
            releases[original].match(package_name("plugins", item), item["bytes"], item["sha256"])
        return releases

    def download(self, kind, item, dest: Path, *, release: Release | None = None,
                 progress=lambda received, total: None, check=lambda: None):
        total = item["bytes"]
        if total > self.settings["plugin_bytes" if kind == "plugins" else "app_bytes"]:
            raise HostError("distribution_size", "安装包超过配置的大小限制。", 413)
        digest = sha256()
        with dest.open("xb") as file:
            def consume(chunk):
                file.write(chunk)
                digest.update(chunk)
                progress(file.tell(), total)

            self._read(self.url(kind, item, release=release), total, consume, check)
            if file.tell() != total or digest.hexdigest() != item["sha256"]:
                raise HostError("distribution_integrity", "安装包大小或摘要与发布清单不符。", 422)
        check()
