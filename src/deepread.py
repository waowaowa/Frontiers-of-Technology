"""站内精读（原文编译）：

在 GitHub Actions（海外节点）抓取入选信号的原文网页，抽取正文文本，
交给 LLM 编译成中文长摘要写入记录的 deep_read 字段。
这样在微信里（无法直接访问国外原文/开梯子又影响微信）也能在站内读完原文要点，不必跳转外网。

针对 Google News RSS 的跳转链接（news.google.com/rss/articles/...）会先解析出真实发布页 URL：
  1) 解码老格式 base64 载荷里的 URL；
  2) 请求文章页，匹配 data-n-au / meta refresh / JS 跳转 / data-n-a-sg+ts 后调 batchexecute；
  3) 全失败则视为抓取受限，由流水线生成「基于标题与 RSS 摘要」的受限速读兜底。
任何抓取失败都不会阻断主流程。
"""
from __future__ import annotations

import base64
import html
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import quote, unwrap, urlsplit

import requests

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
_URL_IN_TEXT_RE = re.compile(r"https?://[^\s\"'<>\\]+")

_GOOGLE_HOSTS = ("news.google.com", "www.google.com", "google.com", "consent.google.com", "accounts.google.com")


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


# ============================================================
# Google News 跳转链接解析
# ============================================================


def is_google_news_url(url: str) -> bool:
    try:
        host = urlsplit(url).netloc.lower()
    except ValueError:
        return False
    return host.endswith("news.google.com")


def _usable_url(candidate: str) -> bool:
    candidate = html.unescape(candidate or "").strip().strip('"').rstrip(".,);")
    if not candidate.startswith("http"):
        return False
    try:
        host = urlsplit(candidate).netloc.lower()
    except ValueError:
        return False
    if not host or any(host == g or host.endswith("." + g) for g in _GOOGLE_HOSTS):
        return False
    return True


def _decode_old_style(article_id: str) -> str:
    """老格式 CBMi...：base64url 解码后的 protobuf 字节里直接含原文 URL。"""
    try:
        padded = article_id + "=" * (-len(article_id) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    except Exception:
        return ""
    for match in _URL_IN_TEXT_RE.findall(raw.decode("utf-8", errors="ignore")):
        if _usable_url(match):
            return match
    # 有些载荷把 URL 放在长度前缀之后，尝试按 latin-1 再扫一次
    for match in _URL_IN_TEXT_RE.findall(raw.decode("latin-1", errors="ignore")):
        if _usable_url(match):
            return match
    return ""


def _extract_url_from_page(page_text: str) -> str:
    patterns = (
        r'data-n-au="(https?://[^"]+)"',
        r'<meta[^>]+http-equiv=["\']refresh["\'][^>]+url=([^"\'>\s]+)',
        r'window\.location(?:\.replace|\.assign)?\(\s*["\'](https?://[^"\']+)["\']',
        r'location\.href\s*=\s*["\'](https?://[^"\']+)["\']',
    )
    for pattern in patterns:
        match = re.search(pattern, page_text, flags=re.IGNORECASE)
        if match and _usable_url(match.group(1)):
            return html.unescape(match.group(1))
    return ""


def _resolve_via_batchexecute(source_url: str, article_id: str, timeout: float) -> str:
    """新格式 AU_yqL...：先请求文章页拿 signature/timestamp，再调 Google 的 batchexecute 接口换真实 URL。"""
    headers = {"User-Agent": USER_AGENT, "Accept": _ACCEPT_HTML}
    page = requests.get(source_url, headers=headers, timeout=timeout)
    page_text = page.text or ""
    sig_match = re.search(r'data-n-a-sg="([^"]+)"', page_text)
    ts_match = re.search(r'data-n-a-ts="([^"]+)"', page_text)
    from_page = _extract_url_from_page(page_text)
    if from_page:
        return from_page
    if not (sig_match and ts_match):
        return ""
    signature = sig_match.group(1)
    timestamp = ts_match.group(1)
    inner = [
        "garturlreq",
        [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None, 0, 1],
         "X", "X", 1, [2, 3, 4, 8], 1, 0, "655000234", 0, 0, None, 0],
        article_id,
        int(timestamp) if timestamp.isdigit() else timestamp,
        signature,
    ]
    payload = [["Fbv4je", json.dumps(inner, ensure_ascii=False), None, "generic"]]
    form = "f.req=" + quote(json.dumps([[payload]], ensure_ascii=False))
    resp = requests.post(
        "https://news.google.com/_/DotsSplashUi/data/batchexecute",
        data=form,
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
        },
        timeout=timeout,
    )
    body = resp.text or ""
    # 响应里会出现 "garturlres","<真实URL>"
    marker = re.search(r'garturlres\\?"\s*,\s*\\?"(https?://[^"\\]+)', body)
    if marker and _usable_url(marker.group(1)):
        return marker.group(1)
    for match in _URL_IN_TEXT_RE.findall(body):
        candidate = match.replace("\\u003d", "=").replace("\\u0026", "&").replace("\\/", "/")
        if _usable_url(candidate) and "batchexecute" not in candidate:
            return candidate
    return ""


def resolve_google_news_url(source_url: str, timeout: float = 12) -> str:
    """把 Google News RSS 的跳转链接解析成真实发布页 URL；失败返回空字符串。"""
    if not is_google_news_url(source_url):
        return ""
    match = re.search(r"/articles/([^?&#/]+)", source_url)
    if not match:
        return ""
    article_id = match.group(1)
    decoded = _decode_old_style(article_id)
    if decoded:
        return decoded
    try:
        return _resolve_via_batchexecute(source_url, article_id, timeout)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Google News 链接解析失败 %s：%s", source_url[:80], str(exc)[:120])
        return ""


# ============================================================
# 抓取 + 正文抽取
# ============================================================


def fetch_article_detail(url: str, max_chars: int = 2600, timeout: float = 15) -> dict[str, str]:
    """抓取一篇文章，返回 {"text": 正文摘录, "resolved_url": 真实发布页(若解析过 Google News)}。"""
    resolved_url = ""
    target = url
    try:
        if is_google_news_url(url):
            resolved_url = resolve_google_news_url(url, timeout=min(12.0, max(5.0, timeout)))
            if not resolved_url:
                return {"text": "", "resolved_url": ""}
            target = resolved_url
        content, status = _http_get(target, headers={"User-Agent": USER_AGENT, "Accept": _ACCEPT_HTML}, timeout=timeout)
        if status >= 400 or status == 0 or not content or len(content) > 2_500_000:
            return {"text": "", "resolved_url": resolved_url}
        html_text = content.decode("utf-8", errors="replace")
        if "<html" not in html_text.lower()[:3000] and "<body" not in html_text.lower()[:3000] and "<p" not in html_text.lower():
            return {"text": "", "resolved_url": resolved_url}
        text = extract_article_text(html_text, max_chars=max_chars)
        if len(text) < 120:
            return {"text": "", "resolved_url": resolved_url}
        return {"text": text, "resolved_url": resolved_url}
    except Exception as exc:  # noqa: BLE001 — 单篇失败不影响其他文章
        logger.debug("站内精读抓取失败 %s：%s", url, str(exc)[:120])
        return {"text": "", "resolved_url": resolved_url}


def fetch_article_text(url: str, max_chars: int = 2600, timeout: float = 15) -> str:
    return fetch_article_detail(url, max_chars=max_chars, timeout=timeout).get("text", "")


def fetch_article_details(
    articles: list[dict[str, Any]],
    max_chars: int = 2600,
    timeout: float = 15,
    max_workers: int = 4,
) -> dict[str, dict[str, str]]:
    """并发抓取多篇，返回 {id: {"text": ..., "resolved_url": ...}}。"""
    if not articles:
        return {}
    results: dict[str, dict[str, str]] = {}
    with ThreadPoolExecutor(max_workers=min(max_workers, len(articles))) as pool:
        futures = {
            pool.submit(fetch_article_detail, str(article.get("url") or ""), max_chars, timeout): str(article.get("id"))
            for article in articles
            if article.get("url")
        }
        for future, article_id in futures.items():
            try:
                results[article_id] = future.result() or {"text": "", "resolved_url": ""}
            except Exception:  # noqa: BLE001
                results[article_id] = {"text": "", "resolved_url": ""}
    return results


def fetch_article_texts(
    articles: list[dict[str, Any]],
    max_chars: int = 2600,
    timeout: float = 15,
    max_workers: int = 4,
) -> dict[str, str]:
    """兼容旧接口：只返回 {id: text}。"""
    details = fetch_article_details(articles, max_chars=max_chars, timeout=timeout, max_workers=max_workers)
    return {article_id: str(info.get("text") or "") for article_id, info in details.items()}
