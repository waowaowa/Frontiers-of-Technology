"""站内精读（原文编译）：

在 GitHub Actions（海外节点）抓取入选信号的原文网页，抽取正文文本，
交给 LLM 编译成中文长摘要写入记录的 deep_read 字段。
这样在微信里（无法直接访问国外原文/开梯子又影响微信）也能在站内读完原文要点，不必跳转外网。
抓取失败（付费墙、反爬、超时）返回空字符串，绝不阻断主流程。
"""
from __future__ import annotations

import html
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from src.fetch import USER_AGENT, _http_get

logger = logging.getLogger(__name__)

_ACCEPT_HTML = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
_STRIP_BLOCKS_RE = re.compile(
    r"(?is)<(script|style|noscript|svg|head|nav|footer|aside|form|iframe|template)[^>]*>.*?</\1>"
)
_ARTICLE_RE = re.compile(r"(?is)<article[^>]*>(.*?)</article>")
_MAIN_RE = re.compile(r"(?is)<main[^>]*>(.*?)</main>")
_PARAGRAPH_RE = re.compile(r"(?is)<p[^>]*>(.*?)</p>")
_BREAK_RE = re.compile(r"(?is)<br\s*/?>")
_BLOCK_END_RE = re.compile(r"(?is)</(p|div|h[1-6]|li|section|blockquote|tr)>")
_ANY_TAG_RE = re.compile(r"(?s)<[^>]+>")
_SPACES_RE = re.compile(r"[ \t\r\f\v]+")
_BLANK_LINES_RE = re.compile(r"\n\s*\n+")


def _clean_fragment(fragment: str) -> str:
    text = _BREAK_RE.sub("\n", fragment)
    text = _BLOCK_END_RE.sub("\n", text)
    text = _ANY_TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = _SPACES_RE.sub(" ", text)
    text = _BLANK_LINES_RE.sub("\n", text)
    return text.strip()


def extract_article_text(html_text: str, max_chars: int = 2600) -> str:
    """从 HTML 中抽取正文：优先 <article>/<main> 里的段落；抽不到足够文字时退化为整页纯文本。"""
    if not html_text:
        return ""
    body = _STRIP_BLOCKS_RE.sub(" ", html_text)
    scope = body
    for pattern in (_ARTICLE_RE, _MAIN_RE):
        match = pattern.search(body)
        if match and len(match.group(1)) > 800:
            scope = match.group(1)
            break
    paragraphs = [_clean_fragment(p) for p in _PARAGRAPH_RE.findall(scope)]
    paragraphs = [p for p in paragraphs if len(p) >= 30]
    if sum(len(p) for p in paragraphs) >= 200:
        text = "\n".join(paragraphs)
    else:
        text = _clean_fragment(scope)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text[:max_chars].strip()


def fetch_article_text(url: str, max_chars: int = 2600, timeout: float = 15) -> str:
    """抓取一篇文章并抽取正文；任何异常/非 HTML/内容过短都返回空字符串。"""
    try:
        content, status = _http_get(url, headers={"User-Agent": USER_AGENT, "Accept": _ACCEPT_HTML}, timeout=timeout)
        if status >= 400 or status == 0 or not content:
            return ""
        if len(content) > 2_500_000:  # 超大页面直接放弃，避免浪费内存
            return ""
        html_text = content.decode("utf-8", errors="replace")
        if "<html" not in html_text.lower()[:3000] and "<body" not in html_text.lower()[:3000] and "<p" not in html_text.lower():
            return ""
        text = extract_article_text(html_text, max_chars=max_chars)
        if len(text) < 120:
            return ""
        return text
    except Exception as exc:  # noqa: BLE001 — 单篇失败不影响其他文章
        logger.debug("站内精读抓取失败 %s：%s", url, str(exc)[:120])
        return ""


def fetch_article_texts(
    articles: list[dict[str, Any]],
    max_chars: int = 2600,
    timeout: float = 15,
    max_workers: int = 4,
) -> dict[str, str]:
    """并发抓取多篇正文，返回 {id: text}（抓不到的 id 不在字典里或为空字符串）。"""
    if not articles:
        return {}
    results: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=min(max_workers, len(articles))) as pool:
        futures = {
            pool.submit(fetch_article_text, str(article.get("url") or ""), max_chars, timeout): str(article.get("id"))
            for article in articles
            if article.get("url")
        }
        for future, article_id in futures.items():
            try:
                results[article_id] = future.result() or ""
            except Exception:  # noqa: BLE001
                results[article_id] = ""
    return results
