"""配置加载：.env 环境变量 + config/feeds.yaml。"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "feeds.yaml"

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


def load_config(path: str | None = None) -> dict[str, Any]:
    """加载并校验 feeds.yaml；结构错误直接抛出，让问题在启动时暴露。"""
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
        if not isinstance(entry, dict):
            raise ValueError(f"feeds[{index}] 必须是 key: value 映射")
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
        }
        if not feed["id"] or not feed["url"]:
            raise ValueError(f"feeds[{index}] 缺少 id 或 url")
        if feed["track"] not in VALID_TRACKS:
            raise ValueError(f"feeds[{index}] ({feed['id']}) 的 track 必须是 A/B/C")
        if feed["id"] in seen_ids:
            raise ValueError(f"feeds 中 id 重复: {feed['id']}")
        seen_ids.add(feed["id"])
        feeds.append(feed)

    if not feeds:
        raise ValueError("config/feeds.yaml 中没有任何数据源")

    return {"settings": settings, "tracks": tracks, "feeds": feeds, "path": str(config_path)}
