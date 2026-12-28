"""主流水线：抓取 -> 时间窗过滤/打分 -> 事件聚类 -> 实体历史检索 -> LLM 摘要
-> 写入 JSONL 账本 -> 更新实体账本 -> 生成静态站 -> 微信推送。
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src import deepread, llm, push, radar
from src import entities as entity_ledger
from src.cluster import Cluster, cluster_items, merge_clusters
from src.config import PROJECT_ROOT, env, load_config, load_env
from src.fetch import Item, fetch_all

logger = logging.getLogger(__name__)

BEIJING_TZ = timezone(timedelta(hours=8))
DATA_DIR = PROJECT_ROOT / "data"
HEALTH_DIR = DATA_DIR / "health"
MERGE_SUMMARY_CHARS = 400  # 聚类后送给 LLM 的合并摘要上限（单条摘要 ≤200 字）


def beijing_now() -> datetime:
    return datetime.now(BEIJING_TZ)


def _fmt_beijing(iso: str | None) -> str:
    """把 ISO 时间转成北京时间展示；解析失败则原样截断。"""
    if not iso:
        return "无时间"
    try:
        return datetime.fromisoformat(iso).astimezone(BEIJING_TZ).strftime("%m-%d %H:%M")
    except ValueError:
        return iso[:16]


def filter_by_window(items: list[Item], window_hours: float, now_ts: float) -> list[Item]:
    """只保留过去 window_hours 内的条目；没有发布时间的条目保留（无法判断新旧）。"""
    kept: list[Item] = []
    for item in items:
        if item.published_ts is None:
            kept.append(item)
            continue
        age = now_ts - item.published_ts
        if age < -3600 or age <= window_hours * 3600:  # 未来时间（站点时区异常）也纳入
            kept.append(item)
    return kept


def score_items(
    items: list[Item],
    tracks: dict[str, Any],
    window_hours: float,
    now_ts: float,
) -> list[Item]:
    """确定性打分：轨道权重 × 源权重 + 时效加成（0~0.3）。"""
    for item in items:
        track_weight = float((tracks.get(item.track) or {}).get("weight", 1.0))
        feed_weight = float(item.extra.get("feed_weight", 1.0))
        if item.published_ts is None:
            recency = 0.15
        else:
            age_hours = max(0.0, (now_ts - item.published_ts) / 3600.0)
            recency = max(0.0, 1.0 - age_hours / max(1.0, window_hours)) * 0.3
        item.score = round(track_weight * feed_weight + recency, 3)
    return items


def select_clusters(
    clusters: list[Cluster],
    limit: int,
    track_quota: dict[str, float] | None = None,
    per_source_cap: int = 2,
) -> list[Cluster]:
    """按三轨配额 + 单源上限挑选候选，保证多源多轨都有位置，避免单一源刷屏。"""
    if limit <= 0:
        return []
    quota_map = {str(k): float(v) for k, v in (track_quota or {"A": 0.4, "B": 0.3, "C": 0.3}).items()}
    tracks = ("A", "B", "C")

    quotas = {track: int(limit * quota_map.get(track, 0.0)) for track in tracks}
    remainder = limit - sum(quotas.values())
    if remainder > 0:
        # 余数按小数部分从大到小补
        order = sorted(tracks, key=lambda t: (-(limit * quota_map.get(t, 0.0) - quotas[t]), t))
        for index in range(remainder):
            quotas[order[index % len(order)]] += 1

    selected: list[Cluster] = []
    used_ids: set[str] = set()
    source_counts: dict[str, int] = {}

    def try_add(cluster: Cluster, cap: int) -> bool:
        if cluster.id in used_ids:
            return False
        source_id = cluster.representative.source_id
        if source_counts.get(source_id, 0) >= cap:
            return False
        used_ids.add(cluster.id)
        source_counts[source_id] = source_counts.get(source_id, 0) + 1
        selected.append(cluster)
        return True

    by_track = {track: [c for c in clusters if c.representative.track == track] for track in tracks}
    for track in tracks:
        picked = 0
        for cluster in by_track[track]:
            if picked >= quotas[track]:
                break
            if try_add(cluster, per_source_cap):
                picked += 1

    # 名额未用满（某轨候选不足）时：先按单源上限补齐，再放宽上限兜底
    if len(selected) < limit:
        for cluster in clusters:
            if len(selected) >= limit:
                break
            try_add(cluster, per_source_cap)
    if len(selected) < limit:
        for cluster in clusters:
            if len(selected) >= limit:
                break
            if cluster.id in used_ids:
                continue
            used_ids.add(cluster.id)
            selected.append(cluster)

    selected.sort(key=lambda cluster: (-cluster.score, cluster.id))
    return selected


def cluster_brief(cluster: Cluster) -> dict[str, Any]:
    """送给 LLM 聚类步骤的精简描述。"""
    rep = cluster.representative
    return {
        "id": cluster.id,
        "track": rep.track,
        "sources": [source["name"] for source in cluster.sources],
        "titles": [item.title for item in cluster.items[:2]],
        "summary": cluster.merged_summary(160),
    }


def llm_merge_clusters(clusters: list[Cluster]) -> list[Cluster]:
    """LLM 辅助聚类：把跨语言/跨角度报道同一事件的确定性簇合并；任何失败都回退为原样返回。"""
    if len(clusters) < 2:
        return clusters
    try:
        groups = llm.group_events([cluster_brief(cluster) for cluster in clusters])
    except llm.LLMUnavailable as exc:
        logger.warning("LLM 辅助聚类不可用，沿用确定性聚类结果：%s", exc)
        return clusters
    except Exception as exc:  # noqa: BLE001 — 聚类是增强项，失败绝不阻断主流程
        logger.warning("LLM 辅助聚类异常，沿用确定性聚类结果：%s", exc)
        return clusters

    by_id = {cluster.id: cluster for cluster in clusters}
    merged: list[Cluster] = []
    seen: set[str] = set()
    for group in groups:
        members = [by_id[cid] for cid in group if cid in by_id and cid not in seen]
        for member in members:
            seen.add(member.id)
        if len(members) == 1:
            merged.append(members[0])
        elif members:
            merged.append(merge_clusters(members))
    for cluster in clusters:
        if cluster.id not in seen:
            merged.append(cluster)
    merged.sort(key=lambda cluster: (-cluster.score, cluster.id))
    if len(merged) < len(clusters):
        logger.info("LLM 跨源合并：%d 个确定性事件 -> %d 个事件", len(clusters), len(merged))
    return merged


def prepare_clusters(
    clusters: list[Cluster],
    ledger: dict[str, Any],
    alias_index: entity_ledger.AliasIndex,
    today: Any,
) -> None:
    """LLM 调用前的确定性准备：别名匹配实体 + 从实体账本取过去 30 天的历史线索。"""
    for cluster in clusters:
        text = " ".join(f"{item.title} {item.summary}" for item in cluster.items[:3])
        cluster.pre_entities = alias_index.find_in_text(text)[: entity_ledger.MAX_ENTITIES_PER_RECORD]
        cluster.entity_history = entity_ledger.recent_history(
            ledger, cluster.pre_entities, today=today, days=entity_ledger.LOOKBACK_DAYS
        )


def cluster_candidate(cluster: Cluster) -> dict[str, Any]:
    """把事件簇转成送给 LLM 的候选（控制 Token：标题最多 3 条、合并摘要 ≤400 字）。"""
    rep = cluster.representative
    return {
        "id": cluster.id,
        "track": rep.track,
        "sources": [source["name"] for source in cluster.sources],
        "langs": [source["lang"] for source in cluster.sources],
        "titles": [item.title for item in cluster.items[:3]],
        "summary": cluster.merged_summary(MERGE_SUMMARY_CHARS),
        "published": rep.published_at or "",
        "links": [
            {"url": link["url"], "source": link["source"], "title": link["title"]}
            for link in cluster.links()
        ],
        "entity_hints": cluster.pre_entities,
        "known_entities": cluster.entity_history,
    }


def build_fallback(selected: list[Cluster]) -> dict[str, Any]:
    """LLM 不可用时的降级结果：仅标题 + 原文摘要，明确标注未经 LLM 解读。"""
    out_items = [
        {
            "id": cluster.id,
            "headline": cluster.representative.title[:80],
            "fact": (cluster.merged_summary(160) or cluster.representative.title)[:160],
            "insight": "",
            "risk": f"{llm.RISK_TAG} 本次未经过 LLM 解读，仅提供标题与原文摘要。",
            "concept": "",
            "entities": list(cluster.pre_entities),
            "fields": [],
            "trend": "",
            "opposing_urls": [],
        }
        for cluster in selected
    ]
    wildcard = next((cluster for cluster in selected if cluster.representative.track == "C"), selected[0]) if selected else None
    return {
        "provider": "fallback",
        "model": "none",
        "items": out_items,
        "wildcard_id": wildcard.id if wildcard else "",
        "degraded": True,
    }


def build_deep_reads(
    result: dict[str, Any],
    selected: list[Cluster],
    settings: dict[str, Any],
) -> tuple[dict[str, str], dict[str, str]]:
    """站内精读：抓取 Top N 原文正文并编译成中文长摘要；抓不到正文的条目用「标题+RSS摘要」生成受限速读兜底。
    返回 (deep_read_map, resolved_urls)；任何失败都不会抛出，不影响主流程。
    """
    cfg = settings.get("deep_read") or {}
    if not cfg.get("enabled", True) or result.get("degraded"):
        return {}, {}
    top_n = max(1, int(cfg.get("top_n", 15)))
    max_chars = max(400, int(cfg.get("max_chars", 2600)))
    timeout = float(cfg.get("fetch_timeout", 15))
    batch_size = max(1, int(cfg.get("batch_size", 5)))
    by_id = {cluster.id: cluster for cluster in selected}
    articles: list[dict[str, Any]] = []
    for llm_item in result.get("items", []):
        if len(articles) >= top_n:
            break
        cluster = by_id.get(llm_item.get("id"))
        if cluster is None:
            continue
        rep = cluster.representative
        if not rep.url:
            continue
        articles.append(
            {
                "id": cluster.id,
                "title": str(llm_item.get("headline") or rep.title),
                "source": rep.source_name,
                "url": rep.url,
                "rss_summary": rep.summary or "",
            }
        )
    if not articles:
        return {}, {}

    try:
        details = deepread.fetch_article_details(articles, max_chars=max_chars, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        logger.warning("站内精读正文抓取异常，改用受限速读兜底：%s", exc)
        details = {}

    resolved_urls: dict[str, str] = {}
    usable: list[dict[str, Any]] = []
    partial: list[dict[str, Any]] = []
    for article in articles:
        info = details.get(article["id"]) or {}
        text = str(info.get("text") or "")
        if info.get("resolved_url"):
            resolved_urls[article["id"]] = str(info["resolved_url"])
        if len(text) >= 120:
            usable.append({"id": article["id"], "title": article["title"], "source": article["source"], "url": article["url"], "text": text})
        else:
            fallback_text = (
                "标题：" + str(article.get("title") or "") +
                "\nRSS 摘要：" + (str(article.get("rss_summary") or "").strip() or "（无摘要）")
            )
            partial.append(
                {
                    "id": article["id"],
                    "title": article["title"],
                    "source": article["source"],
                    "url": article["url"],
                    "text": fallback_text,
                    "partial": True,
                }
            )

    def _compile(batch: list[dict[str, Any]], label: str) -> dict[str, str]:
        out: dict[str, str] = {}
        try:
            out = llm.deep_read(batch, settings)
        except llm.LLMUnavailable as exc:
            logger.warning("站内精读%s LLM 不可用，已跳过：%s", label, exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("站内精读%s LLM 异常，已跳过：%s", label, exc)
        return out

    summaries: dict[str, str] = {}
    # 1) 有完整正文的条目：分批编译
    for start in range(0, len(usable), batch_size):
        summaries.update(_compile(usable[start : start + batch_size], f"正文第 {start // batch_size + 1} 批"))
    # 2) 抓取受限的条目（Twitter/付费墙/Google News 解析失败）：基于标题 + RSS 摘要生成受限速读兜底
    partial_ids = {article["id"] for article in partial}
    for start in range(0, len(partial), batch_size):
        batch = partial[start : start + batch_size]
        compiled = _compile(batch, f"受限速读第 {start // batch_size + 1} 批")
        for article_id, text in compiled.items():
            if article_id in partial_ids and text and not text.startswith("（原文抓取受限"):
                text = "（原文抓取受限，以下基于标题与 RSS 摘要）" + text
            summaries[article_id] = text

    # 确定性兜底：LLM 漏掉/返回空的条目也必须有一条可读的速读（不依赖模型稳定性）
    for article in partial:
        if not summaries.get(article["id"]):
            title = str(article.get("title") or "").strip()
            rss = str(article.get("rss_summary") or "").strip()
            text = f"（原文抓取受限，以下基于标题与 RSS 摘要）{title}"
            if rss and rss not in title:
                text += "。" + rss
            summaries[article["id"]] = text[:320]
    for article in usable:
        if not summaries.get(article["id"]):
            summaries[article["id"]] = "（原文自动摘录，未经过 LLM 编译）" + str(article.get("text") or "")[:240]

    logger.info(
        "站内精读：完整正文 %d 篇、受限速读兜底 %d 篇、解析出真实链接 %d 个；编译成功 %d 篇",
        len(usable), len(partial), len(resolved_urls), len(summaries),
    )
    return summaries, resolved_urls


def build_records(
    date_str: str,
    clusters: list[Cluster],
    result: dict[str, Any],
    tracks: dict[str, Any],
    alias_index: entity_ledger.AliasIndex,
    deep_read_map: dict[str, str] | None = None,
    resolved_urls: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """把 LLM 输出与本地事件簇合并成落盘记录；URL 一律取自本地抓取结果，不信任模型给出的链接。"""
    by_id = {cluster.id: cluster for cluster in clusters}
    created_at = beijing_now().isoformat(timespec="seconds")
    records: list[dict[str, Any]] = []

    for index, llm_item in enumerate(result["items"]):
        cluster = by_id.get(llm_item["id"])
        if cluster is None:
            continue
        rep = cluster.representative
        links = cluster.links()
        resolved = (resolved_urls or {}).get(cluster.id, "")
        if resolved:
            # 把 Google News 等跳转链接替换成解析出的真实发布页（方便复制原文链接、也让归属域名更准确）
            for link in links:
                if link["url"] == rep.url:
                    link["url"] = resolved

        # [反方] 链接：只接受报道簇里真实存在的 URL（且不是代表条目本身）
        opposing_urls = {str(url).strip() for url in (llm_item.get("opposing_urls") or []) if str(url).strip()}
        has_opposing_source = False
        for link in links:
            if link["url"] in opposing_urls and link["url"] != rep.url:
                link["relation"] = "反方"
                has_opposing_source = True

        # 实体归一：LLM 返回的 + 确定性预识别的，按别名表映射到规范名
        entities: list[str] = []
        for raw_name in list(llm_item.get("entities") or []) + list(cluster.pre_entities):
            canonical = alias_index.normalize(raw_name)
            if canonical and canonical not in entities:
                entities.append(canonical)
        entities = entities[: entity_ledger.MAX_ENTITIES_PER_RECORD]

        # 风险视角：有抓取池内的反方链接可引用，否则强制标注 [模型推断，未验证]
        risk = str(llm_item.get("risk") or "").strip()
        if not has_opposing_source and not risk.startswith(llm.RISK_TAG):
            risk = f"{llm.RISK_TAG} {risk}"

        # 线索追踪：只有确实带入了历史线索的候选才允许保留 trend，且强制以 🔗 线索追踪： 开头
        trend = str(llm_item.get("trend") or "").strip()
        if cluster.entity_history and trend:
            if not trend.startswith(llm.TREND_TAG):
                trend = f"{llm.TREND_TAG} {trend}"
        else:
            trend = ""

        records.append(
            {
                "id": cluster.id,
                "date": date_str,
                "rank": index + 1,
                "track": rep.track,
                "track_name": str((tracks.get(rep.track) or {}).get("name", rep.track)),
                "headline": llm_item["headline"].strip(),
                "fact": llm_item["fact"].strip(),
                "insight": llm_item["insight"].strip(),
                "risk": risk,
                "concept": llm_item["concept"].strip(),
                "trend": trend,
                "entities": entities,
                "fields": [str(label).strip() for label in (llm_item.get("fields") or []) if str(label).strip()][:4],
                "deep_read": (deep_read_map or {}).get(cluster.id, ""),
                "original_title": rep.title,
                "summary_input": rep.summary,
                "url": resolved or rep.url,
                "source": {"id": rep.source_id, "name": rep.source_name, "lang": rep.lang},
                "sources": cluster.sources,
                "published_at": rep.published_at,
                "links": links,
                "wildcard": cluster.id == result["wildcard_id"],
                "llm": {
                    "provider": result["provider"],
                    "model": result["model"],
                    "degraded": bool(result["degraded"]),
                },
                "created_at": created_at,
            }
        )
    return records


def save_jsonl(date_str: str, records: list[dict[str, Any]]) -> Path:
    """按日分片落盘 data/YYYY-MM-DD.jsonl：以本次运行为准整体覆盖（同日重跑 = 最新一次运行胜出）。

    说明：每次运行都会从过去 24h 重新聚类、重选 Top N，若改为按 id 合并会把上一次运行的旧记录/旧排名
    残留在当日文件里（重复信号、rank 冲突）；因此同一天重跑直接替换当日文件，保证日报与站点只反映最新一轮结果。
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / f"{date_str}.jsonl"
    tmp_path = path.with_suffix(".jsonl.tmp")
    tmp_path.write_text(
        "\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_path, path)
    return path


def save_health(date_str: str, feed_health: list[dict[str, Any]], extra: dict[str, Any]) -> Path:
    """写入 data/health/YYYY-MM-DD.json：各源抓取成功率与本次运行摘要。"""
    HEALTH_DIR.mkdir(parents=True, exist_ok=True)
    path = HEALTH_DIR / f"{date_str}.json"
    payload = {
        "date": date_str,
        "generated_at": beijing_now().isoformat(timespec="seconds"),
        "feeds": feed_health,
        **extra,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _deep_link(site_url: str, date_str: str, signal_id: str) -> str:
    """静态站里某条信号的直达地址（前端支持 #today/日期/信号id 深链定位）。"""
    if not site_url or not signal_id:
        return ""
    return f"{site_url.rstrip('/')}/#today/{date_str}/{signal_id}"


def _render_push_record(record: dict[str, Any], site_url: str, now: datetime) -> list[str]:
    date_str = str(record.get("date") or now.date().isoformat())
    link = _deep_link(site_url, date_str, str(record.get("id") or ""))
    headline = str(record.get("headline") or "")
    title_line = f"**[{headline}]({link})**" if link else f"**{headline}**"
    lines = [title_line, f"   {record['fact']}"]
    if record.get("trend"):
        lines.append(f"   {record['trend']}")
    return lines


def render_brief(
    records: list[dict[str, Any]],
    top_n: int,
    site_url: str,
    now: datetime,
) -> tuple[str, str]:
    """生成微信推送用 (标题, Markdown 正文)。标题与奇点信号都带后台深链，点开即可在手机上看全文。"""
    title = f"科技情报日报 {now.month}月{now.day}日"
    if not records:
        return title, "今日暂无新信号。"

    top = records[:top_n]
    wildcard = next((record for record in records if record.get("wildcard")), records[0])
    lines = [
        f"**{now.month}月{now.day}日 · 全球前沿科技情报日报**",
        "",
        f"**📌 今日必看 Top {len(top)}**（点标题直达该条完整解读）",
        "",
    ]
    for index, record in enumerate(top, 1):
        item_lines = _render_push_record(record, site_url, now)
        lines.append(f"{index}. {item_lines[0]}")
        lines.extend(item_lines[1:])
    lines += [
        "",
        "**🛸 今日最不可思议的奇点信号**",
        "",
        *_render_push_record(wildcard, site_url, now),
    ]

    # 完整日报：三轨全部信号（不只是 Top 3），让手机点开推送就能读完整个日报
    lines += ["", "---", "", f"**📚 今日全部 {len(records)} 条信号**", ""]
    for code, fallback_name in (("A", "宏观共识"), ("B", "早期信号"), ("C", "奇点探索")):
        group = [record for record in records if record.get("track") == code]
        if not group:
            continue
        track_label = group[0].get("track_name") or fallback_name
        lines += [f"**◆ {track_label}（{len(group)} 条）**", ""]
        for record in group:
            date_str = str(record.get("date") or now.date().isoformat())
            link = _deep_link(site_url, date_str, str(record.get("id") or ""))
            headline = str(record.get("headline") or "")
            title_text = f"[{headline}]({link})" if link else headline
            lines.append(f"- {title_text}{' 🛸' if record.get('wildcard') else ''}")
            lines.append(f"  {record.get('fact', '')}")
            if record.get("insight"):
                lines.append(f"  趋势：{record['insight']}")
            if record.get("trend"):
                lines.append(f"  {record['trend']}")
            if record.get("concept"):
                lines.append(f"  概念：{record['concept']}")
        lines.append("")

    if site_url:
        lines += [
            "---",
            "",
            f"[👉 打开手机情报台查看全部解读、反方视角、原文链接]({site_url})",
            "",
            "提示：在手机浏览器打开后选择「添加到主屏幕」，即可像 App 一样随时查看。",
        ]

    push_title = f"{title}｜{top[0]['headline']}" if top else title
    return push_title, "\n".join(lines)


def run_pipeline(
    dry_run: bool = False,
    no_push: bool = False,
    config_path: str | None = None,
    build_site: bool = True,
) -> bool:
    """执行一次完整流水线。返回 False 仅表示"所有数据源均抓取失败"或"已配置推送全部失败"。"""
    load_env()
    config = load_config(config_path)
    settings: dict[str, Any] = config["settings"]
    tracks: dict[str, Any] = config["tracks"]
    enabled_feeds = [feed for feed in config["feeds"] if feed.get("enabled", True)]

    now = beijing_now()
    date_str = now.date().isoformat()
    now_ts = now.timestamp()
    logger.info("=== 情报流水线启动 %s（北京时间 %s）===", date_str, now.strftime("%H:%M:%S"))
    logger.info("数据源 %d 个：%s", len(enabled_feeds), ", ".join(feed["name"] for feed in enabled_feeds))

    raw_items, feed_health = fetch_all(
        enabled_feeds,
        timeout=float(settings["fetch_timeout"]),
        retries=int(settings["fetch_retries"]),
        summary_chars=int(settings["summary_chars"]),
    )
    ok_feeds = [health for health in feed_health if health["ok"]]
    for health in feed_health:
        if health["ok"]:
            logger.info("  [OK]   %-22s 抓取 %d 条（%d ms，尝试 %d 次）", health["name"], health["items_total"], health["duration_ms"], health["attempts"])
        else:
            logger.warning("  [FAIL] %-22s %s", health["name"], health["error"])

    if not ok_feeds:
        logger.error("所有数据源均抓取失败，终止本次运行")
        if not dry_run:
            save_health(date_str, feed_health, {"feeds_ok": 0, "feeds_total": len(enabled_feeds), "error": "all feeds failed"})
        return False

    fresh_items = filter_by_window(raw_items, float(settings["window_hours"]), now_ts)
    score_items(fresh_items, tracks, float(settings["window_hours"]), now_ts)
    clusters = cluster_items(fresh_items)

    limit = int(settings["max_items_for_llm"])
    quota = settings.get("track_quota") or {"A": 0.4, "B": 0.3, "C": 0.3}
    per_source_cap = int(settings.get("per_source_cap", 2))

    # 先按三轨配额 / 单源上限挑出候选池（多留几个给跨源合并后重选）
    pool_limit = min(len(clusters), limit + 6)
    pool = select_clusters(clusters, pool_limit, quota, per_source_cap)
    if not dry_run:
        pool = llm_merge_clusters(pool)
    selected = select_clusters(pool, limit, quota, per_source_cap)
    if not selected:
        selected = pool[:limit]

    # 确定性准备：别名匹配实体 + 从实体账本取过去 30 天历史（只对最终入选事件做）
    aliases_data = entity_ledger.load_aliases()
    ledger = entity_ledger.load_ledger()
    alias_index = entity_ledger.AliasIndex(aliases_data, ledger)
    prepare_clusters(selected, ledger, alias_index, today=now.date())

    logger.info(
        "过滤：抓取 %d 条 -> 近 %s 小时 %d 条 -> 确定性聚类 %d 个事件 -> 候选池 %d 个 -> 送入 LLM %d 个（候选池合并后 %d 个）",
        len(raw_items),
        settings["window_hours"],
        len(fresh_items),
        len(clusters),
        pool_limit,
        len(selected),
        len(pool),
    )

    if dry_run:
        logger.info("[dry-run] 仅展示事件簇候选：不调用 LLM、不写文件、不推送")
        for index, cluster in enumerate(selected, 1):
            rep = cluster.representative
            sources = "+".join(source["name"] for source in cluster.sources)
            entities_text = ",".join(cluster.pre_entities) if cluster.pre_entities else "无"
            logger.info(
                "%2d. [%s|%s|%s|score=%s|%d篇|实体: %s] %s",
                index, rep.track, sources, _fmt_beijing(rep.published_at), cluster.score, len(cluster.items), entities_text, rep.title,
            )
        return True

    if not selected:
        logger.warning("过去 %s 小时内没有新条目，跳过 LLM 与推送", settings["window_hours"])
        save_health(date_str, feed_health, {
            "feeds_ok": len(ok_feeds),
            "feeds_total": len(enabled_feeds),
            "items_fetched": len(raw_items),
            "items_after_window": len(fresh_items),
            "clusters": len(clusters),
            "items_selected": 0,
            "entities_total": len(ledger.get("entities") or {}),
            "llm": None,
            "push": {},
            "site_build": None,
        })
        return True

    try:
        result = llm.summarize([cluster_candidate(cluster) for cluster in selected], settings)
    except llm.LLMUnavailable as exc:
        logger.error("LLM 不可用，降级为标题速览：%s", exc)
        result = build_fallback(selected)
    except Exception as exc:  # noqa: BLE001 — 再兜一层，确保 LLM 永不拖垮流水线
        logger.exception("LLM 处理出现意外错误，降级为标题速览：%s", exc)
        result = build_fallback(selected)

    deep_read_map: dict[str, str] = {}
    resolved_urls: dict[str, str] = {}
    try:
        deep_read_map, resolved_urls = build_deep_reads(result, selected, settings)
    except Exception as exc:  # noqa: BLE001
        logger.warning("站内精读处理异常，已跳过：%s", exc)
    records = build_records(date_str, selected, result, tracks, alias_index, deep_read_map, resolved_urls)
    data_path = save_jsonl(date_str, records)
    logger.info(
        "已写入 %s（%d 条，LLM=%s/%s，降级=%s）",
        data_path, len(records), result["provider"], result["model"], result["degraded"],
    )

    # 探索雷达（自迭代）：记录领域标签；达到阈值的新领域自动生成下一轮探索源（config/auto_feeds.yaml）
    radar_info: dict[str, Any] | None = None
    try:
        focus_areas = settings.get("focus_areas") or radar.DEFAULT_FOCUS_AREAS
        field_index = radar.FieldIndex(radar.load_keywords(), focus_areas)
        radar_data = radar.load_radar()
        radar.update_radar(radar_data, records, focus_areas, field_index)
        expand_info = radar.expand_radar(radar_data, settings, today=now.date())
        radar.save_radar(radar_data)
        radar_info = {
            "records_with_fields": sum(1 for record in records if record.get("fields")),
            "added": [item["field"] for item in expand_info.get("added", [])],
            "expired": expand_info.get("expired", []),
            "active": expand_info.get("active", 0),
        }
        if radar_info["added"]:
            logger.info("探索雷达：新领域已加入下一轮探索源 -> %s", ", ".join(radar_info["added"]))
    except Exception as exc:  # noqa: BLE001 — 雷达是增强项，失败不阻断主流程
        logger.exception("探索雷达更新失败（不影响日报数据）：%s", exc)

    # 更新实体账本（幂等：同日重跑按 signal_id 去重）
    ledger = entity_ledger.update_ledger(ledger, records)
    entity_ledger.save_ledger(ledger)
    if not entity_ledger.ALIASES_PATH.exists():
        entity_ledger.save_aliases(aliases_data)
    logger.info("实体账本已更新：%d 个实体（data/entities.json）", len(ledger.get("entities") or {}))

    # 推送（放在静态站构建之前：健康页需要呈现本次运行的推送结果）
    push_title, push_markdown = render_brief(records, int(settings["top_n"]), env("SITE_URL"), now)
    push_result: dict[str, str] = {}
    if no_push:
        logger.info("--no-push：跳过微信推送。预览：\n%s", push_markdown)
    else:
        push_result = push.push(push_title, push_markdown)

    health_extra: dict[str, Any] = {
        "feeds_ok": len(ok_feeds),
        "feeds_total": len(enabled_feeds),
        "items_fetched": len(raw_items),
        "items_after_window": len(fresh_items),
        "clusters": len(clusters),
        "items_selected": len(selected),
        "items_written": len(records),
        "entities_total": len(ledger.get("entities") or {}),
        "llm": {"provider": result["provider"], "model": result["model"], "degraded": bool(result["degraded"])},
        "push": push_result,
        "site_build": None,
        "radar": radar_info,
        "deep_read_count": len(deep_read_map),
    }
    # 先写健康日志再构建静态站：站点健康页才能包含本次运行（否则当天健康状态会落后一天）
    save_health(date_str, feed_health, health_extra)

    # 生成静态站（GitHub Pages 可直接托管 dist/）；失败不影响日报数据
    site_result: dict[str, Any] | None = None
    if build_site:
        try:
            from src import site  # 延迟导入，避免模块循环依赖

            site_result = site.build_site(config_path=config_path)
        except Exception as exc:  # noqa: BLE001
            logger.exception("静态站生成失败（不影响日报数据与推送）：%s", exc)
            site_result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}

    health_extra["site_build"] = site_result
    save_health(date_str, feed_health, health_extra)

    # 已配置推送渠道但全部失败 → 返回失败，便于 CI 触发重试/告警；未配置渠道不算失败
    push_all_failed = bool(push_result) and not any(status == "ok" for status in push_result.values())
    if push_all_failed:
        logger.error("所有已配置的推送渠道均失败，本次运行标记为失败")
    return not push_all_failed
