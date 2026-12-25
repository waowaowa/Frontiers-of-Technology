"""事件聚类：把同一事件的多条报道合并为 1 条核心信号候选（确定性规则，不依赖 LLM）。"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from src.dedupe import canonical_url, title_key
from src.fetch import Item

logger = logging.getLogger(__name__)

# 聚类阈值：宁可少合并，不可把两件事混成一条
SEQ_THRESHOLD = 0.72
TOKEN_JACCARD_THRESHOLD = 0.55
MIN_SHARED_TOKENS = 3

MAX_LINKS_PER_CLUSTER = 5          # 每条核心信号最多附 5 条报道链接
RESONANCE_BOOST_PER_EXTRA = 0.08   # 多源同时报道同一事件 → 权重上升
MAX_RESONANCE_MEMBERS = 4          # 共振加成封顶

_LATIN_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "over", "after",
    "about", "will", "are", "was", "were", "has", "have", "its", "their", "you",
    "your", "our", "not", "but", "how", "why", "what", "when", "who", "new", "now",
    "can", "could", "would", "should", "more", "most", "than", "then", "they",
}
_CJK_STOP_CHARS = set("的了是在和与及对为把被将也就都而之其这那一个我们你他她它于从到上中下里外后前年月日")
_WORD_RE = re.compile(r"[a-z0-9]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")


def _tokens(title: str) -> set[str]:
    """英文取实词，中文取相邻二字组；用于判断两条标题是否在说同一件事。"""
    lowered = title.lower()
    tokens = {word for word in _WORD_RE.findall(lowered) if len(word) >= 3 and word not in _LATIN_STOPWORDS}
    for segment in _CJK_RE.findall(title):
        cleaned = "".join(ch for ch in segment if ch not in _CJK_STOP_CHARS)
        if len(cleaned) == 1:
            tokens.add(cleaned)
        for index in range(len(cleaned) - 1):
            tokens.add(cleaned[index : index + 2])
    return tokens


def _is_same_event(a: Item, b: Item) -> bool:
    if canonical_url(a.url) == canonical_url(b.url):
        return True
    key_a, key_b = title_key(a.title), title_key(b.title)
    if not key_a or not key_b:
        return False
    if key_a == key_b:
        return True
    shorter, longer = sorted((key_a, key_b), key=len)
    if len(shorter) >= 12 and shorter in longer:
        return True
    if SequenceMatcher(None, key_a, key_b).ratio() >= SEQ_THRESHOLD:
        return True
    tokens_a, tokens_b = _tokens(a.title), _tokens(b.title)
    if tokens_a and tokens_b:
        shared = len(tokens_a & tokens_b)
        union = len(tokens_a | tokens_b)
        if shared >= MIN_SHARED_TOKENS and shared / union >= TOKEN_JACCARD_THRESHOLD:
            return True
    return False


@dataclass
class Cluster:
    """一个事件簇：items[0] 是代表条目（分数最高），其余为交叉印证/政策/反方报道。"""

    id: str
    items: list[Item]
    score: float
    pre_entities: list[str] = field(default_factory=list)     # 确定性别名匹配出的实体（LLM 调用前）
    entity_history: list[dict[str, Any]] = field(default_factory=list)  # 过去 30 天的历史线索

    @property
    def representative(self) -> Item:
        return self.items[0]

    @property
    def sources(self) -> list[dict[str, str]]:
        seen: dict[str, dict[str, str]] = {}
        for item in self.items:
            if item.source_id not in seen:
                seen[item.source_id] = {"id": item.source_id, "name": item.source_name, "lang": item.lang}
        return list(seen.values())

    def links(self, max_links: int = MAX_LINKS_PER_CLUSTER) -> list[dict[str, Any]]:
        """报道簇链接与关系标签：[原始] / [交叉印证] / [政策]（[反方] 由后续 LLM 标记覆盖）。"""
        out: list[dict[str, Any]] = []
        for index, item in enumerate(self.items[:max_links]):
            if index == 0:
                relation = "原始"
            elif item.extra.get("feed_kind") == "policy":
                relation = "政策"
            else:
                relation = "交叉印证"
            out.append(
                {
                    "title": item.title,
                    "url": item.url,
                    "relation": relation,
                    "source": item.source_name,
                    "lang": item.lang,
                    "published_at": item.published_at,
                }
            )
        return out

    def merged_summary(self, max_chars: int) -> str:
        """代表条目的摘要优先，其余成员依次补充，总长度截断。"""
        parts = [item.summary.strip() for item in self.items if item.summary and item.summary.strip()]
        merged = " ｜ ".join(parts)
        return merged[:max_chars]


def merge_clusters(clusters: list[Cluster]) -> Cluster:
    """把多个事件簇合并为一个（LLM 判定为同一事件时使用）：items 按分数降序，分最高者为代表。"""
    items = [item for cluster in clusters for item in cluster.items]
    items.sort(key=lambda it: (-it.score, it.id))
    rep = items[0]
    extra_members = min(len(items), MAX_RESONANCE_MEMBERS) - 1
    score = round(rep.score + RESONANCE_BOOST_PER_EXTRA * max(0, extra_members), 3)
    return Cluster(id="c" + rep.id, items=items, score=score)


def cluster_items(items: list[Item], max_links: int = MAX_LINKS_PER_CLUSTER) -> list[Cluster]:
    """贪心聚类：按分数从高到低，标题高度相似或同 URL 的条目归入同一簇。"""
    ordered = sorted(items, key=lambda it: (-it.score, it.id))
    buckets: list[list[Item]] = []
    for item in ordered:
        for bucket in buckets:
            if _is_same_event(bucket[0], item):
                bucket.append(item)
                break
        else:
            buckets.append([item])

    clusters: list[Cluster] = []
    for bucket in buckets:
        rep = bucket[0]
        extra_members = min(len(bucket), MAX_RESONANCE_MEMBERS) - 1
        score = round(rep.score + RESONANCE_BOOST_PER_EXTRA * max(0, extra_members), 3)
        clusters.append(Cluster(id="c" + rep.id, items=bucket, score=score))
    clusters.sort(key=lambda c: (-c.score, c.id))

    merged = len(items) - len(clusters)
    if merged:
        logger.info("事件聚类：%d 条报道 -> %d 个事件（%d 条报道被合并进相关事件簇）", len(items), len(clusters), merged)
    return clusters
