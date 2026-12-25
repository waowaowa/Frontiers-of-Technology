"""微信推送：Server酱 Turbo / PushPlus（可同时配置，任一成功即视为送达）。"""
from __future__ import annotations

import logging
from typing import Any

import requests

from src.config import env, load_env

logger = logging.getLogger(__name__)

SERVERCHAN_URL = "https://sctapi.ftqq.com/{sendkey}.send"
PUSHPLUS_URL = "https://www.pushplus.plus/send"
TIMEOUT = 15


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def send_serverchan(sendkey: str, title: str, markdown: str) -> None:
    """Server酱 Turbo：title 建议 ≤32 字符。"""
    resp = requests.post(
        SERVERCHAN_URL.format(sendkey=sendkey),
        data={"title": _clip(title, 32), "desp": markdown},
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    payload: Any = resp.json()
    if not isinstance(payload, dict) or payload.get("code") != 0:
        raise RuntimeError(f"Server酱返回异常: {str(payload)[:200]}")


def send_pushplus(token: str, title: str, markdown: str) -> None:
    resp = requests.post(
        PUSHPLUS_URL,
        json={"token": token, "title": title, "content": markdown, "template": "markdown"},
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    payload: Any = resp.json()
    if not isinstance(payload, dict) or payload.get("code") != 200:
        raise RuntimeError(f"PushPlus返回异常: {str(payload)[:200]}")


def push(title: str, markdown: str) -> dict[str, str]:
    """推送到所有已配置渠道；返回 {渠道: "ok" | "error: ..."}。未配置任何渠道时返回 {}。"""
    load_env()
    sendkey = env("SERVERCHAN_SENDKEY")
    pushplus_token = env("PUSHPLUS_TOKEN")
    results: dict[str, str] = {}

    if sendkey:
        try:
            send_serverchan(sendkey, title, markdown)
            results["serverchan"] = "ok"
        except Exception as exc:  # noqa: BLE001 — 推送失败不应让整个流水线失败
            results["serverchan"] = f"error: {type(exc).__name__}: {str(exc)[:160]}"
            logger.error("Server酱推送失败: %s", results["serverchan"])

    if pushplus_token:
        try:
            send_pushplus(pushplus_token, title, markdown)
            results["pushplus"] = "ok"
        except Exception as exc:  # noqa: BLE001
            results["pushplus"] = f"error: {type(exc).__name__}: {str(exc)[:160]}"
            logger.error("PushPlus推送失败: %s", results["pushplus"])

    if not results:
        logger.warning("未配置 SERVERCHAN_SENDKEY 或 PUSHPLUS_TOKEN，跳过微信推送")
    else:
        logger.info("推送结果: %s", results)
    return results
