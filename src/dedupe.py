"""确定性去重：URL 规范化 + 标题相似度（不依赖 LLM，零额外成本）。"""
from __future__ import annotations

import logging
import re
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from src.fetch import Item

logger = logging.getLogger(__name__)

_TRACKING_PREFIXES = (
    "utm_",
    "mc_",
    "spm",
    "share",
    "ref",
    "source",
    "from",
    "fbclid",
    "gclid",
    "igshid",
    "yclid",
)
_TITLE_NOISE_RE = re.compile(r"[^\w\u4e00-\u9fff]+")


def canonical_url(url: str) -> str:
    """去掉协议大小写差异、www.、跟踪参数、末尾斜杠与锚点。"""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not any(key.lower().startswith(prefix) for prefix in _TRACKING_PREFIXES)
    ]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), host, path, urlencode(query), ""))


def title_key(title: str) -> str:
    """标题归一化：小写，仅保留字母数字和中文。"""
    return _TITLE_NOISE_RE.sub("", title.lower())


def titles_similar(a: str, b: str, threshold: float = 0.9) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    shorter, longer = sorted((a, b), key=len)
    if len(shorter) >= 10 and shorter in longer:
        return True
    if len(shorter) < 6:
        return False
    return SequenceMatcher(None, a, b).ratio() >= threshold


def dedupe(items: list[Item]) -> list[Item]:
    """按 score 从高到低保留；URL 相同或标题高度相似的条目只留分高者。"""
    ordered = sorted(items, key=lambda it: (-it.score, it.id))
    kept: list[Item] = []
    seen_urls: dict[str, Item] = {}
    kept_titles: list[tuple[str, Item]] = []

    for item in ordered:
        url_key = canonical_url(item.url)
        if url_key in seen_urls:
            first = seen_urls[url_key]
            first.extra["duplicate_count"] = int(first.extra.get("duplicate_count", 1)) + 1
            continue
        key = title_key(item.title)
        duplicate_of = None
        for other_key, other in kept_titles:
            if titles_similar(key, other_key):
                duplicate_of = other
                break
        if duplicate_of is not None:
            duplicate_of.extra["duplicate_count"] = int(duplicate_of.extra.get("duplicate_count", 1)) + 1
            continue
        seen_urls[url_key] = item
        kept_titles.append((key, item))
        kept.append(item)

    dropped = len(items) - len(kept)
    if dropped:
        logger.info("去重：%d 条 -> %d 条（移除 %d 条重复/近似重复）", len(items), len(kept), dropped)
    return kept
