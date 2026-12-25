"""从服务商的模型目录读取连通状态和已公布的模型资料。"""

from decimal import Decimal, DecimalException, localcontext
import json
import os

from httpx import RequestError, TimeoutException
from openai import DefaultHttpxClient

from . import anthropic_api, gemini_api
from .errors import HostError
from .models import is_openrouter, read_model_key
from .providers import auth_headers
from .sdk import VisionInput
from .reasoning import catalog_reasoning, reasoning_protocol


# Responses 和 Chat Completions 共用标准 /models 目录。
DIRECTORY_ADAPTERS = {"anthropic": anthropic_api, "gemini": gemini_api}


def directory_url(base_url):
    return base_url + ("/models/user" if is_openrouter(base_url) else "/models")


def rate(value, *, per_million=False):
    if type(value) not in (str, int, Decimal):
        return None
    try:
        amount = Decimal(value)
        if not amount.is_finite() or amount < 0:
            return None
        with localcontext() as context:
            context.prec = max(context.prec, len(amount.as_tuple().digits))
            amount = (amount.scaleb(6) if per_million else amount).normalize()
        return format(amount, "f") if -12 <= amount.adjusted() <= 12 else str(amount)
    except DecimalException:
        return None


def token_count(value):
    return value if type(value) is int and 0 < value <= 2**53 - 1 else None


def directory_vision(item, base_url, router):
    architecture = item.get("architecture") if router else item
    modes = architecture.get("input_modalities") if isinstance(architecture, dict) else None
    if not base_url or not isinstance(modes, list) or not modes or not all(isinstance(m, str) for m in modes):
        return None
    direct = reasoning_protocol(base_url) == "deepseek"
    mode = ("tool" if direct else "user") if "image" in modes else "text"
    return VisionInput(base_url=base_url, provider_model=item["id"], mode=mode, source="directory",
                       tokens_per_image=1024 if direct and mode == "tool" else None).model_dump()


def directory_entries(body, *, router, protocol, base_url=None):
    adapter = DIRECTORY_ADAPTERS.get(protocol)
    key = adapter.DIRECTORY_KEY if adapter else "data"
    data = body.get(key) if isinstance(body, dict) else None
    if not isinstance(data, list):
        raise HostError("connection_catalog_invalid", "服务商没有返回有效的模型目录", 502)
    entries = {}
    for item in data:
        if not isinstance(item, dict):
            continue
        if adapter:
            item = adapter.directory_entry(item)
        model_id = item.get("id")
        if not isinstance(model_id, str) or not model_id.strip() or model_id in entries:
            continue
        name = item.get("name")
        pricing = item.get("pricing") if router else None
        pricing = pricing if isinstance(pricing, dict) else {}
        provider = item.get("top_provider") if router else None
        provider = provider if isinstance(provider, dict) else {}
        endpoints = item.get("endpoints") if router else None
        parameters = item.get("supported_parameters")
        reasoning = item.get("reasoning") if adapter else catalog_reasoning(item, protocol)
        vision = directory_vision(item, base_url, router)
        chat = "/api/v1/chat/completions" in endpoints if isinstance(endpoints, list) and endpoints else None
        if adapter:
            chat = item.get("chat")
        entries[model_id] = {
            "id": model_id, "name": name.strip() if isinstance(name, str) and name.strip() else model_id,
            "context_window_tokens": (token_count(item.get("context_length"))
                                      or token_count(item.get("context_window_tokens")) or token_count(item.get("context_window"))
                                      or token_count(provider.get("context_length"))),
            "max_completion_tokens": (token_count(provider.get("max_completion_tokens"))
                                      or token_count(item.get("max_completion_tokens")) or token_count(item.get("max_output_tokens"))),
            "input_usd_per_million": (rate(pricing.get("prompt"), per_million=True)
                                      if router else rate(item.get("input_usd_per_million"))),
            "output_usd_per_million": (rate(pricing.get("completion"), per_million=True)
                                       if router else rate(item.get("output_usd_per_million"))),
            "request_usd": rate(pricing.get("request") if router else item.get("request_usd")),
            "has_price_overrides": bool(pricing.get("overrides")), "chat": chat,
            **({"tools": "tools" in parameters} if isinstance(parameters, list) else {}),
            **({"vision": vision} if vision else {}),
            **({"reasoning": reasoning} if reasoning is not None else {}),
        }
    if data and not entries:
        raise HostError("connection_catalog_invalid", "目录中没有有效的模型标识", 502)
    return list(entries.values())


def read_directory(project, connection, url, *, fake, instance_key=False):
    router = is_openrouter(connection.base_url)
    protocol = reasoning_protocol(connection.base_url, connection.reasoning_protocol)
    if fake:
        return directory_entries({"data": [{"id": "local-fake-chat", "name": "本地假模型"}]},
                                 router=router, protocol="compatible"), False
    key = read_model_key(project, connection.api_key_env, instance=instance_key)
    if not key:
        raise HostError("connection_key_missing", f"缺少模型连接变量 {connection.api_key_env}", 409)
    try:
        with DefaultHttpxClient(proxy=os.environ.get("OPENAI_PROXY") or None, follow_redirects=False,
                                timeout=connection.timeout_seconds) as client:
            response = client.get(url, headers={**auth_headers(protocol, key), "Accept": "application/json"})
    except TimeoutException as error:
        raise HostError("connection_catalog_timeout", "读取服务商模型目录超时", 504) from error
    except RequestError as error:
        raise HostError("connection_catalog_unreachable", "无法访问服务商的模型目录", 502) from error
    status = response.status_code
    if status in (401, 403):
        raise HostError("connection_catalog_authentication", f"服务商拒绝凭据或目录访问权限（HTTP {status}）", 502)
    if status in (404, 405, 501):
        raise HostError("connection_catalog_unsupported", f"此地址未提供模型目录（HTTP {status}），可在模型页手动登记", 502)
    if status in (408, 504):
        raise HostError("connection_catalog_timeout", f"服务商模型目录请求超时（HTTP {status}）", 504)
    if not response.is_success:
        raise HostError("connection_catalog_rejected", f"服务商拒绝目录请求（HTTP {status}）", 502)
    try:
        body = json.loads(response.content, parse_float=Decimal)
    except (ValueError, RecursionError, DecimalException) as error:
        raise HostError("connection_catalog_invalid", "服务商没有返回有效的模型目录", 502) from error
    entries = directory_entries(body, router=router, protocol=protocol, base_url=connection.base_url)
    adapter = DIRECTORY_ADAPTERS.get(protocol)
    return entries, adapter.directory_has_more(body) if adapter else False
