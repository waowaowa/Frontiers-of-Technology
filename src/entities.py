"""轻量实体账本：data/entities.json（实体索引）+ data/aliases.json（别名映射，支持手动合并）。

命令行用法：
    python -m src.entities list                  # 列出当前账本中的实体
    python -m src.entities merge 旧名 规范名      # 手动合并两个疑似同一实体
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.config import PROJECT_ROOT

logger = logging.getLogger(__name__)

DATA_DIR = PROJECT_ROOT / "data"
ENTITIES_PATH = DATA_DIR / "entities.json"
ALIASES_PATH = DATA_DIR / "aliases.json"

BEIJING_TZ = timezone(timedelta(hours=8))
LOOKBACK_DAYS = 30                 # 线索追踪回看窗口
MAX_HISTORY_PER_ENTITY = 60        # 每个实体保留的历史条目上限
MAX_ENTITIES_PER_RECORD = 5
MAX_BUILTIN_LOOKBACK_DAY = 90      # 账本中超过该天数的历史不参与线索追踪（仍保留在文件里）

DEFAULT_ALIASES: dict[str, list[str]] = {
    "OpenAI": ["openai", "open ai", "openai公司"],
    "谷歌": ["google", "alphabet", "谷歌公司"],
    "特斯拉": ["tesla", "特斯拉"],
    "Anthropic": ["anthropic"],
    "Claude": ["claude", "claude code"],
    "Gemini": ["gemini"],
    "DeepSeek": ["deepseek", "深度求索"],
    "英伟达": ["nvidia", "英伟达"],
    "微软": ["microsoft", "微软"],
    "Meta": ["meta", "facebook"],
    "苹果": ["apple"],
    "亚马逊": ["amazon", "aws"],
    "华为": ["huawei"],
    "字节跳动": ["bytedance", "字节跳动", "抖音"],
    "具身智能": ["embodied ai", "embodied intelligence", "具身智能"],
    "人形机器人": ["humanoid", "humanoid robot", "人形机器人"],
    "AI4S": ["ai for science", "ai4s", "科学智能"],
    "Robotaxi": ["robotaxi", "自动驾驶出租车"],
    "脑机接口": ["bci", "brain-computer interface", "脑机接口"],
    "合成生物学": ["synthetic biology", "合成生物学"],
    "核聚变": ["nuclear fusion", "fusion", "核聚变"],
    "量子计算": ["quantum computing", "quantum computer", "量子计算"],
}


def _now_iso() -> str:
    return datetime.now(BEIJING_TZ).isoformat(timespec="seconds")


def _read_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("读取 %s 失败，按空数据处理：%s", path, exc)
        return default
    return data if isinstance(data, dict) else default


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_aliases(path: Path = ALIASES_PATH) -> dict[str, Any]:
    """读取别名映射；文件不存在时使用内置种子（不写盘）。"""
    if not path.exists():
        return {"version": 1, "updated_at": _now_iso(), "aliases": {k: list(v) for k, v in DEFAULT_ALIASES.items()}}
    data = _read_json(path, {"aliases": {}})
    aliases = data.get("aliases")
    if not isinstance(aliases, dict):
        data["aliases"] = {}
    return data


def load_ledger(path: Path = ENTITIES_PATH) -> dict[str, Any]:
    data = _read_json(path, {"version": 1, "entities": {}})
    if not isinstance(data.get("entities"), dict):
        data["entities"] = {}
    return data


def save_ledger(ledger: dict[str, Any], path: Path = ENTITIES_PATH) -> None:
    ledger["updated_at"] = _now_iso()
    _write_json_atomic(path, ledger)


def save_aliases(aliases: dict[str, Any], path: Path = ALIASES_PATH) -> None:
    aliases["updated_at"] = _now_iso()
    _write_json_atomic(path, aliases)


class AliasIndex:
    """别名 → 规范实体名。优先级：账本已有实体 > aliases.json 规范名 > 新名字。"""

    def __init__(self, aliases_data: dict[str, Any], ledger: dict[str, Any]):
        self._lookup: dict[str, str] = {}
        entities = ledger.get("entities") or {}

        for name, entity in entities.items():
            self._register(name, name)
            for alias in (entity.get("aliases") or []):
                self._register(alias, name)

        for canonical, alias_list in sorted((aliases_data.get("aliases") or {}).items()):
            display = self._lookup.get(str(canonical).strip().lower(), str(canonical).strip())
            self._register(canonical, display)
            for alias in (alias_list or []):
                if str(alias).strip().lower() not in self._lookup:
                    self._register(alias, display)

        # 文本匹配表：长别名优先，避免短词先命中
        self._match_list: list[tuple[str, str]] = sorted(
            self._lookup.items(), key=lambda pair: len(pair[0]), reverse=True
        )

    def _register(self, alias: str, canonical: str) -> None:
        key = str(alias).strip().lower()
        if key and canonical:
            self._lookup[key] = canonical

    def normalize(self, name: str) -> str:
        """把 LLM 返回的实体名归一到规范名；未知名字清理后原样保留。"""
        cleaned = re.sub(r"\s+", " ", str(name or "")).strip().strip("#＃·・ ")
        if not cleaned:
            return ""
        return self._lookup.get(cleaned.lower(), cleaned[:40])

    def find_in_text(self, text: str) -> list[str]:
        """在一段文本中按别名表找出已知实体（确定性预识别，用于给 LLM 提示与检索历史）。"""
        if not text:
            return []
        lowered = text.lower()
        found: list[str] = []
        for alias, canonical in self._match_list:
            if canonical in found:
                continue
            if self._contains(lowered, alias):
                found.append(canonical)
        return found

    @staticmethod
    def _contains(lowered_text: str, alias: str) -> bool:
        if not alias:
            return False
        # 纯英文/数字别名要求词边界，避免 "meta" 命中 "metadata"
        if re.fullmatch(r"[a-z0-9 ._\-]+", alias):
            return re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", lowered_text) is not None
        return alias in lowered_text


def recent_history(
    ledger: dict[str, Any],
    entity_names: list[str],
    today: date,
    days: int = LOOKBACK_DAYS,
    exclude_signal_id: str | None = None,
) -> list[dict[str, Any]]:
    """检索每个实体在过去 N 天内、今天之前最近的一条历史信号（用于生成 🔗 线索追踪）。"""
    cutoff = (today - timedelta(days=days)).isoformat()
    today_iso = today.isoformat()
    entities = ledger.get("entities") or {}
    out: list[dict[str, Any]] = []
    for name in entity_names:
        entity = entities.get(name)
        if not entity:
            continue
        candidates = [
            entry
            for entry in (entity.get("history") or [])
            if cutoff <= str(entry.get("date", "")) < today_iso
            and entry.get("signal_id") != exclude_signal_id
        ]
        if not candidates:
            continue
        candidates.sort(key=lambda entry: (str(entry.get("date", "")), str(entry.get("signal_id", ""))), reverse=True)
        latest = candidates[0]
        out.append(
            {
                "entity": name,
                "last_date": latest.get("date"),
                "last_headline": latest.get("headline", ""),
                "last_fact": str(latest.get("fact", ""))[:160],
            }
        )
    return out


def update_ledger(ledger: dict[str, Any], records: list[dict[str, Any]]) -> dict[str, Any]:
    """把当日记录合入实体账本：以本次运行结果替换这些日期（date）的全部历史记录，保证同日重跑幂等且无残留。"""
    entities = ledger.setdefault("entities", {})
    affected_dates = {str(record.get("date") or "") for record in records}
    affected_dates.discard("")
    # 先移除这些日期的旧历史（上次同日运行留下的旧 signal_id 不应残留）
    if affected_dates:
        for entity in entities.values():
            entity["history"] = [
                entry for entry in (entity.get("history") or []) if str(entry.get("date", "")) not in affected_dates
            ]

    for record in records:
        date_str = record["date"]
        for raw_name in record.get("entities") or []:
            name = str(raw_name).strip()
            if not name:
                continue
            entity = entities.get(name)
            if entity is None:
                entity = {"name": name, "aliases": [], "first_seen": date_str, "last_seen": date_str, "mention_count": 0, "history": []}
                entities[name] = entity
            entity["first_seen"] = min(str(entity.get("first_seen") or date_str), date_str)
            entity["last_seen"] = max(str(entity.get("last_seen") or date_str), date_str)
            entity["history"].append(
                {
                    "date": date_str,
                    "signal_id": record["id"],
                    "headline": record.get("headline", ""),
                    "fact": record.get("fact", ""),
                    "url": record.get("url", ""),
                    "track": record.get("track", ""),
                }
            )

    for entity in entities.values():
        history = sorted(entity.get("history") or [], key=lambda entry: (str(entry.get("date", "")), str(entry.get("signal_id", ""))))
        if len(history) > MAX_HISTORY_PER_ENTITY:
            history = history[-MAX_HISTORY_PER_ENTITY:]
        entity["history"] = history
        entity["mention_count"] = len(history)

    return ledger


def merge_entities(
    old_name: str,
    new_name: str,
    entities_path: Path = ENTITIES_PATH,
    aliases_path: Path = ALIASES_PATH,
) -> tuple[str, str]:
    """手动把 old_name 合并进 new_name：迁移历史、写入别名映射。返回 (旧名, 规范名)。"""
    aliases_data = load_aliases(aliases_path)
    ledger = load_ledger(entities_path)
    entities: dict[str, Any] = ledger.get("entities") or {}
    index = AliasIndex(aliases_data, ledger)

    old_lower = old_name.strip().lower()
    old_key = next((key for key in entities if key.lower() == old_lower), None)
    if old_key is None:
        # 也允许按别名找到已存在的实体
        resolved = index.normalize(old_name)
        old_key = resolved if resolved in entities else None
    if old_key is None:
        raise SystemExit(f"未找到实体：{old_name}（可用 python -m src.entities list 查看现有实体）")

    new_display = index.normalize(new_name) or new_name.strip()
    new_key = next((key for key in entities if key.lower() == new_display.lower()), new_display)
    if new_key == old_key:
        raise SystemExit(f"“{old_name}” 与 “{new_name}” 已经是同一个实体（{new_key}）")

    old_entity = entities.pop(old_key)
    target = entities.get(new_key)
    if target is None:
        target = {"name": new_key, "aliases": [], "first_seen": old_entity.get("first_seen"), "last_seen": old_entity.get("last_seen"), "mention_count": 0, "history": []}
        entities[new_key] = target

    # 合并历史（按 signal_id 去重），重算首末次出现与计数
    merged_history: dict[str, dict[str, Any]] = {}
    for entry in list(target.get("history") or []) + list(old_entity.get("history") or []):
        merged_history[str(entry.get("signal_id", ""))] = entry
    history = sorted(merged_history.values(), key=lambda entry: (str(entry.get("date", "")), str(entry.get("signal_id", ""))))
    if len(history) > MAX_HISTORY_PER_ENTITY:
        history = history[-MAX_HISTORY_PER_ENTITY:]
    target["history"] = history
    target["mention_count"] = len(history)
    target["first_seen"] = min(str(target.get("first_seen") or "9999"), str(old_entity.get("first_seen") or "9999"))
    target["last_seen"] = max(str(target.get("last_seen") or ""), str(old_entity.get("last_seen") or ""))

    # 写入别名映射，并迁移旧实体的别名
    alias_map = aliases_data.setdefault("aliases", {})
    canonical_aliases = alias_map.setdefault(new_key, [])
    for alias in [old_key] + list(old_entity.get("aliases") or []) + [old_entity.get("name", old_key)]:
        cleaned = str(alias).strip()
        if cleaned and cleaned.lower() not in {str(existing).lower() for existing in canonical_aliases} and cleaned != new_key:
            canonical_aliases.append(cleaned)
    # 若被合并实体本身是某个规范名的 key，删除它
    if old_key in alias_map:
        for alias in alias_map.pop(old_key) or []:
            if str(alias).strip() and str(alias).lower() != new_key.lower():
                canonical_aliases.append(str(alias).strip())

    ledger["entities"] = entities
    save_ledger(ledger, entities_path)
    save_aliases(aliases_data, aliases_path)
    return old_key, new_key


def _main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="实体账本维护工具")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="列出实体账本中的实体")
    merge_cmd = sub.add_parser("merge", help="手动合并两个疑似同一实体：merge 旧名 规范名")
    merge_cmd.add_argument("old_name")
    merge_cmd.add_argument("new_name")
    args = parser.parse_args(argv)

    if args.command == "list":
        ledger = load_ledger()
        entities = ledger.get("entities") or {}
        if not entities:
            print("实体账本为空（还没有跑过流水线）")
            return 0
        rows = sorted(entities.items(), key=lambda kv: (-int(kv[1].get("mention_count", 0)), kv[0]))
        print(f"共 {len(rows)} 个实体（data/entities.json）：")
        for name, entity in rows:
            print(f"  {name:<20} 提及 {entity.get('mention_count', 0):>3} 次   最近 {entity.get('last_seen', '-')}")
        return 0

    old_key, new_key = merge_entities(args.old_name, args.new_name)
    print(f"已合并：{old_key} -> {new_key}（历史已迁移，别名已写入 data/aliases.json）")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
