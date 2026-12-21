"""宿主估算聊天请求使用的本地编码。"""

import base64
from functools import lru_cache
import hashlib
from pathlib import Path


@lru_cache(maxsize=1)
def local_tokenizer():
    """读取随程序携带的cl100k编码，返回复用编码器；无参数，缺损抛ValueError，绝不下载资源。"""
    from tiktoken import Encoding

    # 固定词表为本地估算，不冒充服务商实际分词和计费。
    data = (Path(__file__).parent / "tokenizers" / "cl100k_base.tiktoken").read_bytes()
    if hashlib.sha256(data).hexdigest() != "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7":
        raise ValueError("本地Token编码资源校验失败。")
    ranks = {base64.b64decode(token): int(rank) for token, rank in (line.split() for line in data.splitlines() if line)}
    return Encoding(name="cl100k_base", pat_str=r"'(?i:[sdmt]|ll|ve|re)|[^\r\n\p{L}\p{N}]?+\p{L}++|\p{N}{1,3}+| ?[^\s\p{L}\p{N}]++[\r\n]*+|\s++$|\s*[\r\n]|\s+(?!\S)|\s", mergeable_ranks=ranks, special_tokens={})
