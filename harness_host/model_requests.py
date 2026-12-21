"""关联模型适配器的实际请求与宿主当前调用。"""

from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlsplit, urlunsplit


_observer: ContextVar[Callable[[str, str | None], None] | None] = ContextVar(
    "model_request_observer", default=None,
)


def diagnostic_http_url(address: str | None) -> str | None:
    """从 address 保留 HTTP 协议、主机、端口及路径，返回可诊断地址。"""
    if not address:
        return None
    try:
        uri = urlsplit(address)
        if uri.scheme not in {"http", "https"} or not uri.hostname:
            return None
    except ValueError:
        return None
    return urlunsplit((uri.scheme, uri.netloc.rsplit("@", 1)[-1], uri.path, "", ""))


def record_model_request(model: str, *, request_url: str | None = None) -> None:
    """在适配器发起请求时上报实际 model 和可选 request_url，无返回值。"""
    observer = _observer.get()
    if observer is not None:
        observer(model, diagnostic_http_url(request_url))


@contextmanager
def observe_model_requests(observer: Callable[[str, str | None], None]):
    token = _observer.set(observer)
    try:
        yield
    finally:
        _observer.reset(token)
