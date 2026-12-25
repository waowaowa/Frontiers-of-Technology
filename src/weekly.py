"""每周复盘与新源候选：

- 输入：data/*.jsonl（按日分片的事件记录）
- 输出：data/weekly/YYYY-Www.json + data/weekly/index.json
- 末尾列出「本周高频被引用、但尚未在 config/feeds.yaml 配置的域名」Top 5，
  由人工决定是否加入 feeds.yaml（Human-in-the-loop）。

命令行：python -m src.weekly
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from src import radar
from src.config import PROJECT_ROOT, load_config

logger = logging.getLogger(__name__)

DATA_DIR = PROJECT_ROOT / "data"
WEEKLY_DIR = DATA_DIR / "weekly"
BEIJING_TZ = timezone(timedelta(hours=8))

TOP_HIGHLIGHTS = 5        # 每周亮点信号数
TOP_ENTITIES = 10         # 每周高频实体数
TOP_NEW_DOMAINS = 5       # 新源候选（域名）数量
NEW_DOMAIN_NOTE = (
    "候选域名来自本周报道簇链接中尚未配置为数据源的域名。"
    "人工确认后，在 config/feeds.yaml 的 feeds 列表末尾追加对应 RSS 即可；"
    "系统不会自动添加任何源。"
)


def _now_iso() -> str:
    return datetime.now(BEIJING_TZ).isoformat(timespec="seconds")


def week_key_for(date_str: str) -> str:
    """ISO 周键：2026-W52。"""
    iso_year, iso_week, _ = date.fromisoformat(date_str).isocalendar()
    return f"{iso_year}-W{iso_week:02d}"


def week_bounds(week_key: str) -> tuple[date, date]:
    year_text, week_text = week_key.split("-W")
    monday = date.fromisocalendar(int(year_text), int(week_text), 1)
    return monday, monday + timedelta(days=6)


_SECOND_LEVEL_SUFFIXES = {"co.uk", "org.uk", "ac.uk", "gov.uk", "com.cn", "org.cn", "net.cn", "gov.cn", "com.au", "co.jp", "co.kr", "com.hk", "com.tw"}


def _domain(url: str) -> str:
    try:
        host = urlsplit(str(url)).netloc.lower()
    except ValueError:
        return ""
    if "@" in host:
        host = host.rsplit("@", 1)[-1]
    host = host.split(":", 1)[0]
    if host.startswith("www."):
        host = host[4:]
    return host


def base_domain(url_or_host: str) -> str:
    """把 export.arxiv.org / feeds.arstechnica.com 之类归并到可注册主域名（arxiv.org / arstechnica.com）。"""
    text = str(url_or_host or "").strip().lower()
    host = _domain(text) if "://" in text else _domain("https://" + text)
    if not host:
        return ""
    parts = host.split(".")
    if len(parts) <= 2:
        return host
    last_two = ".".join(parts[-2:])
    if last_two in _SECOND_LEVEL_SUFFIXES and len(parts) >= 3:
        return ".".join(parts[-3:])
    return last_two


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def build_week_report(
    week_key: str,
    records: list[dict[str, Any]],
    feed_domains: set[str],
) -> dict[str, Any]:
    """聚合一周记录，返回周报 JSON 对象（纯确定性，不调用 LLM）。"""
    week_start, week_end = week_bounds(week_key)
    ordered = sorted(records, key=lambda rec: (str(rec.get("date", "")), int(rec.get("rank", 99))))

    track_counts: Counter[str] = Counter()
    entity_counts: Counter[str] = Counter()
    domain_counts: Counter[str] = Counter()
    domain_example: dict[str, dict[str, str]] = {}

    for record in ordered:
        track_counts[str(record.get("track", "A"))] += 1
        for entity in record.get("entities") or []:
            entity_counts[str(entity)] += 1
        for link in record.get("links") or []:
            domain = base_domain(link.get("url", ""))
            if not domain:
                continue
            domain_counts[domain] += 1
            domain_example.setdefault(
                domain,
                {"url": str(link.get("url", "")), "title": str(link.get("title", "")), "date": str(record.get("date", ""))},
            )

    # 亮点：奇点信号优先，其次 C 轨（奇点探索），再按重要度
    def highlight_key(record: dict[str, Any]) -> tuple[int, int, int, str]:
        return (
            0 if record.get("wildcard") else 1,
            0 if record.get("track") == "C" else 1,
            int(record.get("rank", 99)),
            str(record.get("id", "")),
        )

    highlights = sorted(ordered, key=highlight_key)[:TOP_HIGHLIGHTS]
    highlight_objs = [
        {
            "id": record.get("id"),
            "date": record.get("date"),
            "track": record.get("track"),
            "track_name": record.get("track_name"),
            "headline": record.get("headline"),
            "fact": record.get("fact"),
            "url": record.get("url"),
            "source": record.get("source"),
            "wildcard": bool(record.get("wildcard")),
        }
        for record in highlights
    ]

    new_domains = [
        {
            "domain": domain,
            "count": count,
            "example_url": domain_example[domain]["url"],
            "example_title": domain_example[domain]["title"],
            "example_date": domain_example[domain]["date"],
        }
        for domain, count in domain_counts.most_common()
        if domain not in feed_domains and not domain.endswith(".local")
    ][:TOP_NEW_DOMAINS]

    days_covered = sorted({str(record.get("date", "")) for record in ordered if record.get("date")})
    summary = (
        f"本周（{week_start.isoformat()} 至 {week_end.isoformat()}）共收录 {len(ordered)} 条信号，"
        f"覆盖 {len(days_covered)} 天：宏观共识 {track_counts.get('A', 0)} 条、"
        f"早期信号 {track_counts.get('B', 0)} 条、奇点探索 {track_counts.get('C', 0)} 条；"
        f"共涉及 {len(entity_counts)} 个实体。"
    )
    if new_domains:
        summary += f" 发现 {len(new_domains)} 个待审批的新源候选域名。"
    else:
        summary += " 本周暂无新的待审批域名。"

    return {
        "week": week_key,
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "generated_at": _now_iso(),
        "signal_count": len(ordered),
        "days_covered": days_covered,
        "track_counts": {track: track_counts.get(track, 0) for track in ("A", "B", "C")},
        "wildcard_count": sum(1 for record in ordered if record.get("wildcard")),
        "summary": summary,
        "highlights": highlight_objs,
        "top_entities": [{"name": name, "count": count} for name, count in entity_counts.most_common(TOP_ENTITIES)],
        "new_domain_candidates": new_domains,
        "new_domain_note": NEW_DOMAIN_NOTE,
    }


def ensure_reports(
    daily: dict[str, list[dict[str, Any]]] | None = None,
    config_path: str | None = None,
    write: bool = True,
) -> dict[str, Any]:
    """为所有有数据的周生成/刷新周报，返回周报索引（供静态站使用）。"""
    if daily is None:
        daily = _load_daily_records()
    config = load_config(config_path)
    feed_domains = {base_domain(feed["url"]) for feed in config.get("feeds", []) if feed.get("url")}

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for date_str, records in daily.items():
        if not records:
            continue
        grouped[week_key_for(date_str)].extend(records)

    weeks_index: list[dict[str, Any]] = []
    reports: dict[str, dict[str, Any]] = {}
    for week_key in sorted(grouped.keys(), reverse=True):
        report = build_week_report(week_key, grouped[week_key], feed_domains)
        report["radar"] = radar.radar_summary()   # 探索雷达快照（新领域候选 + 当前自动探索主题）
        reports[week_key] = report
        weeks_index.append(
            {
                "week": week_key,
                "week_start": report["week_start"],
                "week_end": report["week_end"],
                "signal_count": report["signal_count"],
                "highlight_count": len(report["highlights"]),
                "new_domain_candidates": len(report["new_domain_candidates"]),
                "generated_at": report["generated_at"],
            }
        )

    index = {"generated_at": _now_iso(), "weeks": weeks_index, "new_domain_note": NEW_DOMAIN_NOTE}
    if write:
        WEEKLY_DIR.mkdir(parents=True, exist_ok=True)
        for week_key, report in reports.items():
            _write_json_atomic(WEEKLY_DIR / f"{week_key}.json", report)
        _write_json_atomic(WEEKLY_DIR / "index.json", index)
    return index


def _load_daily_records() -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for path in sorted(DATA_DIR.glob("????-??-??.jsonl")):
        records: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                logger.warning("忽略 %s 中无法解析的行", path.name)
                continue
            if isinstance(record, dict) and record.get("id"):
                records.append(record)
        if records:
            out[path.stem] = records
    return out


def _main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="生成每周复盘与新源候选")
    parser.parse_args(argv)
    index = ensure_reports()
    weeks = index.get("weeks", [])
    if not weeks:
        print("data/ 下还没有任何日报数据（先运行 python -m src.main）。")
        return 0
    print(f"已生成 {len(weeks)} 份周报（data/weekly/）：")
    for item in weeks:
        print(
            f"  {item['week']}  {item['week_start']} ~ {item['week_end']}  "
            f"信号 {item['signal_count']} 条  亮点 {item['highlight_count']} 条  "
            f"新源候选 {item['new_domain_candidates']} 个"
        )
    return 0


if __name__ == "__main__":
    sys.exit(_main())
