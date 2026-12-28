"""LLM 结构化摘要：DeepSeek 主 / Gemini Flash 备，JSON Schema 校验，失败重试并支持降级。

第二阶段起输入是「事件簇候选」（同一事件多篇报道合并后的一条），输出新增：
- entities：2–5 个规范实体名（用于跨天实体账本与时间线）
- trend：若候选带 known_entities（实体账本里过去 30 天的历史），生成 🔗 线索追踪 一句
- opposing_urls：仅当报道簇内存在反方/质疑报道时，标出其 URL（必须来自候选 links）
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any

from jsonschema import Draft202012Validator
from openai import OpenAI

from src.config import env, load_env

logger = logging.getLogger(__name__)

# 反方/风险视角的强制标注：没有抓取池内的反方报道链接时，必须标注为模型推断
RISK_TAG = "[模型推断，未验证]"
TREND_TAG = "🔗 线索追踪："
MAX_ATTEMPTS_PER_PROVIDER = 2

SYSTEM_PROMPT = """你是一名严谨的全球科技情报分析师。
规则：
1. 只依据用户提供的候选事件（标题、摘要、来源、报道簇链接）写作，禁止编造候选材料中不存在的事实、数字、引述或人物。
2. 输出必须是一个严格合法的 JSON 对象，不要输出 Markdown 代码块、注释或任何额外文字。
3. 全部使用简体中文写作。"""

# 输出 JSON Schema：严格校验结构；字段长度只做宽松上限，避免过度约束导致重试
OUTPUT_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["items", "wildcard_id"],
    "additionalProperties": False,
    "properties": {
        "items": {
            "type": "array",
            "minItems": 1,
            "maxItems": 60,
            "items": {
                "type": "object",
                "required": ["id", "headline", "fact", "insight", "risk", "concept", "entities", "trend"],
                "additionalProperties": False,
                "properties": {
                    "id": {"type": "string", "minLength": 1},
                    "headline": {"type": "string", "minLength": 2},
                    "fact": {"type": "string", "minLength": 5},
                    "insight": {"type": "string", "minLength": 5},
                    "risk": {"type": "string", "minLength": 5},
                    "concept": {"type": "string"},
                    "entities": {
                        "type": "array",
                        "maxItems": 8,
                        "items": {"type": "string", "minLength": 1},
                    },
                    "trend": {"type": "string"},
                    "opposing_urls": {"type": "array", "items": {"type": "string", "minLength": 1}},
                    # fields：知识领域标签（可选；用于探索雷达发现新领域，缺失不影响校验）
                    "fields": {
                        "type": "array",
                        "maxItems": 4,
                        "items": {"type": "string", "minLength": 1},
                    },
                },
            },
        },
        "wildcard_id": {"type": "string", "minLength": 1},
    },
}
_VALIDATOR = Draft202012Validator(OUTPUT_SCHEMA)
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

# LLM 辅助事件聚类（跨语言/跨角度合并）的输出 Schema
CLUSTER_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["groups"],
    "additionalProperties": False,
    "properties": {
        "groups": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "array",
                "minItems": 1,
                "items": {"type": "string", "minLength": 1},
            },
        }
    },
}
_CLUSTER_VALIDATOR = Draft202012Validator(CLUSTER_SCHEMA)

CLUSTER_SYSTEM_PROMPT = """你是严谨的科技情报编辑。
规则：
1. 只根据用户给出的候选事件列表分组，不要引入外部信息。
2. 输出必须是一个严格合法的 JSON 对象，不要输出 Markdown 代码块、注释或任何额外文字。"""


class LLMUnavailable(RuntimeError):
    """所有已配置的 LLM 提供方均不可用或校验连续失败。"""


@dataclass
class Provider:
    name: str
    api_key: str
    base_url: str
    model: str


def configured_providers() -> list[Provider]:
    """按优先级返回已配置 key 的提供方：DeepSeek 主，Gemini 备。"""
    load_env()
    providers: list[Provider] = []
    if env("DEEPSEEK_API_KEY"):
        providers.append(
            Provider(
                name="deepseek",
                api_key=env("DEEPSEEK_API_KEY"),
                base_url=env("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
                model=env("DEEPSEEK_MODEL", "deepseek-chat"),
            )
        )
    if env("GEMINI_API_KEY"):
        providers.append(
            Provider(
                name="gemini",
                api_key=env("GEMINI_API_KEY"),
                base_url=env("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
                model=env("GEMINI_MODEL", "gemini-3.5-flash-lite"),
            )
        )
    return providers


def build_messages(candidates: list[dict[str, Any]], focus_areas: list[str] | None = None) -> list[dict[str, str]]:
    """候选结构（每条=一个事件簇）：
    id / track / sources / titles / summary / published / links[{url,source,title}] /
    entity_hints（确定性别名匹配结果）/ known_entities（实体账本 30 天内历史）
    """
    focus_text = "、".join(str(area) for area in (focus_areas or []) if str(area).strip())
    fields_rule = (
        "8. fields：每条给 1-3 个「知识领域」标签（用于拓宽知识面、发现新的探索方向）。"
        + (f"若内容属于以下已跟踪领域之一，必须直接使用列表里的原写法：{focus_text}。" if focus_text else "")
        + "若都不属于，再写一个新的领域名（2-8 个字，如“合成生物学”“量子传感”）。fields 不能为空数组。\n"
    )
    instructions = (
        f"以下是过去 24 小时内抓取的 {len(candidates)} 条候选科技事件。每条是「一个事件」的聚类："
        "可能包含多家来源的报道（titles 为各篇标题），links 为报道簇链接，"
        "entity_hints 为已知规范实体提示，known_entities 为实体账本里 30 天内的历史（可能为空）。\n"
        "请为每条候选生成一张中文情报卡，并只输出如下结构的 JSON：\n"
        '{"items":[{"id":"原样返回候选的 id","headline":"中文标题，≤40字，去掉水分和套话",'
        '"fact":"一句话核心事实，≤80字，只陈述候选标题/摘要中明确出现的内容",'
        '"insight":"价值与趋势解读：为什么值得关注、可能颠覆什么领域（1-2句，≤100字）",'
        '"risk":"反方/风险视角（1句，≤100字）",'
        '"concept":"可选：若涉及硬核术语，用1-2句大白话科普；无需解释则填空字符串",'
        '"entities":["2-5个规范实体名"],'
        '"fields":["1-3个知识领域标签"],'
        '"trend":"线索追踪语句；候选没有 known_entities 时为空字符串 \\"\\"",'
        '"opposing_urls":["仅来自候选 links 的反方/质疑报道 URL，通常为空数组"]}],'
        '"wildcard_id":"最具奇点感/最不可思议的1条候选的 id"}\n'
        "硬性规则：\n"
        "1. items 必须覆盖全部候选；id 只能取自候选列表，不得新增、改写或遗漏；按重要性从高到低排序。\n"
        "2. fact 只能复述候选 titles/summary 中明确出现的内容；不确定的信息宁可不写。\n"
        "3. entities：每条给 2-5 个用于跨天追踪的规范实体名（公司/产品/技术/政策，如 OpenAI、英伟达、具身智能、AI4S、Robotaxi）。"
        "若候选提供了 entity_hints，凡确实相关的必须沿用 hints 里的写法；不要写“AI”“科技”“模型”“公司”这类泛词。\n"
        f"4. trend：仅当候选的 known_entities 非空时，写一句以 {TREND_TAG} 开头的对比，"
        "格式为「🔗 线索追踪：相比 M月D日的进展，今天的新变化是……」（≤80字，取 known_entities 中最相关一条的 last_date，"
        "对比 last_headline/last_fact 与今天的事实，不得编造历史）。"
        '候选没有 known_entities 时，trend 必须是空字符串 ""。\n'
        "5. opposing_urls：仅当候选 links 中某篇报道的标题/来源明显持批评、质疑或反方立场时，才把其 url（必须逐字取自 links）填入；"
        "通常为空数组 []。不得编造 URL。\n"
        f"6. risk：若 opposing_urls 非空，先引用该反方报道中的观点（仍不得编造）；否则 risk 必须以 {RISK_TAG} 开头，再写你的推断。\n"
        "7. 全部使用简体中文；不要输出 JSON 以外的任何文字。\n"
        + fields_rule
        + "候选列表：\n" + json.dumps(candidates, ensure_ascii=False)
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": instructions},
    ]


def parse_json_object(text: str) -> dict[str, Any]:
    """解析模型返回的 JSON；容忍 ```json 围栏与前后杂字。"""
    if not text or not text.strip():
        raise ValueError("模型返回为空")
    cleaned = _FENCE_RE.sub("", text.strip())
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("模型输出中没有 JSON 对象") from None
        data = json.loads(cleaned[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("模型输出的顶层必须是 JSON 对象")
    return data


def validate_output(data: dict[str, Any], candidate_ids: set[str]) -> dict[str, Any]:
    """JSON Schema + 业务校验：id 必须来自候选、不可重复；wildcard 非法时回退第一条。

    注：risk 是否强制加 [模型推断，未验证] 取决于报道簇里有没有 [反方] 链接，
    这一步放到 pipeline.build_records 里结合链接关系处理。
    """
    errors = sorted(_VALIDATOR.iter_errors(data), key=lambda err: list(err.absolute_path))
    if errors:
        first = errors[0]
        path = ".".join(str(part) for part in first.absolute_path) or "(root)"
        raise ValueError(f"JSON Schema 校验失败 @ {path}: {first.message}")

    seen: set[str] = set()
    for item in data["items"]:
        if item["id"] not in candidate_ids:
            raise ValueError(f"模型返回了未知 id: {item['id']}")
        if item["id"] in seen:
            raise ValueError(f"模型重复返回了 id: {item['id']}")
        seen.add(item["id"])
        for key in ("headline", "fact", "insight", "risk", "concept", "trend"):
            item[key] = item[key].strip()
        if isinstance(item.get("fields"), list):
            item["fields"] = [str(label).strip() for label in item["fields"] if str(label).strip()]

    if len(seen) < len(candidate_ids):
        logger.warning("LLM 仅覆盖 %d/%d 条候选（其余不进入日报）", len(seen), len(candidate_ids))

    if data["wildcard_id"] not in seen:
        logger.warning("wildcard_id (%s) 不在返回列表内，回退为第一条", data["wildcard_id"])
        data["wildcard_id"] = data["items"][0]["id"]
    return data


def build_cluster_messages(candidates: list[dict[str, Any]]) -> list[dict[str, str]]:
    instructions = (
        f"以下是对今日报道做了初步确定性聚类后的 {len(candidates)} 个候选事件，"
        "每条包含 id / track / sources / titles / summary。\n"
        "请判断哪些候选其实在报道「同一件具体事件」（包括跨语言、跨媒体、不同角度或立场），把它们合并。\n"
        '只输出如下结构的 JSON：{"groups":[["id1","id2"],...]}\n'
        "硬性规则：\n"
        "1. 每个候选 id 必须且只能在 groups 中出现一次；没有同伴的事件单独成组。\n"
        "2. 只有明确指向同一具体事件（同一主体 + 同一动作/产品/论文/事故/发布）才合并；"
        "同一家公司的不同事件不要合并；围绕同一事件的事实报道与评论/批评文章可以合并。\n"
        "3. 不要输出解释或 JSON 以外的任何文字。\n"
        "候选事件：\n" + json.dumps(candidates, ensure_ascii=False)
    )
    return [
        {"role": "system", "content": CLUSTER_SYSTEM_PROMPT},
        {"role": "user", "content": instructions},
    ]


def validate_groups(data: dict[str, Any], candidate_ids: set[str]) -> list[list[str]]:
    """校验 LLM 聚类结果：id 必须来自候选且不重复；漏掉的候选自动作为单元素组补回。"""
    errors = sorted(_CLUSTER_VALIDATOR.iter_errors(data), key=lambda err: list(err.absolute_path))
    if errors:
        first = errors[0]
        path = ".".join(str(part) for part in first.absolute_path) or "(root)"
        raise ValueError(f"聚类 JSON Schema 校验失败 @ {path}: {first.message}")

    groups: list[list[str]] = []
    seen: set[str] = set()
    for raw_group in data["groups"]:
        group: list[str] = []
        for cid in raw_group:
            if cid not in candidate_ids:
                raise ValueError(f"聚类结果包含未知 id: {cid}")
            if cid in seen:
                raise ValueError(f"聚类结果重复出现 id: {cid}")
            seen.add(cid)
            group.append(cid)
        if group:
            groups.append(group)
    missing = sorted(candidate_ids - seen)
    if missing:
        logger.warning("LLM 聚类漏掉 %d 个候选，已按单独事件补回：%s", len(missing), ", ".join(missing[:5]))
        groups.extend([cid] for cid in missing)
    return groups


def group_events(candidates: list[dict[str, Any]]) -> list[list[str]]:
    """LLM 辅助事件聚类：把跨语言/跨角度报道同一事件的候选归为一组。失败抛 LLMUnavailable。"""
    candidate_ids = {str(candidate["id"]) for candidate in candidates}
    provider, groups, attempt = _run_with_providers(
        lambda: build_cluster_messages(candidates),
        lambda raw: validate_groups(parse_json_object(raw), candidate_ids),
    )
    logger.info(
        "LLM 辅助聚类成功：provider=%s model=%s 候选=%d -> 事件=%d attempts=%d",
        provider.name, provider.model, len(candidates), len(groups), attempt,
    )
    return groups


# ============================================================
# 站内精读（原文编译）：把原文正文段落编译成中文长摘要
# ============================================================

DEEP_READ_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["items"],
    "additionalProperties": False,
    "properties": {
        "items": {
            "type": "array",
            "minItems": 1,
            "maxItems": 30,
            "items": {
                "type": "object",
                "required": ["id", "summary"],
                "additionalProperties": False,
                "properties": {
                    "id": {"type": "string", "minLength": 1},
                    "summary": {"type": "string"},
                },
            },
        }
    },
}
_DEEP_READ_VALIDATOR = Draft202012Validator(DEEP_READ_SCHEMA)

DEEP_READ_SYSTEM_PROMPT = """你是严谨的科技情报编辑。
规则：
1. 只根据用户提供的网页正文摘录写作，禁止编造正文中没有的数字、引述、人物或事实。
2. 输出必须是一个严格合法的 JSON 对象，不要输出 Markdown 代码块、注释或任何额外文字。
3. 全部使用简体中文写作，专有名词可保留原文。"""


def build_deep_read_messages(articles: list[dict[str, Any]]) -> list[dict[str, str]]:
    instruction = (
        f"下面是 {len(articles)} 篇已抓取的文章正文摘录（可能被截断，也可能是付费墙/反爬导致的残缺内容）。\n"
        "请为每篇写一段中文「站内精读」编译稿，让读者不必跳转外网原文即可掌握要点。\n"
        '只输出如下结构的 JSON：{"items":[{"id":"原样返回 id","summary":"中文编译稿"}]}\n'
        "硬性规则：\n"
        "1. 对普通条目（没有 partial 标记）：summary 每条 250-450 字，按「背景 / 关键事实与数据 / 各方观点或影响 / 结论或待观察点」组织，"
        "写成 2-4 个自然段（段落之间用 \\n\\n 分隔），不要用 Markdown 标题、列表或加粗；"
        "正文残缺或没有足够信息时，summary 必须填空字符串 \"\"。\n"
        "2. 对带 \"partial\": true 的条目（原文抓取受限，只提供了标题与 RSS 摘要）：写 120-200 字的一段速读，"
        "第一句必须以「（原文抓取受限，以下基于标题与 RSS 摘要）」开头，只复述标题/摘要里明确出现的信息，不得编造细节。\n"
        "3. 忠于给出的正文：不得编造数字、引述、人物。\n"
        "4. 每个候选 id 都要在 items 中出现一次，不得遗漏或新增 id。\n"
        "文章列表：\n" + json.dumps(articles, ensure_ascii=False)
    )
    return [
        {"role": "system", "content": DEEP_READ_SYSTEM_PROMPT},
        {"role": "user", "content": instruction},
    ]


def validate_deep_read(data: dict[str, Any], candidate_ids: set[str]) -> dict[str, Any]:
    errors = sorted(_DEEP_READ_VALIDATOR.iter_errors(data), key=lambda err: list(err.absolute_path))
    if errors:
        first = errors[0]
        path = ".".join(str(part) for part in first.absolute_path) or "(root)"
        raise ValueError(f"精读 JSON Schema 校验失败 @ {path}: {first.message}")
    seen: set[str] = set()
    for item in data["items"]:
        if item["id"] not in candidate_ids:
            raise ValueError(f"精读结果包含未知 id: {item['id']}")
        if item["id"] in seen:
            raise ValueError(f"精读结果重复出现 id: {item['id']}")
        seen.add(item["id"])
        item["summary"] = item["summary"].strip()
    return data


def deep_read(articles: list[dict[str, Any]], settings: dict[str, Any] | None = None) -> dict[str, str]:
    """编译原文 → {signal_id: 中文精读}；全部提供方失败抛 LLMUnavailable（由调用方决定是否忽略）。"""
    if not articles:
        return {}
    candidate_ids = {str(article["id"]) for article in articles}
    provider, data, attempt = _run_with_providers(
        lambda: build_deep_read_messages(articles),
        lambda raw: validate_deep_read(parse_json_object(raw), candidate_ids),
    )
    summaries = {str(item["id"]): item["summary"] for item in data["items"] if item["summary"]}
    logger.info(
        "LLM 站内精读成功：provider=%s model=%s articles=%d 有效=%d attempts=%d",
        provider.name, provider.model, len(articles), len(summaries), attempt,
    )
    return summaries


def _chat(provider: Provider, messages: list[dict[str, str]]) -> str:
    client = OpenAI(
        api_key=provider.api_key,
        base_url=provider.base_url,
        timeout=180.0,  # 推理型模型单次可能较慢（中转站 v4.1-flash 实测整期约 70s）
        max_retries=0,  # 重试由本模块统一控制，避免 SDK 静默重试放大延迟
    )
    kwargs: dict[str, Any] = {"model": provider.model, "messages": messages, "temperature": 0.2}
    try:
        response = client.chat.completions.create(**kwargs, response_format={"type": "json_object"})
    except Exception as exc:
        # 个别兼容端点不支持 response_format，去掉后重试一次
        if "response_format" in str(exc).lower():
            logger.warning("[%s] 不支持 response_format，改为普通模式: %s", provider.name, str(exc)[:160])
            response = client.chat.completions.create(**kwargs)
        else:
            raise
    content = (response.choices[0].message.content or "").strip() if response.choices else ""
    if not content:
        raise ValueError("模型返回内容为空")
    return content


def _run_with_providers(build_messages_fn: Any, validate_fn: Any) -> tuple[Provider, Any, int]:
    """按优先级依次尝试各提供方；每个提供方最多 MAX_ATTEMPTS_PER_PROVIDER 次，校验失败时把错误反馈给模型重试。

    返回 (provider, 校验后的结果, 生效的尝试次数)；全部失败抛 LLMUnavailable。
    """
    providers = configured_providers()
    if not providers:
        raise LLMUnavailable("未配置 DEEPSEEK_API_KEY 或 GEMINI_API_KEY")

    errors: list[str] = []
    for provider in providers:
        base_messages = build_messages_fn()
        messages = list(base_messages)
        for attempt in range(1, MAX_ATTEMPTS_PER_PROVIDER + 1):
            raw = ""
            try:
                raw = _chat(provider, messages)
                result = validate_fn(raw)
                return provider, result, attempt
            except Exception as exc:  # noqa: BLE001 — 任何失败都先重试，再切备用提供方
                message = f"{provider.name}#{attempt}: {type(exc).__name__}: {str(exc)[:220]}"
                errors.append(message)
                logger.warning("LLM 调用/校验失败 %s", message)
                # 鉴权类错误（Key 无效/过期）重试没有意义，直接切下一个提供方
                if getattr(exc, "status_code", None) in (401, 403):
                    logger.warning("[%s] 鉴权失败，跳过该提供方剩余重试", provider.name)
                    break
                if attempt < MAX_ATTEMPTS_PER_PROVIDER:
                    retry_messages: list[dict[str, str]] = []
                    if raw:
                        retry_messages.append({"role": "assistant", "content": raw})
                    retry_messages.append(
                        {
                            "role": "user",
                            "content": f"上一次输出未通过校验：{str(exc)[:300]}。请修正后重新输出，只返回合法 JSON 对象，不要输出任何其他文字。",
                        }
                    )
                    messages = list(base_messages) + retry_messages

    raise LLMUnavailable("所有 LLM 提供方均失败：" + " | ".join(errors[-3:]))


def summarize(candidates: list[dict[str, Any]], settings: dict[str, Any] | None = None) -> dict[str, Any]:
    """调用 LLM 生成结构化摘要。成功返回 {provider, model, items, wildcard_id, degraded}；全部失败抛 LLMUnavailable。"""
    settings = settings or {}
    candidate_ids = {str(candidate["id"]) for candidate in candidates}
    focus_areas = settings.get("focus_areas") if isinstance(settings.get("focus_areas"), list) else None
    provider, data, attempt = _run_with_providers(
        lambda: build_messages(candidates, focus_areas),
        lambda raw: validate_output(parse_json_object(raw), candidate_ids),
    )
    logger.info(
        "LLM 摘要成功：provider=%s model=%s items=%d attempts=%d",
        provider.name, provider.model, len(data["items"]), attempt,
    )
    return {
        "provider": provider.name,
        "model": provider.model,
        "items": data["items"],
        "wildcard_id": data["wildcard_id"],
        "degraded": False,
    }
