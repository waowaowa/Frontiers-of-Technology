"""配置加载：.env 环境变量 + config/feeds.yaml（人工维护）+ config/auto_feeds.yaml（探索雷达自动维护）。"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "feeds.yaml"
AUTO_FEEDS_PATH = PROJECT_ROOT / "config" / "auto_feeds.yaml"

DEFAULT_SETTINGS: dict[str, Any] = {
    "window_hours": 24,
    "summary_chars": 200,
    "max_items_for_llm": 15,
    "top_n": 3,
    "fetch_timeout": 20,
    "fetch_retries": 2,
    "per_source_cap": 2,                              # 同一来源最多入选几条事件簇
    "track_quota": {"A": 0.4, "B": 0.3, "C": 0.3},    # 三轨候选配额（按比例）
}
VALID_TRACKS = {"A", "B", "C"}


def load_env() -> None:
    """读取项目根目录下的 .env；已存在的环境变量优先（便于 GitHub Actions 注入 Secrets）。"""
    load_dotenv(PROJECT_ROOT / ".env", override=False)


def env(name: str, default: str = "") -> str:
    """读取环境变量，空白值视为未设置。"""
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    return value.strip()


def _make_feed(entry: Any, label: str, *, strict: bool) -> dict[str, Any] | None:
    """把 YAML 中的一项转成规范的 feed 字典。strict=False 时（自动探索源）单条格式错误只告警跳过。"""
    if not isinstance(entry, dict):
        if strict:
            raise ValueError(f"{label} 必须是 key: value 映射")
        logger.warning("%s 不是映射，已跳过", label)
        return None
    feed = {
        "id": str(entry.get("id") or "").strip(),
        "name": str(entry.get("name") or entry.get("id") or "").strip(),
        "url": str(entry.get("url") or "").strip(),
        "track": str(entry.get("track") or "A").strip().upper(),
        "lang": str(entry.get("lang") or "en").strip().lower(),
        "weight": float(entry.get("weight", 1.0)),
        "kind": str(entry.get("kind") or "media").strip().lower(),  # media | policy（政策源链接会标 [政策]）
        "type": str(entry.get("type") or "rss").strip().lower(),    # rss | hn（Hacker News Algolia API）
        "enabled": bool(entry.get("enabled", True)),
        "allow_empty": bool(entry.get("allow_empty", False)),       # 允许 0 条目（探索源/空搜索不算失败）
        "auto": bool(entry.get("auto", False)),                     # 是否由探索雷达自动生成
        "topic": str(entry.get("topic") or "").strip(),             # 自动探索源对应的新领域
        "expires_at": str(entry.get("expires_at") or "").strip(),
    }
    if not feed["id"] or not feed["url"]:
        if strict:
            raise ValueError(f"{label} 缺少 id 或 url")
        logger.warning("%s 缺少 id 或 url，已跳过", label)
        return None
    if feed["track"] not in VALID_TRACKS:
        if strict:
            raise ValueError(f"{label} ({feed['id']}) 的 track 必须是 A/B/C")
        logger.warning("%s (%s) 的 track 非法，已跳过", label, feed["id"])
        return None
    return feed


def load_config(path: str | None = None) -> dict[str, Any]:
    """加载并校验 feeds.yaml（严格）+ auto_feeds.yaml（探索雷达自动生成，容错合并）。"""
    config_path = Path(path) if path else DEFAULT_CONFIG_PATH
    if not config_path.is_absolute():
        config_path = PROJECT_ROOT / config_path
    if not config_path.exists():
        raise FileNotFoundError(f"配置文件不存在: {config_path}")

    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    settings = {**DEFAULT_SETTINGS, **(raw.get("settings") or {})}
    tracks = raw.get("tracks") or {}

    feeds: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, entry in enumerate(raw.get("feeds") or []):
        feed = _make_feed(entry, f"feeds[{index}]", strict=True)
        if feed is None:
            continue
        if feed["id"] in seen_ids:
            raise ValueError(f"feeds 中 id 重复: {feed['id']}")
        seen_ids.add(feed["id"])
        feeds.append(feed)

    if not feeds:
        raise ValueError("config/feeds.yaml 中没有任何数据源")

    # 合并探索雷达自动生成的探索源（config/auto_feeds.yaml）；人工正式源优先，同 id 以正式源为准
    if AUTO_FEEDS_PATH.exists():
        try:
            auto_raw = yaml.safe_load(AUTO_FEEDS_PATH.read_text(encoding="utf-8")) or {}
        except (yaml.YAMLError, OSError) as exc:
            logger.warning("读取 %s 失败，已忽略自动探索源：%s", AUTO_FEEDS_PATH, exc)
            auto_raw = {}
        auto_entries = auto_raw.get("feeds") if isinstance(auto_raw, dict) else None
        for index, entry in enumerate(auto_entries or []):
            feed = _make_feed(entry, f"auto_feeds[{index}]", strict=False)
            if feed is None or not feed["auto"] or feed["id"] in seen_ids:
                continue
            seen_ids.add(feed["id"])
            feeds.append(feed)

    return {"settings": settings, "tracks": tracks, "feeds": feeds, "path": str(config_path)}
