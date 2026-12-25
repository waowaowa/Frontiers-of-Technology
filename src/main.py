"""命令行入口：
    python -m src.main --dry-run   # 只抓取+去重+展示候选，不调用 LLM、不写文件、不推送
    python -m src.main --no-push   # 完整生成日报与数据，仅跳过微信推送
    python -m src.main             # 完整运行：抓取 -> LLM 摘要 -> 写数据 -> 微信推送
"""
from __future__ import annotations

import argparse
import logging
import sys

from src.config import DEFAULT_CONFIG_PATH
from src.pipeline import run_pipeline


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="全球前沿科技与跨界情报日报 · 第一阶段 MVP")
    parser.add_argument("--dry-run", action="store_true", help="只抓取+去重+展示候选，不调用 LLM、不写数据、不推送")
    parser.add_argument("--no-push", action="store_true", help="正常生成日报与数据，但跳过微信推送")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="feeds.yaml 路径（默认 config/feeds.yaml）")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    # 避免 Windows 控制台默认编码（cp936）遇到 emoji/特殊字符时报错
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    # 压掉 openai SDK 底层 HTTP 客户端的逐请求 INFO 日志，保持运行日志干净
    for noisy_logger in ("httpx", "httpx2", "httpcore", "openai"):
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)
    args = parse_args(argv)
    try:
        ok = run_pipeline(dry_run=args.dry_run, no_push=args.no_push, config_path=args.config)
    except Exception:
        logging.getLogger("main").exception("流水线异常终止")
        return 1
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
