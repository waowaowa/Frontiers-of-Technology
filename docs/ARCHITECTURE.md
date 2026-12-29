# 架构与数据格式 / Architecture & Data

## 流水线总览

```
fetch.py          抓取三轨 RSS/Atom + Hacker News API（18 个正式源 + 探索雷达自动源）
   │             单源隔离 · 超时/重试/退避 · requests 失败自动 curl 兜底
   ▼
filter/score      24 小时窗口 → 轨道权重×源权重+时效打分
   ▼
select_clusters   三轨配额（A 40% / B 30% / C 30%）+ 单源上限 2 → 候选池（limit+6）
   ▼
cluster.py        确定性聚类（同 URL / 标题相似 / 字符相似 / 中英文 token Jaccard）
   ▼
llm.group_events  LLM 辅助聚类：跨语言/跨角度合并同一事件（失败自动回退确定性结果）
   ▼
select_clusters   合并后按同样配额选出最终 15 条
   ▼
entities.py       别名匹配实体 + 检索账本过去 30 天历史（known_entities）
   ▼
llm.summarize     DeepSeek 主 / Gemini 备；JSON Schema 校验 + 重试 + 降级
   │            输出：headline / fact / insight / risk / concept / entities / fields / trend / opposing_urls
   ▼
deepread.py       抓 Top 15 原文正文（解析 Google News 跳转；失败标 partial）
   ▼
llm.deep_read     分批（5 篇/批）编译中文站内精读（250–450 字；partial 为 120–200 字受限速读）
   ▼
build_records     合并本地事件簇 → 记录（links 含 [原始][交叉印证][反方][政策]；没有反方链接时 risk 强制补 [模型推断，未验证]）
   ▼
save_jsonl        以本次运行覆盖 data/YYYY-MM-DD.jsonl
   ▼
radar.py          记录 fields → 更新 data/radar.json → 新领域达阈值自动生成 config/auto_feeds.yaml 探索源（TTL/上限/自愈）
   ▼
entities.py       实体账本按日期替换当日历史（幂等）
   ▼
push.py           微信完整日报（Top 3 + 奇点 + 三轨全部信号 + 深链）
   ▼
save_health       先写健康日志（含本次结果），供维护者查看与 data/health.json 同步（公开页面不展示）
   ▼
site.py           dist/：HORIZON INTEL 静态站（今日速览 / 实体账本 / 每周复盘+雷达 + PWA）
   ▼
save_health       再次写入（补充 site_build 状态）
```

## 模块职责

| 模块 | 职责 |
|---|---|
| `src/main.py` | CLI 入口：`--dry-run` / `--no-push` / `--config` |
| `src/config.py` | 加载 `.env`、`config/feeds.yaml`（严格校验）与 `config/auto_feeds.yaml`（容错合并） |
| `src/fetch.py` | RSS/Atom（feedparser）与 HN Algolia API 抓取；健康记录；单源隔离；`allow_empty`；curl 兜底 |
| `src/dedupe.py` | URL 规范化、标题归一化与相似度（被 cluster 复用） |
| `src/cluster.py` | `Cluster` 数据结构、`cluster_items()` 确定性聚类、共振加权、`links()` 关系标签、`merge_clusters()` |
| `src/entities.py` | `AliasIndex`、`recent_history()`、`update_ledger()`、`merge_entities()` + 命令行 |
| `src/llm.py` | 统一的 `_run_with_providers()`（提供方顺序 + 鉴权重试跳过 + 校验错误反馈重试）；`group_events()`、`summarize()`、`deep_read()` |
| `src/deepread.py` | 原文抓取、Google News 链接解析（base64 老格式 / 页面跳转 / batchexecute 新格式）、正文抽取 |
| `src/radar.py` | 领域归一 `FieldIndex`、`update_radar()`、`expand_radar()`（TTL 清理 + 自愈）、`radar_summary()` |
| `src/weekly.py` | 周报聚合、新源候选域名（主域名归并）、雷达快照 |
| `src/site.py` | 读 `data/` → `dist/`；健康索引（7 天成功率、连续失败≥3 告警）；复制模板/背景图/PWA 资源、注入 SW 版本；本地预览服务器 |
| `src/push.py` | Server酱 Turbo / PushPlus 推送与错误隔离 |
| `src/pipeline.py` | 编排、打分/选择、记录组装、推送文案（完整日报 + 深链） |
| `templates/` | 单色宇宙风静态站（无外部 CDN；`assets/bg.jpg` 为固定背景图；`sw.js` Service Worker；`manifest.webmanifest` PWA） |

## 数据 Schema

### `data/YYYY-MM-DD.jsonl`（每行一条事件簇信号）

```json
{
  "id": "c30ad5ba73d85",
  "date": "2026-12-28",
  "rank": 1,
  "track": "A",
  "track_name": "宏观共识",
  "headline": "中文标题（≤40字）",
  "fact": "一句话核心事实",
  "insight": "价值与趋势解读",
  "risk": "[模型推断，未验证] 反方/风险视角",
  "concept": "可选：大白话概念卡",
  "deep_read": "站内精读 · 原文编译稿（完整正文 250–450 字，或「（原文抓取受限…）」速读）",
  "trend": "🔗 线索追踪：相比 12月25日的进展，今天的新变化是……（无历史时为空）",
  "entities": ["OpenAI", "AI Agent"],
  "fields": ["大模型", "AI 安全与对齐"],
  "original_title": "代表条目原始标题",
  "summary_input": "代表条目 RSS 摘要",
  "url": "代表条目链接（Google News 跳转已解析为真实发布页时使用真实链接）",
  "source": {"id": "techcrunch_ai", "name": "TechCrunch AI", "lang": "en"},
  "sources": [{"id": "...", "name": "...", "lang": "..."}],
  "published_at": "2026-12-28T...Z",
  "links": [
    {"title": "...", "url": "...", "relation": "原始", "source": "...", "lang": "en", "published_at": "..."},
    {"title": "...", "url": "...", "relation": "交叉印证", "source": "...", "lang": "zh", "published_at": "..."}
  ],
  "wildcard": true,
  "llm": {"provider": "deepseek", "model": "deepseek-v4-flash", "degraded": false},
  "created_at": "2026-12-28T09:19:37+08:00"
}
```

`links[].relation`：`原始` / `交叉印证` / `反方`（只接受报道簇内真实存在的 URL）/ `政策`（`kind: policy` 的源）。每日重跑以最新一次运行为准覆盖当日文件。

### `data/entities.json`

```json
{
  "version": 1,
  "updated_at": "2026-12-28T09:19:37+08:00",
  "entities": {
    "OpenAI": {
      "name": "OpenAI", "aliases": [],
      "first_seen": "2026-12-25", "last_seen": "2026-12-28",
      "mention_count": 6,
      "history": [
        {"date": "2026-12-28", "signal_id": "c...", "headline": "...", "fact": "...", "url": "...", "track": "A"}
      ]
    }
  }
}
```

- 每个实体保留最近 60 条历史；`mention_count = len(history)`；
- 写入时按日期替换当日历史（同日重跑幂等，无旧记录残留）；
- 检索过去 30 天、今天之前最近一条历史作为 `known_entities` 交给 LLM 生成 `🔗 线索追踪`。

### `data/radar.json` / `config/auto_feeds.yaml`

- `radar.json`：`fields` 映射到 `{name, first_seen, last_seen, count, mentions[], status: tracked|candidate|active|expired, auto_feeds[], activated_at, expires_at}`；
- `auto_feeds.yaml`：由 `expand_radar()` 维护，`feeds[]` 每项是标准 feed 结构 + `auto: true / topic / created_at / expires_at`，`allow_empty: true`；
- `config.py` 加载时把 `auto_feeds.yaml` 合并进 `config["feeds"]`（同 id 以正式 `feeds.yaml` 为准）。

### `data/health/YYYY-MM-DD.json`

`feeds_ok / feeds_total / items_fetched / items_after_window / clusters / items_selected / items_written / entities_total / llm / push / site_build / radar / deep_read_count`，以及每源 `ok / http_status / items_total / duration_ms / attempts / error`。

### `data/weekly/YYYY-Www.json`

`week / week_start / week_end / signal_count / days_covered / track_counts / wildcard_count / summary / highlights[] / top_entities[] / new_domain_candidates[] / new_domain_note / radar{...}`。

## 静态站输出（`dist/`）

```
dist/
├── index.html                 # 单页：Hero / 今日速览 / 实体账本 / 每周复盘
├── manifest.webmanifest       # PWA
├── sw.js                      # Service Worker（版本随构建注入；数据网络优先，离线回退缓存）
├── .nojekyll
├── assets/{style.css, app.js, bg.jpg, icon-192.png, icon-512.png}
└── data/{index.json, daily/*.json, entities.json, health.json, weekly/*}
```

前端纯原生 JS：无构建步骤、无外部 CDN；`app.js` 负责全部渲染、搜索、阅读抽屉、深链（`#today/YYYY-MM-DD/<signalId>`）、复制链接、背景滚动模糊与 SW 注册。

## 扩展指南

### 添加一个 RSS / Atom 源

```yaml
- id: my_source          # 唯一 id
  name: 我的源
  url: https://example.com/feed.xml
  track: A               # A / B / C
  lang: zh
  weight: 1.0
  kind: media            # media | policy
  enabled: true
```

`python -m src.main --dry-run` 验证可抓取即可。

### 添加一个 Hacker News 搜索源

```yaml
- id: hn_topic
  name: HN · 某主题
  type: hn
  url: https://hn.algolia.com/api/v1/search?query=embodied+AI&tags=story&numericFilters=points%3E30&hitsPerPage=8
  track: B
  lang: en
  allow_empty: true      # 搜索型源允许 0 条，不算失败
  enabled: true
```

### 新数据源类型

在 `src/fetch.py` 增加 `_parse_xxx(content, feed, summary_chars) -> list[Item]`，并在 `_parser_for()` 分派；保持「单源失败隔离 + 返回健康结构」即可。

### 新领域自动纳入

在 `data/domain_keywords.json` 加一条 `"新领域": {"en": "english keywords", "aliases": [...]}`：探索雷达发现它时可以追加 arXiv / HN 关键词源；或直接把领域名写进 `config/feeds.yaml` 的 `focus_areas` 视为已跟踪。

### 修改 LLM 输出字段

1. 改 `src/llm.py` 的 `OUTPUT_SCHEMA`、`build_messages()`；
2. 改 `src/pipeline.py` 的 `build_records()` 与降级 `build_fallback()`；
3. 改 `templates/assets/app.js` 的卡片/抽屉渲染与 `docs/` 的数据说明；
4. 本地跑 `--no-push`，检查 `data/YYYY-MM-DD.jsonl` 与静态站。
