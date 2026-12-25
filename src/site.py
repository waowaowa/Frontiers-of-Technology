"""静态站生成：data/ 下的数据 -> dist/（纯 HTML/CSS/JS，可直接由 GitHub Pages 托管）。

命令行：
    python -m src.site build              # 生成 dist/
    python -m src.site serve --port 8765  # 生成 dist/ 并启动本地预览（http://127.0.0.1:8765/）
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import logging
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src import entities as entity_ledger
from src import weekly
from src.config import PROJECT_ROOT, load_config

logger = logging.getLogger(__name__)

BEIJING_TZ = timezone(timedelta(hours=8))
DATA_DIR = PROJECT_ROOT / "data"
HEALTH_DIR = DATA_DIR / "health"
TEMPLATES_DIR = PROJECT_ROOT / "templates"
DIST_DIR = PROJECT_ROOT / "dist"

SITE_TITLE = "前沿科技情报台"
ALERT_CONSECUTIVE_FAILURES = 3   # 连续 N 天抓取失败 → 健康页标红告警
HEALTH_HISTORY_LIMIT = 14


def _now_iso() -> str:
    return datetime.now(BEIJING_TZ).isoformat(timespec="seconds")


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _load_daily_records() -> dict[str, list[dict[str, Any]]]:
    """读取 data/YYYY-MM-DD.jsonl，返回 {date: [records]}（按日期升序）。"""
    daily: dict[str, list[dict[str, Any]]] = {}
    for path in sorted(DATA_DIR.glob("????-??-??.jsonl")):
        records: list[dict[str, Any]] = []
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                logger.warning("忽略 %s 第 %d 行无法解析的内容", path.name, line_no)
                continue
            if isinstance(record, dict) and record.get("id"):
                records.append(record)
        if records:
            records.sort(key=lambda rec: (int(rec.get("rank", 99)), str(rec.get("id", ""))))
            daily[path.stem] = records
    return daily


def _build_entity_payload() -> dict[str, Any]:
    """把 entities.json + aliases.json 合并成前端可直接用的实体索引。"""
    ledger = entity_ledger.load_ledger()
    aliases_data = entity_ledger.load_aliases()
    alias_map: dict[str, list[str]] = aliases_data.get("aliases") or {}
    entities: list[dict[str, Any]] = []

    for name, entity in (ledger.get("entities") or {}).items():
        history = sorted(
            entity.get("history") or [],
            key=lambda entry: (str(entry.get("date", "")), str(entry.get("signal_id", ""))),
            reverse=True,
        )
        entities.append(
            {
                "name": name,
                "aliases": entity.get("aliases") or alias_map.get(name) or [],
                "first_seen": entity.get("first_seen"),
                "last_seen": entity.get("last_seen"),
                "mention_count": int(entity.get("mention_count", len(history))),
                "history": history,
            }
        )
    entities.sort(key=lambda item: (-int(item["mention_count"]), item["name"]))
    return {"generated_at": _now_iso(), "entities": entities, "aliases": alias_map}


def build_health_index(
    daily_dates: list[str],
    feeds_cfg: list[dict[str, Any]],
    health_files: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """汇总 data/health/*.json：各源近 7 天成功率、连续失败天数（>=3 标红）、近期运行记录。"""
    if health_files is None:
        health_files = {}
        if HEALTH_DIR.exists():
            for path in sorted(HEALTH_DIR.glob("????-??-??.json")):
                try:
                    payload = json.loads(path.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError) as exc:
                    logger.warning("忽略健康文件 %s：%s", path.name, exc)
                    continue
                if isinstance(payload, dict):
                    health_files[path.stem] = payload

    days = sorted(set(daily_dates) | set(health_files.keys()))
    latest_day = days[-1] if days else None

    feed_meta: dict[str, dict[str, Any]] = {}
    for feed in feeds_cfg:
        feed_meta[feed["id"]] = {
            "id": feed["id"],
            "name": feed["name"],
            "url": feed["url"],
            "track": feed["track"],
            "configured": True,
        }
    for day in days:
        for entry in health_files.get(day, {}).get("feeds") or []:
            feed_id = entry.get("id")
            if feed_id and feed_id not in feed_meta:
                feed_meta[feed_id] = {
                    "id": feed_id,
                    "name": entry.get("name") or feed_id,
                    "url": entry.get("url") or "",
                    "track": entry.get("track") or "A",
                    "configured": False,
                }

    feed_rows: list[dict[str, Any]] = []
    for feed_id, meta in sorted(feed_meta.items(), key=lambda pair: (pair[1]["track"], pair[0])):
        history: list[dict[str, Any]] = []
        for day in days:
            match = next(
                (entry for entry in (health_files.get(day, {}).get("feeds") or []) if entry.get("id") == feed_id),
                None,
            )
            if match is None:
                history.append({"date": day, "ok": None})
            else:
                history.append(
                    {
                        "date": day,
                        "ok": bool(match.get("ok")),
                        "http_status": match.get("http_status"),
                        "items_total": match.get("items_total"),
                        "duration_ms": match.get("duration_ms"),
                        "error": match.get("error"),
                    }
                )
        recorded = [item for item in history if item["ok"] is not None]
        recent = recorded[-7:]
        success_rate = round(100 * sum(1 for item in recent if item["ok"]) / len(recent)) if recent else None

        consecutive = 0
        for item in reversed(recorded):
            if item["ok"]:
                break
            consecutive += 1
        last = recorded[-1] if recorded else None
        feed_rows.append(
            {
                **meta,
                "today_ok": last["ok"] if last else None,
                "today_error": last.get("error") if last else None,
                "sample_days": len(recent),
                "success_rate": success_rate,
                "consecutive_failures": consecutive,
                "alert": consecutive >= ALERT_CONSECUTIVE_FAILURES,
                "history": history[-HEALTH_HISTORY_LIMIT:],
            }
        )

    runs: list[dict[str, Any]] = []
    for day in reversed(days):
        health = health_files.get(day)
        if not health:
            continue
        runs.append(
            {
                "date": day,
                "generated_at": health.get("generated_at"),
                "feeds_ok": health.get("feeds_ok"),
                "feeds_total": health.get("feeds_total"),
                "items_fetched": health.get("items_fetched"),
                "items_after_window": health.get("items_after_window"),
                "clusters": health.get("clusters", health.get("items_after_dedupe")),
                "items_selected": health.get("items_selected"),
                "items_written": health.get("items_written"),
                "entities_total": health.get("entities_total"),
                "llm": health.get("llm"),
                "push": health.get("push") or {},
            }
        )

    return {
        "generated_at": _now_iso(),
        "days": days,
        "latest_day": latest_day,
        "alert_rule": f"连续 {ALERT_CONSECUTIVE_FAILURES} 天及以上抓取失败即标红告警",
        "alerts": [row["name"] for row in feed_rows if row["alert"]],
        "feeds": feed_rows,
        "runs": runs,
    }


def build_site(output_dir: str | Path | None = None, config_path: str | None = None) -> dict[str, Any]:
    """生成完整静态站到 dist/（每次全量重建），返回构建摘要。"""
    dist = Path(output_dir) if output_dir else DIST_DIR
    config = load_config(config_path)
    feeds_cfg = [feed for feed in (config.get("feeds") or []) if feed.get("enabled", True)]
    tracks_cfg = config.get("tracks") or {}

    daily = _load_daily_records()
    dates = sorted(daily.keys())
    latest = dates[-1] if dates else None

    if dist.exists():
        shutil.rmtree(dist)
    (dist / "data" / "daily").mkdir(parents=True, exist_ok=True)
    (dist / "data" / "weekly").mkdir(parents=True, exist_ok=True)
    (dist / "assets").mkdir(parents=True, exist_ok=True)

    generated_at = _now_iso()
    for date_str, records in daily.items():
        _write_json(dist / "data" / "daily" / f"{date_str}.json", {"date": date_str, "records": records})

    _write_json(
        dist / "data" / "index.json",
        {
            "generated_at": generated_at,
            "site_title": SITE_TITLE,
            "dates": list(reversed(dates)),
            "latest": latest,
            "tracks": {key: {"name": value.get("name", key)} for key, value in tracks_cfg.items()},
            "feeds": [
                {"id": feed["id"], "name": feed["name"], "track": feed["track"], "lang": feed["lang"], "url": feed["url"], "auto": bool(feed.get("auto"))}
                for feed in feeds_cfg
            ],
        },
    )

    # 实体时间线数据
    entities_payload = _build_entity_payload()
    _write_json(dist / "data" / "entities.json", entities_payload)

    # 周报 + 新源候选（写入 data/weekly/ 并复制进 dist）
    weekly_index = weekly.ensure_reports(daily=daily, config_path=config_path)
    _write_json(dist / "data" / "weekly" / "index.json", weekly_index)
    for week in weekly_index.get("weeks", []):
        source = weekly.WEEKLY_DIR / f"{week['week']}.json"
        if source.exists():
            shutil.copyfile(source, dist / "data" / "weekly" / f"{week['week']}.json")
        else:
            logger.warning("周报文件缺失：%s", source)

    # 系统健康
    health_index = build_health_index(dates, feeds_cfg)
    _write_json(dist / "data" / "health.json", health_index)

    # 静态资源与首页
    for asset_name in ("style.css", "app.js", "bg.jpg", "icon-192.png", "icon-512.png"):
        asset_src = TEMPLATES_DIR / "assets" / asset_name
        if asset_src.exists():
            shutil.copyfile(asset_src, dist / "assets" / asset_name)
        else:
            logger.warning("静态资源缺失：%s", asset_src)

    manifest_src = TEMPLATES_DIR / "manifest.webmanifest"
    if manifest_src.exists():
        shutil.copyfile(manifest_src, dist / "manifest.webmanifest")
    else:
        logger.warning("静态资源缺失：%s", manifest_src)

    # PWA Service Worker：放在站点根目录，作用域为整个站点；缓存版本号随构建时间变化
    sw_source = TEMPLATES_DIR / "sw.js"
    if sw_source.exists():
        sw_version = generated_at.replace("-", "").replace(":", "").replace("+", "_").replace("T", "")
        sw_text = sw_source.read_text(encoding="utf-8").replace("__SW_VERSION__", sw_version)
        (dist / "sw.js").write_text(sw_text, encoding="utf-8")

    html = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8").replace("{{BUILD_TIME}}", generated_at)
    (dist / "index.html").write_text(html, encoding="utf-8")

    # GitHub Pages 不处理 _ 开头的文件/目录，这里没有用到；.nojekyll 保险起见也生成
    (dist / ".nojekyll").write_text("", encoding="utf-8")

    result = {
        "ok": True,
        "dist": str(dist),
        "generated_at": generated_at,
        "dates": len(dates),
        "latest": latest,
        "entities": len(entities_payload["entities"]),
        "weeks": len(weekly_index.get("weeks", [])),
        "alerts": health_index.get("alerts", []),
    }
    logger.info(
        "静态站已生成：%s（日期 %d / 实体 %d / 周报 %d / 健康告警 %d）",
        dist, result["dates"], result["entities"], result["weeks"], len(result["alerts"]),
    )
    return result


class _PreviewHandler(http.server.SimpleHTTPRequestHandler):
    """本地预览用：禁用缓存，保证重新生成后刷新即可看到最新数据。"""

    def end_headers(self) -> None:  # noqa: D401
        self.send_header("Cache-Control", "no-store, max-age=0")
        super().end_headers()

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        logger.info("预览请求 %s", format % args)


def serve(
    port: int = 8765,
    host: str = "127.0.0.1",
    config_path: str | None = None,
    rebuild: bool = True,
) -> None:
    """生成静态站并启动本地 HTTP 预览服务器（阻塞运行，Ctrl+C 停止）。"""
    if rebuild:
        build_site(config_path=config_path)
    handler = functools.partial(_PreviewHandler, directory=str(DIST_DIR))
    with http.server.ThreadingHTTPServer((host, port), handler) as httpd:
        print(f"预览地址：http://{host}:{port}/  （Ctrl+C 停止）", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n已停止本地预览服务。", flush=True)


def _main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    parser = argparse.ArgumentParser(description="静态站生成与本地预览")
    sub = parser.add_subparsers(dest="command")
    build_cmd = sub.add_parser("build", help="生成 dist/ 静态站")
    build_cmd.add_argument("--config", default=None, help="feeds.yaml 路径（默认 config/feeds.yaml）")
    build_cmd.add_argument("--out", default=None, help="输出目录（默认 dist/）")
    serve_cmd = sub.add_parser("serve", help="生成静态站并启动本地预览服务器")
    serve_cmd.add_argument("--config", default=None)
    serve_cmd.add_argument("--port", type=int, default=8765)
    serve_cmd.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args(argv)

    if args.command == "serve":
        serve(port=args.port, host=args.host, config_path=args.config)
        return 0

    result = build_site(output_dir=args.out, config_path=args.config)
    print(f"静态站已生成：{result['dist']}")
    print(f"  日期 {result['dates']} 天（最新 {result['latest']}）｜实体 {result['entities']} 个｜周报 {result['weeks']} 份｜告警 {len(result['alerts'])} 个")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
