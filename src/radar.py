"""探索雷达与自迭代扩展：

1) 每日记录 LLM 标注的知识领域 label（records[].fields）→ data/radar.json；
   - 命中 focus_areas（或 domain_keywords.json 里的领域）→ 已跟踪
   - 未命中 → 候选新领域
2) 候选新领域达到阈值 → 自动生成「探索源」写入 config/auto_feeds.yaml：
   - Google News RSS 按主题搜索（中英文都支持；本机网络可能连不上，Actions 节点可验证）
   - 若 domain_keywords.json 有英文关键词映射：追加 arXiv 关键词源 + Hacker News 搜索源
   - 每个主题 TTL 到期自动移除；同时活跃主题有上限（max_active），避免无限膨胀
3) 周报 / 静态站「探索雷达」展示新领域与自动探索源

所有自动动作都是确定性的，并写盘可审计（data/radar.json + data/radar_log.jsonl）。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import yaml

from src.config import PROJECT_ROOT

logger = logging.getLogger(__name__)

DATA_DIR = PROJECT_ROOT / "data"
RADAR_PATH = DATA_DIR / "radar.json"
KEYWORDS_PATH = DATA_DIR / "domain_keywords.json"
AUTO_FEEDS_PATH = PROJECT_ROOT / "config" / "auto_feeds.yaml"

BEIJING_TZ = timezone(timedelta(hours=8))
MAX_EXAMPLES_PER_FIELD = 30

DEFAULT_FOCUS_AREAS: list[str] = [
    "人工智能", "大模型", "智能体", "具身智能", "人形机器人", "自动驾驶", "机器人",
    "芯片与半导体", "消费电子", "云计算", "网络安全", "生物医药", "合成生物学", "脑机接口",
    "航天与太空", "能源与核聚变", "材料科学", "量子计算", "科技政策与监管", "创投与融资",
    "社会与伦理", "AI 安全与对齐",
]

DEFAULT_AUTO_EXPAND: dict[str, Any] = {
    "enabled": True,
    "max_active": 6,        # 同时活跃的探索主题上限
    "ttl_days": 14,         # 探索主题存活天数，到期自动移除探索源
    "min_mentions": 1,      # 回看窗口内被提及多少次后自动加入探索
    "lookback_days": 14,    # 回看窗口（天）
    "google_news": True,    # Google News RSS 主题搜索
    "arxiv": True,          # 有英文关键词映射时追加 arXiv 搜索
    "hacker_news": True,    # 有英文关键词映射时追加 HN 搜索
}

_NORM_RE = re.compile(r"[^\w\u4e00-\u9fff]+")


def _now_iso() -> str:
    return datetime.now(BEIJING_TZ).isoformat(timespec="seconds")


def _norm(text: str) -> str:
    return _NORM_RE.sub("", str(text or "").lower())


def _read_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return default
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("读取 %s 失败，按空数据处理：%s", path, exc)
        return default
    return payload if isinstance(payload, dict) else default


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _write_yaml_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        "# 由 src/radar.py 自动维护的探索源（自迭代）；人工可改 feeds.yaml 或把某条提升为正式源。\n"
        + yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    os.replace(tmp, path)


def _append_log(entry: dict[str, Any]) -> None:
    try:
        path = DATA_DIR / "radar_log.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        logger.debug("radar_log 写入失败（忽略）", exc_info=True)


def load_radar() -> dict[str, Any]:
    data = _read_json(RADAR_PATH, {"version": 1, "focus_areas": [], "fields": {}})
    data.setdefault("fields", {})
    return data


def save_radar(radar: dict[str, Any]) -> None:
    radar["updated_at"] = _now_iso()
    _write_json_atomic(RADAR_PATH, radar)


def load_keywords() -> dict[str, Any]:
    data = _read_json(KEYWORDS_PATH, {"version": 1, "fields": {}})
    if not isinstance(data.get("fields"), dict):
        data["fields"] = {}
    return data


class FieldIndex:
    """领域标签归一：focus_areas + domain_keywords 的别名 → 规范领域名；未知的新领域保留清理后的原名。"""

    def __init__(self, keywords: dict[str, Any], focus_areas: list[str] | None = None):
        self._lookup: dict[str, str] = {}
        self._canonical_meta: dict[str, dict[str, Any]] = {}
        for canonical, meta in (keywords.get("fields") or {}).items():
            meta = meta if isinstance(meta, dict) else {}
            self._canonical_meta[canonical] = meta
            self._register(canonical, canonical)
            for alias in meta.get("aliases") or []:
                self._register(alias, canonical)
        for name in focus_areas or []:
            self._register(name, self._lookup.get(_norm(name), name))
        # 长别名优先，避免短词抢先命中
        self._match_list = sorted(self._lookup.items(), key=lambda pair: len(pair[0]), reverse=True)

    def _register(self, alias: str, canonical: str) -> None:
        key = _norm(alias)
        if key and canonical and key not in self._lookup:
            self._lookup[key] = canonical

    def normalize(self, name: str) -> str:
        cleaned = re.sub(r"\s+", " ", str(name or "")).strip().strip("#·-— ")
        key = _norm(cleaned)
        if not key:
            return ""
        if key in self._lookup:
            return self._lookup[key]
        # 语义包含：如「AI 安全与合规」命中「AI 安全与对齐」的别名；取最长命中
        best: tuple[int, str] | None = None
        if len(key) >= 2:
            for alias_key, canonical in self._match_list:
                if len(alias_key) >= 2 and (alias_key in key or key in alias_key):
                    if best is None or len(alias_key) > best[0]:
                        best = (len(alias_key), canonical)
        if best:
            return best[1]
        return cleaned[:40]

    def en_keyword(self, canonical: str) -> str:
        return str((self._canonical_meta.get(canonical) or {}).get("en") or "").strip()


def update_radar(
    radar: dict[str, Any],
    records: list[dict[str, Any]],
    focus_areas: list[str],
    field_index: FieldIndex,
) -> dict[str, Any]:
    """把当日记录里的 fields 计入雷达；同日重跑按 (date, signal_id) 幂等去重。"""
    fields: dict[str, dict[str, Any]] = radar.setdefault("fields", {})
    focus_canonical = {field_index.normalize(name) for name in focus_areas}
    focus_canonical.discard("")
    radar["focus_areas"] = sorted(focus_canonical)

    # 以本次运行结果替换这些日期的提及记录（同日重跑幂等、无残留）
    affected_dates = {str(record.get("date") or "") for record in records}
    affected_dates.discard("")
    if affected_dates:
        for entry in fields.values():
            entry["mentions"] = [m for m in entry.get("mentions", []) if str(m.get("date", "")) not in affected_dates]

    for record in records:
        date_str = str(record.get("date") or "")
        signal_id = str(record.get("id") or "")
        labels: list[str] = []
        for raw in record.get("fields") or []:
            canonical = field_index.normalize(raw)
            if canonical and canonical not in labels:
                labels.append(canonical)
        for name in labels[:5]:
            entry = fields.get(name)
            if entry is None:
                entry = {
                    "name": name,
                    "first_seen": date_str,
                    "last_seen": date_str,
                    "count": 0,
                    "mentions": [],
                    "status": "tracked" if name in focus_canonical else "candidate",
                    "auto_feeds": [],
                }
                fields[name] = entry
            elif entry.get("status") == "candidate" and name in focus_canonical:
                entry["status"] = "tracked"

            mentions = entry.setdefault("mentions", [])
            if not any(m.get("date") == date_str and m.get("signal_id") == signal_id for m in mentions):
                mentions.append(
                    {
                        "date": date_str,
                        "signal_id": signal_id,
                        "headline": record.get("headline", ""),
                        "url": record.get("url", ""),
                    }
                )
            mentions.sort(key=lambda m: (str(m.get("date", "")), str(m.get("signal_id", ""))))
            if len(mentions) > MAX_EXAMPLES_PER_FIELD:
                entry["mentions"] = mentions[-MAX_EXAMPLES_PER_FIELD:]
            entry["count"] = len(entry["mentions"])
            entry["first_seen"] = min(str(entry.get("first_seen") or date_str), date_str)
            entry["last_seen"] = max(str(entry.get("last_seen") or date_str), date_str)

    # 清理：被替换后不再有任何提及的候选/已跟踪领域直接移除；活跃探索主题保留（用于到期管理）
    for name in list(fields.keys()):
        entry = fields[name]
        mentions = entry.get("mentions") or []
        entry["count"] = len(mentions)
        if mentions:
            dates = [str(m.get("date", "")) for m in mentions if m.get("date")]
            if dates:
                entry["first_seen"] = min(dates)
                entry["last_seen"] = max(dates)
        elif entry.get("status") != "active":
            del fields[name]

    return radar


def _auto_id(prefix: str, topic: str) -> str:
    digest = hashlib.md5(topic.encode("utf-8")).hexdigest()[:6]
    return f"auto_{prefix}_{digest}"


def _build_exploration_feeds(topic: str, en_keyword: str, opts: dict[str, Any]) -> list[dict[str, Any]]:
    feeds: list[dict[str, Any]] = []
    if opts.get("google_news", True):
        is_cjk = bool(re.search(r"[\u4e00-\u9fff]", topic))
        if is_cjk:
            query = topic
            params = "hl=zh-CN&gl=CN&ceid=CN:zh-Hans"
            lang = "zh"
        else:
            query = en_keyword or topic
            params = "hl=en-US&gl=US&ceid=US:en"
            lang = "en"
        feeds.append(
            {
                "id": _auto_id("gn", topic),
                "name": f"探索·{topic}·Google News",
                "url": f"https://news.google.com/rss/search?q={quote_plus(query)}&{params}",
                "track": "B",
                "lang": lang,
                "weight": 0.8,
                "kind": "media",
                "type": "rss",
                "enabled": True,
                "allow_empty": True,
            }
        )
    if en_keyword:
        if opts.get("arxiv", True):
            feeds.append(
                {
                    "id": _auto_id("ax", topic),
                    "name": f"探索·{topic}·arXiv",
                    "url": (
                        "https://export.arxiv.org/api/query?search_query="
                        f"all:%22{quote_plus(en_keyword)}%22"
                        "&sortBy=submittedDate&sortOrder=descending&max_results=8"
                    ),
                    "track": "C",
                    "lang": "en",
                    "weight": 0.8,
                    "kind": "media",
                    "type": "rss",
                    "enabled": True,
                    "allow_empty": True,
                }
            )
        if opts.get("hacker_news", True) and re.fullmatch(r"[a-zA-Z0-9 ._+\-]+", en_keyword):
            feeds.append(
                {
                    "id": _auto_id("hn", topic),
                    "name": f"探索·{topic}·Hacker News",
                    "url": (
                        "https://hn.algolia.com/api/v1/search?query="
                        f"{quote_plus(en_keyword)}&tags=story&numericFilters=points%3E30&hitsPerPage=8"
                    ),
                    "track": "B",
                    "lang": "en",
                    "weight": 0.8,
                    "kind": "media",
                    "type": "hn",
                    "enabled": True,
                    "allow_empty": True,
                }
            )
    return feeds


def expand_radar(radar: dict[str, Any], settings: dict[str, Any], today: date) -> dict[str, Any]:
    """到期清理 + 把达到阈值的新领域自动转为探索主题（写入 config/auto_feeds.yaml）。"""
    opts = {**DEFAULT_AUTO_EXPAND, **(settings.get("auto_expand") or {})}
    if not opts.get("enabled", True):
        return {"enabled": False, "added": [], "expired": [], "active": 0}

    today_iso = today.isoformat()
    auto_data = _read_yaml(AUTO_FEEDS_PATH)
    auto_feeds: list[dict[str, Any]] = [f for f in (auto_data.get("feeds") or []) if isinstance(f, dict) and f.get("id")]

    fields: dict[str, dict[str, Any]] = radar.setdefault("fields", {})
    focus_areas = list(settings.get("focus_areas") or DEFAULT_FOCUS_AREAS)
    field_index = FieldIndex(load_keywords(), focus_areas)
    focus_set = {field_index.normalize(name) for name in focus_areas}
    focus_set.discard("")

    # 1) 到期清理：活跃主题超过 TTL 后，移除其所有自动探索源，状态记为 expired
    expired_names: list[str] = []
    expired_ids: set[str] = set()
    for name, entry in fields.items():
        if entry.get("status") == "active" and entry.get("expires_at") and str(entry["expires_at"]) < today_iso:
            expired_names.append(name)
            expired_ids.update(entry.get("auto_feeds") or [])
            entry["status"] = "expired"
            entry["expired_at"] = today_iso
            entry["auto_feeds"] = []
    auto_feeds = [
        feed
        for feed in auto_feeds
        if feed.get("id") not in expired_ids and (not feed.get("expires_at") or str(feed["expires_at"]) >= today_iso)
    ]

    # 1.5) 自愈对齐：radar 标记 active 的主题若在 auto_feeds.yaml 中缺少探索源（例如上次运行未提交该文件），按主题重建
    present_ids = {feed.get("id") for feed in auto_feeds}
    for name, entry in fields.items():
        if entry.get("status") != "active":
            continue
        en_keyword = field_index.en_keyword(name)
        if not en_keyword and re.fullmatch(r"[a-zA-Z0-9 ._+\-]+", name):
            en_keyword = name
        expected = _build_exploration_feeds(name, en_keyword, opts)
        missing = [feed for feed in expected if feed.get("id") not in present_ids]
        if not missing:
            continue
        expires_at = str(entry.get("expires_at") or (today + timedelta(days=int(opts.get("ttl_days", 14)))).isoformat())
        for feed in missing:
            feed.update(
                {
                    "topic": name,
                    "auto": True,
                    "created_at": entry.get("activated_at") or today_iso,
                    "expires_at": expires_at,
                }
            )
            auto_feeds.append(feed)
            present_ids.add(feed["id"])
        entry["auto_feeds"] = [feed["id"] for feed in expected]
        logger.info("探索雷达：自愈补回活跃主题「%s」缺失的 %d 个探索源", name, len(missing))

    # 2) 候选筛选：未跟踪、候选状态、回看窗口内被提及次数达标
    lookback_cutoff = (today - timedelta(days=int(opts.get("lookback_days", 14)))).isoformat()
    active_entries = [entry for entry in fields.values() if entry.get("status") == "active"]
    slots = max(0, int(opts.get("max_active", 6)) - len(active_entries))
    candidates: list[tuple[int, str, str, dict[str, Any]]] = []
    for name, entry in fields.items():
        if entry.get("status") in ("active", "tracked") or name in focus_set:
            continue
        recent = [m for m in entry.get("mentions", []) if str(m.get("date", "")) >= lookback_cutoff]
        if len(recent) >= max(1, int(opts.get("min_mentions", 1))) and recent:
            candidates.append((len(recent), name, str(entry.get("last_seen", "")), entry))
    candidates.sort(key=lambda item: (-item[0], item[1]))

    added: list[dict[str, Any]] = []
    for recent_count, name, _last_seen, entry in candidates[:slots]:
        en_keyword = field_index.en_keyword(name)
        if not en_keyword and re.fullmatch(r"[a-zA-Z0-9 ._+\-]+", name):
            # 新的英文领域名（如 "neuromorphic computing"）直接作为检索关键词
            en_keyword = name
        topic_feeds = _build_exploration_feeds(name, en_keyword, opts)
        if not topic_feeds:
            continue
        expires_at = (today + timedelta(days=int(opts.get("ttl_days", 14)))).isoformat()
        for feed in topic_feeds:
            feed.update(
                {
                    "topic": name,
                    "auto": True,
                    "created_at": today_iso,
                    "expires_at": expires_at,
                }
            )
            auto_feeds.append(feed)
        entry["status"] = "active"
        entry["auto_feeds"] = [feed["id"] for feed in topic_feeds]
        entry["activated_at"] = today_iso
        entry["expires_at"] = expires_at
        added.append(
            {
                "field": name,
                "recent_mentions": recent_count,
                "feeds": [{"id": feed["id"], "name": feed["name"], "url": feed["url"], "track": feed["track"]} for feed in topic_feeds],
            }
        )

    # 3) 写回（auto_feeds 按 id 去重）
    dedup: dict[str, dict[str, Any]] = {}
    for feed in auto_feeds:
        dedup[feed["id"]] = feed
    _write_yaml_atomic(AUTO_FEEDS_PATH, {"version": 1, "updated_at": _now_iso(), "feeds": list(dedup.values())})

    active_count = sum(1 for entry in fields.values() if entry.get("status") == "active")
    radar["updated_at"] = _now_iso()
    if added or expired_names:
        _append_log({"at": _now_iso(), "date": today_iso, "added": added, "expired": expired_names, "active": active_count})
    logger.info(
        "探索雷达：新增 %d 个探索主题（%d 个探索源），到期清理 %d 个主题，当前活跃 %d 个",
        len(added), sum(len(item["feeds"]) for item in added), len(expired_names), active_count,
    )
    return {"enabled": True, "added": added, "expired": expired_names, "active": active_count}


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, OSError) as exc:
        logger.warning("读取 %s 失败，按空数据处理：%s", path, exc)
        return {}
    return data if isinstance(data, dict) else {}


def load_auto_feeds() -> list[dict[str, Any]]:
    """读取 config/auto_feeds.yaml 的自动探索源（供 config.load_config 合并）。"""
    data = _read_yaml(AUTO_FEEDS_PATH)
    feeds = data.get("feeds") if isinstance(data, dict) else None
    return [feed for feed in (feeds or []) if isinstance(feed, dict)]


def radar_summary(max_candidates: int = 15) -> dict[str, Any]:
    """周报 / 静态站展示用的探索雷达快照（当前状态）。"""
    radar = load_radar()
    fields: dict[str, dict[str, Any]] = radar.get("fields") or {}
    active: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    for name, entry in fields.items():
        latest = (entry.get("mentions") or [{}])[-1]
        item = {
            "name": name,
            "count": int(entry.get("count", 0)),
            "first_seen": entry.get("first_seen"),
            "last_seen": entry.get("last_seen"),
            "latest_headline": latest.get("headline", ""),
            "latest_url": latest.get("url", ""),
            "latest_date": latest.get("date", ""),
        }
        if entry.get("status") == "active":
            item.update(
                {
                    "activated_at": entry.get("activated_at"),
                    "expires_at": entry.get("expires_at"),
                    "auto_feeds": entry.get("auto_feeds") or [],
                }
            )
            active.append(item)
        elif entry.get("status") == "candidate":
            candidates.append(item)
    candidates.sort(key=lambda item: (-item["count"], item["name"]))
    active.sort(key=lambda item: (str(item.get("expires_at") or ""), item["name"]))
    return {
        "updated_at": radar.get("updated_at"),
        "focus_areas": radar.get("focus_areas") or [],
        "candidates": candidates[:max_candidates],
        "active_explorations": active,
    }
