"""数据源抓取：RSS/Atom Feed（feedparser）与 Hacker News API（Algolia JSON）。

- 单源隔离：任何源失败只记录健康日志，绝不影响其他源与整体运行
- 单源超时 + 重试（指数退避）
- 网络兜底：requests 遇到 TLS/连接异常时自动改用 curl（部分本地网络会重置 Python 的 TLS 握手）
"""
from __future__ import annotations

import calendar
import hashlib
import html
import json
import logging
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable

import feedparser
import requests

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36 TechIntelBot/0.1"
)
ACCEPT_HEADER = (
    "application/rss+xml, application/atom+xml, application/xml;q=0.9, "
    "text/xml;q=0.8, */*;q=0.5"
)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


@dataclass
class Item:
    """统一后的候选条目（RSS / Atom / Hacker News 共用）。"""

    id: str
    title: str
    url: str
    source_id: str
    source_name: str
    track: str
    lang: str
    published_at: str | None
    published_ts: float | None
    summary: str
    score: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)

    def to_candidate(self) -> dict[str, Any]:
        """精简字段（控制 Token）。"""
        return {
            "id": self.id,
            "track": self.track,
            "source": self.source_name,
            "lang": self.lang,
            "title": self.title,
            "summary": self.summary,
            "published": self.published_at or "",
        }


def clean_text(value: Any, max_chars: int) -> str:
    """去 HTML 标签、反转义实体、压缩空白，并按字符数截断。"""
    if not value:
        return ""
    text = _TAG_RE.sub(" ", str(value))
    text = html.unescape(text)
    text = _WS_RE.sub(" ", text).strip()
    return text[:max_chars]


def make_item_id(url: str) -> str:
    return hashlib.sha1(url.strip().encode("utf-8")).hexdigest()[:12]


def _entry_datetime(entry: Any) -> tuple[float | None, str | None]:
    """从 feedparser 条目提取发布时间：优先 *_parsed，其次解析原始字符串。"""
    for key in ("published_parsed", "updated_parsed"):
        parsed = entry.get(key)
        if parsed:
            try:
                ts = float(calendar.timegm(parsed))
                return ts, datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
            except (TypeError, ValueError, OverflowError):
                pass
    for key in ("published", "updated"):
        raw = entry.get(key)
        if raw:
            try:
                dt = parsedate_to_datetime(str(raw))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                dt = dt.astimezone(timezone.utc)
                return dt.timestamp(), dt.isoformat()
            except (TypeError, ValueError, OverflowError):
                continue
    return None, None


def _entry_summary(entry: Any, max_chars: int) -> str:
    for key in ("summary", "description"):
        text = clean_text(entry.get(key), max_chars)
        if text:
            return text
    content = entry.get("content")
    if isinstance(content, list) and content:
        return clean_text(content[0].get("value"), max_chars)
    return ""


def _to_item(entry: Any, feed: dict[str, Any], summary_chars: int) -> Item | None:
    title = clean_text(entry.get("title"), 300)
    url = str(entry.get("link") or entry.get("id") or "").strip()
    if not title or not url:
        return None
    ts, iso = _entry_datetime(entry)
    return Item(
        id=make_item_id(url),
        title=title,
        url=url,
        source_id=feed["id"],
        source_name=feed["name"],
        track=feed["track"],
        lang=feed["lang"],
        published_at=iso,
        published_ts=ts,
        summary=_entry_summary(entry, summary_chars),
        extra={"feed_weight": feed.get("weight", 1.0), "feed_kind": feed.get("kind", "media")},
    )


# ============================================================
# 网络层：requests -> curl 兜底
# ============================================================


def _decode_output(data: bytes) -> str:
    for encoding in ("utf-8", "gbk"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _curl_get(url: str, headers: dict[str, str], timeout: float) -> tuple[bytes, int]:
    """curl 兜底传输：部分本地网络/安全软件会重置 Python(OpenSSL) 的 TLS 握手，而 curl 可正常访问。"""
    cmd = ["curl", "-sS", "-L", "--max-time", str(max(5, int(timeout))), "-w", "\n%{http_code}"]
    if os.name == "nt":
        # Windows 自带 curl 走 Schannel，离线环境下吊销检查会报 CRYPT_E_REVOCATION_OFFLINE
        cmd.append("--ssl-no-revoke")
    for key, value in headers.items():
        cmd += ["-H", f"{key}: {value}"]
    cmd.append(url)
    proc = subprocess.run(cmd, capture_output=True, timeout=timeout + 15)
    if proc.returncode != 0:
        stderr = _decode_output(proc.stderr).strip()[:200]
        raise RuntimeError(f"curl 退出码 {proc.returncode}: {stderr}")
    body = proc.stdout
    separator = body.rfind(b"\n")
    if separator == -1:
        raise RuntimeError("curl 输出无法解析")
    status_text = body[separator + 1 :].strip().decode("ascii", errors="replace")
    return body[:separator], int(status_text or 0)


def _http_get(url: str, headers: dict[str, str], timeout: float) -> tuple[bytes, int]:
    """GET 返回 (响应体, 状态码)。优先 requests；连接/TLS 层异常时自动回退 curl。"""
    try:
        response = requests.get(url, headers=headers, timeout=timeout)
        return response.content, response.status_code
    except requests.exceptions.RequestException as exc:
        logger.warning("requests 抓取异常（%s: %s），改用 curl 兜底: %s", type(exc).__name__, str(exc)[:120], url)
    return _curl_get(url, headers, timeout)


# ============================================================
# 解析器
# ============================================================


def _parse_rss(content: bytes, feed: dict[str, Any], summary_chars: int) -> list[Item]:
    parsed = feedparser.parse(content)
    items: list[Item] = []
    for raw in parsed.entries:
        item = _to_item(raw, feed, summary_chars)
        if item is not None:
            items.append(item)
    if not items and not feed.get("allow_empty"):
        exc = parsed.get("bozo_exception")
        hint = f"{type(exc).__name__}: {exc}" if exc else "无条目，可能返回了 HTML 页面或空 Feed"
        raise ValueError(f"未解析到任何条目（{hint}）")
    return items


def _parse_hn(content: bytes, feed: dict[str, Any], summary_chars: int) -> list[Item]:
    """Hacker News Algolia API（JSON）解析：高赞/Show HN 帖子的分数、评论数与自述文本用于早期信号加权。"""
    text = content.decode("utf-8", errors="replace")
    payload = json.loads(text)
    hits = payload.get("hits") if isinstance(payload, dict) else None
    if not isinstance(hits, list):
        raise ValueError("HN API 返回中没有 hits 列表")
    items: list[Item] = []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        title = clean_text(hit.get("title"), 300)
        object_id = str(hit.get("objectID") or "").strip()
        if not title or not object_id:
            continue
        url = str(hit.get("url") or f"https://news.ycombinator.com/item?id={object_id}").strip()
        created = hit.get("created_at_i")
        ts = float(created) if isinstance(created, (int, float)) else None
        iso = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts else None
        points = hit.get("points")
        comments = hit.get("num_comments")
        author = str(hit.get("author") or "").strip()
        story_text = clean_text(hit.get("story_text"), max(0, summary_chars - 60))
        meta = f"Hacker News {points if points is not None else '?'} 分 / {comments if comments is not None else '?'} 评论"
        if author:
            meta += f" · by {author}"
        summary = (f"{meta} · {story_text}" if story_text else meta)[:summary_chars]
        items.append(
            Item(
                id=make_item_id(url),
                title=title,
                url=url,
                source_id=feed["id"],
                source_name=feed["name"],
                track=feed["track"],
                lang=feed["lang"],
                published_at=iso,
                published_ts=ts,
                summary=summary,
                extra={"feed_weight": feed.get("weight", 1.0), "feed_kind": feed.get("kind", "media")},
            )
        )
    if not items and not feed.get("allow_empty"):
        raise ValueError("HN API 返回了空的 hits")
    return items


def _parser_for(feed: dict[str, Any], summary_chars: int) -> Callable[[bytes], list[Item]]:
    if feed.get("type") == "hn":
        return lambda content: _parse_hn(content, feed, summary_chars)
    return lambda content: _parse_rss(content, feed, summary_chars)


# ============================================================
# 抓取（含重试与健康记录）
# ============================================================


def _run_fetch(
    feed: dict[str, Any],
    timeout: float,
    retries: int,
    parser: Callable[[bytes], list[Item]],
) -> tuple[list[Item], dict[str, Any]]:
    started = time.monotonic()
    http_status: int | None = None
    last_error = ""
    attempts = max(1, int(retries))
    headers = {"User-Agent": USER_AGENT, "Accept": ACCEPT_HEADER}

    for attempt in range(1, attempts + 1):
        try:
            content, http_status = _http_get(feed["url"], headers=headers, timeout=timeout)
            if http_status >= 400 or http_status == 0:
                raise ValueError(f"HTTP {http_status}")
            items = parser(content)
            return items, {
                "id": feed["id"],
                "name": feed["name"],
                "url": feed["url"],
                "track": feed["track"],
                "type": feed.get("type", "rss"),
                "ok": True,
                "http_status": http_status,
                "items_total": len(items),
                "attempts": attempt,
                "duration_ms": int((time.monotonic() - started) * 1000),
                "error": None,
            }
        except Exception as exc:  # noqa: BLE001 — 单源任何异常都必须被隔离
            last_error = f"{type(exc).__name__}: {exc}"[:300]
            logger.warning("[%s] 第 %d/%d 次抓取失败: %s", feed["id"], attempt, attempts, last_error)
            if attempt < attempts:
                time.sleep(min(2.0 * attempt, 5.0))

    return [], {
        "id": feed["id"],
        "name": feed["name"],
        "url": feed["url"],
        "track": feed["track"],
        "type": feed.get("type", "rss"),
        "ok": False,
        "http_status": http_status,
        "items_total": 0,
        "attempts": attempts,
        "duration_ms": int((time.monotonic() - started) * 1000),
        "error": last_error or "unknown error",
    }


def fetch_feed(
    feed: dict[str, Any],
    timeout: float = 20,
    retries: int = 2,
    summary_chars: int = 200,
) -> tuple[list[Item], dict[str, Any]]:
    """抓取单个源（RSS/Atom 或 HN API）；失败只记录健康日志，绝不向外抛异常。"""
    return _run_fetch(feed, timeout, retries, _parser_for(feed, summary_chars))


def fetch_all(
    feeds: list[dict[str, Any]],
    timeout: float = 20,
    retries: int = 2,
    summary_chars: int = 200,
    max_workers: int = 6,
) -> tuple[list[Item], list[dict[str, Any]]]:
    """并发抓取所有源；返回 (全部条目, 各源健康记录)。顺序与 feeds 配置一致。"""
    items: list[Item] = []
    health: list[dict[str, Any]] = []
    if not feeds:
        return items, health

    with ThreadPoolExecutor(max_workers=min(max_workers, len(feeds))) as pool:
        futures = [pool.submit(fetch_feed, feed, timeout, retries, summary_chars) for feed in feeds]
        for feed, future in zip(feeds, futures):
            try:
                feed_items, feed_health = future.result()
            except Exception as exc:  # 理论上不会发生，再兜一层
                feed_items = []
                feed_health = {
                    "id": feed["id"],
                    "name": feed["name"],
                    "url": feed["url"],
                    "track": feed["track"],
                    "type": feed.get("type", "rss"),
                    "ok": False,
                    "http_status": None,
                    "items_total": 0,
                    "attempts": 0,
                    "duration_ms": 0,
                    "error": f"{type(exc).__name__}: {exc}"[:300],
                }
            items.extend(feed_items)
            health.append(feed_health)
    return items, health
