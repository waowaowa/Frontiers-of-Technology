# 全球前沿科技与跨界情报自动化系统

每天北京时间 09:00 自动抓取 → 事件聚类 → 实体账本 / 线索追踪 → LLM 结构化摘要 → 写入 JSONL 情报账本 → 更新实体账本 → 生成 GitHub Pages 静态站 → 微信日报推送。

> **当前进度：第三阶段（三轨数据源 + 定时自动化 + 移动端阅读）**
> 已完成：
> - 第一阶段：抓取 → 24 小时时间窗 → 去重 → DeepSeek 主（星渡中转）/ Gemini Flash 备的 JSON Schema 校验摘要 → Server酱 / PushPlus 微信推送 → 按日 JSONL 与健康日志。
> - 第二阶段：**事件聚类**（确定性标题相似度 + LLM 跨语言/跨角度合并，报道簇链接带 `[原始]` / `[交叉印证]` / `[反方]` / `[政策]` 标签）、**JSONL 实体账本**（`data/entities.json` + `data/aliases.json`，30 天线索追踪 `🔗 线索追踪：…`，支持手动合并实体）、**每周复盘与新源候选**（`data/weekly/`）、**系统健康**（连续 3 天失败标红）、**GitHub Pages 静态站**（`templates/` → `dist/`，本地预览服务器）。
> - 第三阶段：**18 个三轨数据源**（A 宏观共识 7 个 / B 早期信号 5 个，含 Hacker News API / C 奇点探索 6 个；另附 GitHub Trending 与 YouTube 频道 RSS 可选模板）、**三轨配额 + 单源上限**（避免单一源刷屏）、**GitHub Actions 每日定时任务**（北京时间 09:00、失败重试 3 次、自动提交 `data/`、自动部署 GitHub Pages）、**手机阅读优化**（推送内每条标题直达后台对应信号；静态站为 PWA，可「添加到主屏幕」离线阅读）。

---

## 一、目录结构

```
.
├── .env.example              # 环境变量模板（复制为 .env 后填 Key）
├── .gitignore                # 忽略 .env、__pycache__、dist/ 等
├── requirements.txt          # Python 依赖
├── README.md
├── .github/
│   └── workflows/
│       └── daily_brief.yml   # 每天北京时间 09:00 运行 + 提交 data/ + 部署 GitHub Pages
├── config/
│   └── feeds.yaml            # 三轨数据源配置（18 个启用源）+ 配额/时间窗/LLM 参数
├── data/
│   ├── YYYY-MM-DD.jsonl      # 按日分片的情报账本（每条 = 一个事件簇）
│   ├── entities.json         # 实体账本（mention_count / first_seen / last_seen / history）
│   ├── aliases.json          # 别名映射（实体名 → 别名列表，支持手动合并）
│   ├── health/
│   │   └── YYYY-MM-DD.json   # 各源抓取成功率与本次运行摘要
│   └── weekly/
│       ├── index.json        # 周报索引
│       └── YYYY-Www.json     # 每周复盘 + 新源候选（Top 5 待审批域名）
├── templates/
│   ├── index.html            # 静态站首页模板（PWA 元信息）
│   ├── manifest.webmanifest  # PWA 清单（添加到主屏幕 / 全屏启动）
│   ├── sw.js                 # Service Worker（离线缓存；版本号由构建注入）
│   └── assets/
│       ├── style.css         # 样式（三轨分类色 + 状态色，支持浅色/深色）
│       ├── app.js            # 前端应用（原生 JS，4 个标签页 + 深链定位 + SW 注册）
│       ├── icon-192.png      # PWA 图标
│       └── icon-512.png      # PWA 图标
├── dist/                     # 静态站构建产物（git 忽略；由 src.site 生成，可直接托管 GitHub Pages）
└── src/
    ├── __init__.py
    ├── main.py               # 命令行入口
    ├── config.py             # 读取 .env 与 feeds.yaml
    ├── fetch.py              # RSS/Atom + Hacker News API 抓取（单源隔离、重试、curl 兜底）
    ├── dedupe.py             # URL 规范化 + 标题相似度（被聚类模块复用）
    ├── cluster.py            # 事件聚类：确定性合并 + 多源共振加权 + 报道簇链接/关系标签
    ├── entities.py           # 实体账本：别名索引、历史检索、幂等更新、手动合并 CLI
    ├── llm.py                # DeepSeek 主 / Gemini 备：聚类、摘要、JSON Schema 校验与重试
    ├── weekly.py             # 每周复盘 + 新源候选
    ├── site.py               # 静态站生成（含 PWA 资源）+ 本地预览服务器
    ├── push.py               # Server酱 Turbo / PushPlus 推送
    └── pipeline.py           # 编排流水线 + 三轨配额选择 + 落盘 + 推送文案渲染
```

---

## 二、环境准备

1. 安装 **Python 3.11 或更高版本**（Windows 安装时勾选 *Add python.exe to PATH*）。验证：`python --version`
2. 在项目根目录安装依赖：

   ```bash
   python -m venv .venv
   # Windows PowerShell / CMD：
   .venv\Scripts\activate
   # macOS / Linux：
   source .venv/bin/activate

   pip install -r requirements.txt
   ```

3. 复制环境变量模板：`copy .env.example .env`（macOS/Linux：`cp .env.example .env`）

---

## 三、`.env` 需要填写的 Key

| 变量 | 必填 | 说明 |
|---|---|---|
| `DEEPSEEK_API_KEY` | 建议填（主 LLM） | DeepSeek API Key（官网或 OpenAI 兼容中转站均可） |
| `DEEPSEEK_BASE_URL` | 否 | 官网默认 `https://api.deepseek.com`；中转站填其 `/v1` 地址（如 `https://<你的中转站>/v1`） |
| `DEEPSEEK_MODEL` | 否 | 官网直连用 `deepseek-chat`（2026-12 实测可用，另有 `deepseek-flash`）；中转站填它支持的模型名，如 `deepseek-v4-flash` / `deepseek-v4.1-flash` |
| `GEMINI_API_KEY` | 可选（备用 LLM） | Gemini API Key；DeepSeek 调用/校验失败时自动切换 |
| `GEMINI_BASE_URL` | 否 | 默认 `https://generativelanguage.googleapis.com/v1beta/openai/` |
| `GEMINI_MODEL` | 否 | 默认 `gemini-3.5-flash-lite`（`gemini-2.5-flash` 已对新用户下线） |
| `SERVERCHAN_SENDKEY` | 二选一 | Server酱 Turbo 的 SendKey（https://sct.ftqq.com） |
| `PUSHPLUS_TOKEN` | 二选一 | PushPlus 的 Token（https://www.pushplus.plus） |
| `SITE_URL` | 可选 | GitHub Pages 后台地址；填写后推送末尾带“打开后台”链接 |

最小可用配置：`DEEPSEEK_API_KEY` + 一个推送渠道。一个 Key 都不填也能跑通抓取/聚类/实体账本/静态站：LLM 自动降级为标题速览，推送自动跳过。

---

## 四、运行与测试命令

所有命令都在**项目根目录**执行：

```bash
# 1) 冒烟：只抓取 + 确定性聚类 + 打印候选（不调用 LLM、不写文件、不推送）
python -m src.main --dry-run

# 2) 半程：抓取 + LLM 聚类/摘要 + 实体账本 + 生成 dist/ 静态站，但不发微信
python -m src.main --no-push

# 3) 完整运行：再加微信推送
python -m src.main

# 4) 只重新生成静态站 / 本地预览（http://127.0.0.1:8765/）
python -m src.site build
python -m src.site serve --port 8765

# 5) 只重新生成周报与新源候选
python -m src.weekly

# 6) 实体账本维护
python -m src.entities list
python -m src.entities merge 旧实体名 规范实体名
```

预期输出示例（完整运行）：

```
11:12:45 INFO 数据源 3 个：量子位, TechCrunch AI, MIT Technology Review
11:12:47 INFO   [OK]   量子位                    抓取 10 条（280 ms，尝试 1 次）
11:12:53 INFO LLM 辅助聚类成功：provider=deepseek model=deepseek-v4-flash 候选=14 -> 事件=13 attempts=1
11:12:53 INFO LLM 跨源合并：14 个确定性事件 -> 13 个事件
11:12:53 INFO 过滤：抓取 40 条 -> 近 24 小时 14 条 -> 聚类为 13 个事件 -> 送入 LLM 12 个
11:13:18 INFO LLM 摘要成功：provider=deepseek model=deepseek-v4-flash items=12 attempts=1
11:13:18 INFO 已写入 .../data/2026-12-25.jsonl（12 条，LLM=deepseek/deepseek-v4-flash，降级=False）
11:13:18 INFO 实体账本已更新：29 个实体（data/entities.json）
11:13:18 INFO 静态站已生成：.../dist（日期 1 / 实体 29 / 周报 1 / 健康告警 0）
11:13:19 INFO 推送结果: {'serverchan': 'ok'}
```

退出码约定：`0` 成功；`1` 表示所有数据源都抓取失败，或已配置的推送渠道全部失败（未配置推送渠道不算失败）。

---

## 五、核心数据 Schema

### 5.1 `data/YYYY-MM-DD.jsonl`（每行一条 = 一个事件簇信号）

```json
{
  "id": "c3ce1e1fb6adb",
  "date": "2026-12-25",
  "rank": 1,
  "track": "A",
  "track_name": "宏观共识",
  "headline": "OpenAI曝17个AI智能体自办婚礼，写中文情书办仙侠仪式",
  "fact": "一句话核心事实（≤80字）",
  "insight": "价值与趋势解读（1-2句）",
  "risk": "[模型推断，未验证] 反方/风险视角；若报道簇内有 [反方] 链接则引用该报道",
  "concept": "可选：大白话概念卡；无则空字符串",
  "trend": "🔗 线索追踪：相比12月23日的进展，今天的新变化是……（无历史时为空字符串）",
  "entities": ["OpenAI", "AI Agent", "多智能体"],
  "original_title": "代表条目的原始标题",
  "summary_input": "代表条目的原始摘要（≤200字）",
  "url": "代表条目链接",
  "source": {"id": "qbitai", "name": "量子位", "lang": "zh"},
  "sources": [
    {"id": "qbitai", "name": "量子位", "lang": "zh"},
    {"id": "techcrunch_ai", "name": "TechCrunch AI", "lang": "en"}
  ],
  "published_at": "2026-12-25T01:13:15+00:00",
  "links": [
    {"title": "量子位原文标题", "url": "https://www.qbitai.com/...", "relation": "原始", "source": "量子位", "lang": "zh", "published_at": "..."},
    {"title": "TechCrunch 原文标题", "url": "https://techcrunch.com/...", "relation": "交叉印证", "source": "TechCrunch AI", "lang": "en", "published_at": "..."}
  ],
  "wildcard": true,
  "llm": {"provider": "deepseek", "model": "deepseek-v4-flash", "degraded": false},
  "created_at": "2026-12-25T11:13:18+08:00"
}
```

- `links` 每簇最多 5 条，`relation` 取值：`原始`（代表条目）、`交叉印证`（同一事件的其他报道）、`反方`（LLM 判定报道簇内存在批评/质疑立场的报道，必须逐字来自抓取池）、`政策`（来自 `kind: policy` 的官方源）。
- 同一天重跑：按 `id` 合并覆盖，不重复堆积。

### 5.2 `data/entities.json`（实体账本）

```json
{
  "version": 1,
  "updated_at": "2026-12-25T11:13:18+08:00",
  "entities": {
    "OpenAI": {
      "name": "OpenAI",
      "aliases": [],
      "first_seen": "2026-12-25",
      "last_seen": "2026-12-25",
      "mention_count": 2,
      "history": [
        {
          "date": "2026-12-25",
          "signal_id": "c3ce1e1fb6adb",
          "headline": "OpenAI曝17个AI智能体自办婚礼…",
          "fact": "…",
          "url": "https://www.qbitai.com/...",
          "track": "A"
        }
      ]
    }
  }
}
```

- 每个实体保留最近 60 条历史；`mention_count = len(history)`。
- 写入前会检索每个实体**过去 30 天、今天之前**的最近一条历史，作为 `known_entities` 交给 LLM 生成 `🔗 线索追踪`；同日重跑按 `signal_id` 去重，**幂等**。
- 实体归一顺序：账本已有实体名 > `aliases.json` 规范名 > 新名字（清理后保留）。

### 5.3 `data/aliases.json`（别名映射，可手动编辑）

```json
{
  "version": 1,
  "updated_at": "2026-12-25T00:00:00+08:00",
  "aliases": {
    "OpenAI": ["openai", "open ai", "openai公司"],
    "具身智能": ["embodied ai", "embodied intelligence", "具身智能"],
    "AI4S": ["ai for science", "ai4s", "科学智能"]
  }
}
```

- 直接在 `aliases` 里给规范名追加别名即可让后续识别/归一化命中（英文别名按词边界匹配，避免 `meta` 命中 `metadata`）。
- 两个实体已经入库但被拆开时，运行 `python -m src.entities merge 旧名 规范名`：历史迁移去重、旧名写入别名映射，一次搞定。

### 5.4 `data/health/YYYY-MM-DD.json`（运行健康）

字段：`feeds_ok / feeds_total / items_fetched / items_after_window / clusters / items_selected / items_written / entities_total / llm{provider,model,degraded} / push{...} / site_build{...}`，以及每个源的 `ok / http_status / items_total / duration_ms / attempts / error`。

### 5.5 `data/weekly/YYYY-Www.json`（每周复盘 + 新源候选）

字段：`week / week_start / week_end / signal_count / days_covered / track_counts / wildcard_count / summary / highlights[] / top_entities[] / new_domain_candidates[]`。

- `new_domain_candidates`：本周报道簇链接中出现、但不在 `config/feeds.yaml` 配置源域名里的域名，按被引次数取 Top 5，带示例链接与日期。
- **系统不会自动添加任何源**；需要你人工确认后把对应 RSS 追加到 `config/feeds.yaml` 的 `feeds` 列表（Human-in-the-loop）。
- 有数据的所有 ISO 周都会在 `build_site` / `src.weekly` 时重新聚合，所以周日跑完流水线即得到完整周报。

---

## 六、三轨数据源清单（当前默认启用 18 个）

| 轨道 | 源 | 语言 | 类型 / 说明 |
|---|---|---|---|
| A 宏观共识 | 量子位、爱范儿 | 中文 | RSS |
| A 宏观共识 | TechCrunch AI、The Verge、Ars Technica、WIRED | 英文 | RSS |
| A 宏观共识 | 欧盟委员会新闻稿 | 英文 | RSS，`kind: policy` → 报道簇链接标 `[政策]` |
| B 早期信号 | Hacker News 热门（front page）、HN Show HN（≥30 分） | 英文 | Hacker News Algolia API（JSON），摘要带分数/评论数 |
| B 早期信号 | Y Combinator Blog、Sequoia Capital、Product Hunt | 英文 | RSS |
| C 奇点探索 | arXiv AI / 机器人（cs.AI / cs.RO / cs.LG） | 英文 | arXiv Atom API |
| C 奇点探索 | Nature、Science News、MIT Technology Review、IEEE Spectrum、Space.com | 英文 | RSS |

- 另有可选源（默认关闭/注释）：GitHub Trending（第三方 RSS，条目只有 owner/repo、无日期与摘要）、3 个 YouTube 官方频道 RSS（OpenAI / Google DeepMind / Two Minute Papers；本机网络无法直连 YouTube，频道 ID 未能在本机验证，在 Actions 上可取消注释试跑）。
- **没有接入 Instagram / X / TikTok 等社交平台**：它们不提供开放的 RSS/新闻 API，抓取需要登录态或逆向，属于总蓝图明确拒绝的脆弱爬虫；这些平台的内容通常先被 HN / The Verge / TechCrunch 等媒体转述或经官方新闻稿发布，再由本系统抓取。
- **关于「Gemini 没有扒吗」**：Gemini 只是备用摘要模型（仅在 DeepSeek 失败时对已抓到的文字做总结），不是搜索引擎或爬虫，没有联网浏览能力；所有内容都来自 `config/feeds.yaml` 配置的数据源。想让某类内容出现，在 `feeds.yaml` 里加对应源即可。
- 选择配额：`max_items_for_llm: 15`（三轨配额 A 40% / B 30% / C 30%），`per_source_cap: 2` 单源上限；arXiv、HN 这类高产源不会淹没其他来源。
- 新增/删除源只改 `config/feeds.yaml`：`type: rss`（默认，RSS/Atom）或 `type: hn`（Hacker News Algolia JSON）；`kind: policy` 表示政策源；`enabled: false` 可临时停用。

### 探索雷达（自迭代升级，`src/radar.py`）

目标：看到新领域会「记住」，下一轮自动去留意并纳入，逐步拓宽知识面，无需人工改配置。

1. **领域标注**：LLM 在每条信号的 `fields` 里输出 1–3 个知识领域标签，并优先使用 `focus_areas`（`config/feeds.yaml` 共 22 个已跟踪领域）里的写法；确实不属于任何一项才写新领域名。
2. **雷达账本**：`data/radar.json` 按领域累计提及次数、首末时间与例子；命中 `focus_areas` 或 `data/domain_keywords.json`（含中英关键词映射与别名）的记为 `tracked`，未命中的记为 `candidate`。
3. **自动加入探索源**：每次运行后 `expand_radar()` 把达到阈值（`auto_expand.min_mentions`，默认 1 次；回看 14 天）的候选新领域自动生成探索源，写入 `config/auto_feeds.yaml`（下一轮抓取生效）：
   - `探索·<领域>·Google News`（B 轨，Google News RSS 主题搜索；GitHub Actions 美国节点实测可用）
   - 有英文关键词映射（或本身是英文领域名）时，追加 `探索·<领域>·arXiv`（C 轨）与 `探索·<领域>·Hacker News`（B 轨）
   - 同时活跃主题上限 `max_active: 6`；每个主题存活 `ttl_days: 14` 天后自动移除探索源（状态 `expired`）；若活跃主题的探索源缺失会自动补回（自愈）
4. **可审计、可干预**：所有自动动作写入 `data/radar_log.jsonl`；静态站「每周复盘 → 探索雷达（自迭代）」展示活跃探索主题、探索源和新领域候选；在 `config/feeds.yaml` 的 `auto_expand` 可关闭或调参；也可把某条自动源手动挪到 `feeds.yaml` 成为正式源。
5. **当前实测**：首次运行 LLM 识别出 `古生物学`、`演化生物学`、`科学传播` 三个 focus 外领域 → 自动生成 3 个 Google News 探索源；GitHub Actions 第二次运行又自动加入 `智能制造`、`神经科学`、`科普与纪录片`（活跃达到 6 个上限），21 个源全部抓取成功（含 3 个自动探索源）。

### 站内精读（原文编译，`src/deepread.py`）

解决「微信里打不开国外原文、开梯子又影响微信」的痛点：

1. 每次运行在 GitHub Actions 海外节点抓取 **Top 5 最重要信号**的原文网页，抽取正文（`<article>`/`<main>` 段落优先，失败/付费墙/反爬自动跳过，返回空字符串，不影响主流程）。
2. 交给 LLM 编译成 250–450 字中文「站内精读」（背景 / 关键事实与数据 / 各方观点或影响 / 结论或待观察点），写入记录的 `deep_read` 字段。
3. 静态站阅读抽屉在「核心事实」前展示「站内精读 · FULL STORY」，**微信内直接读完原文要点，无需跳转外网**；原文链接仍保留在下方（标注「外网原文需梯子」）。
4. 配置：`config/feeds.yaml` 的 `deep_read: {enabled, top_n: 5, max_chars: 2600, fetch_timeout: 15}`；抓取失败（付费墙/反爬）或 LLM 失败都只跳过本轮精读，不阻断日报、推送与部署。

## 七、手机阅读：微信推送 + PWA（关于「要不要做 APK」）

**微信限制的诚实说明**：
- 微信不能把任意长文/富文本直接塞进公众号消息气泡；Server酱 / PushPlus 的形式都是「微信里一条通知（标题 + 摘要）→ 点开进入微信内置网页查看完整 Markdown 正文」。聊天列表只显示简短标题是微信平台限制，换 Key 也绕不过。
- 点开之后的体验本阶段已优化：
  1. **推送正文是一份完整日报，不只是 Top 3**：Top 3 + 奇点信号之后，按「宏观共识 / 早期信号 / 奇点探索」三轨列出**当日全部信号**（标题、核心事实、趋势解读、概念卡），在 Server酱 / PushPlus 的详情页里就能把一期日报读完；每条标题都带深链 `https://<你的 Pages>/#today/YYYY-MM-DD/<signalId>`，点标题 → 直达手机情报台并自动滚动、高亮到该条信号卡片（已验证深链定位：卡片顶部贴近导航栏，蓝框高亮）；
  2. **静态站是响应式 + PWA**（`manifest.webmanifest` + `sw.js` + 图标）：手机浏览器打开 `https://<你的 Pages>/` 后选「添加到主屏幕」，桌面会出现图标，点开全屏像 App 一样运行，读过的数据离线也能翻看（Service Worker 网络优先、失败回退缓存）；
  3. **不需要开发 APK**：PWA 已覆盖「主屏图标 + 全屏 + 离线 + 数据实时更新」，无需签名、分发和审核。如果以后一定要上架 Android，可用 TWA / Capacitor 把同一个 Pages 站点打包成 APK，不需要重写。
  4. 微信里仍然有一步「点开消息 → 再点标题」；如果希望微信里直接看全文，只能改用企业微信机器人等渠道，但富文本同样受限。

## 八、GitHub Actions / GitHub Pages 部署手册（保姆级）

1. **仓库**：本目录为独立 Git 仓库，`origin = https://github.com/waowaowa/Frontiers-of-Technology.git`，分支 `main`。`.env`、`dist/`、`__pycache__` 已被 `.gitignore` 忽略，**密钥不会进仓库**。
2. **配置 Secrets**（仓库 → Settings → Secrets and variables → Actions → New repository secret）：
   | Secret | 说明 |
   |---|---|
   | `DEEPSEEK_API_KEY` | DeepSeek Key（官网或中转站） |
   | `DEEPSEEK_BASE_URL` | 官网 `https://api.deepseek.com` 或中转站 `https://<中转>/v1` |
   | `DEEPSEEK_MODEL` | 如 `deepseek-v4-flash` / `deepseek-chat` |
   | `GEMINI_API_KEY` | 备用 LLM Key（可留空但建议配置） |
   | `GEMINI_MODEL` | 如 `gemini-3.5-flash-lite` |
   | `SERVERCHAN_SENDKEY` | 或 `PUSHPLUS_TOKEN`（二选一/都填） |
   | `PUSHPLUS_TOKEN` | PushPlus Token（可选） |
3. **配置 Variables**（可选）：`SITE_URL = https://waowaowa.github.io/Frontiers-of-Technology/`；不配时工作流会自动推导。
4. **开启 Pages**：Settings → Pages → Build and deployment → Source 选 **GitHub Actions**（工作流里的 `configure-pages` 已尝试自动启用；若提示无权限手动选一次即可）。
5. **工作流行为**（`.github/workflows/daily_brief.yml`）：
   - 定时 `cron: "0 1 * * *"`（UTC 01:00 = 北京时间 09:00；GitHub 定时可能有数分钟延迟，属平台特性）；也支持 Actions 页面 **Run workflow** 手动触发；
   - 运行 `python -m src.main`，失败自动重试最多 3 次（间隔 30 秒）；
   - 成功后把 `data/` 与 `config/auto_feeds.yaml`（探索雷达自动维护的探索源）的变化提交回 `main`（`chore(data): daily brief YYYY-MM-DD`）；
   - 上传 `dist/` 并用 `actions/deploy-pages` 部署到 `https://waowaowa.github.io/Frontiers-of-Technology/`；
   - 周报每次运行按现有数据重算当周，周日跑完即完整周报，无需额外任务。
6. **本地首次验证**：`python -m src.main --no-push` → `python -m src.site serve --port 8765` → 打开 `http://127.0.0.1:8765/`。
7. **失败排查**：Actions 日志；`data/health/YYYY-MM-DD.json` 与静态站「系统健康」页给出每源 `http_status / error / 连续失败天数`。仓库公开不影响 Secrets 安全（加密存储，日志不回显）。

## 九、实现要点（含第二阶段 / 第三阶段新增）

- **事件聚类（两级）**：
  1. 确定性聚类（`src/cluster.py`）：同 URL、标题归一后相同/包含、字符相似度 ≥0.72，或英文实词+中文二字组 Jaccard ≥0.55 且共享 ≥3 个 token 时合并；同一事件多源报道会获得共振加分（每个额外成员 +0.08，封顶 4 个成员）。
  2. LLM 辅助聚类（`src/llm.py: group_events`）：把确定性聚类后的候选标题/摘要/来源交给 LLM，合并**跨语言/跨角度**报道同一事件的候选（例如中文快讯 + 英文评论）；任何失败（无 Key、超时、校验失败）都自动回退到确定性聚类，绝不阻断主流程。
- **严控幻觉**：
  - LLM 只拿到标题 + ≤400 字合并摘要 + 报道簇链接（URL/来源/标题）；返回的 `id` 必须来自候选列表，未知/重复 id 判失败重试。
  - `links` 一律取自本地抓取结果；`opposing_urls` 只接受报道簇里真实存在的 URL，否则忽略。
  - 没有 `[反方]` 链接时，`risk` 强制以 `[模型推断，未验证]` 开头（模型漏写时代码自动补上）；有 `[反方]` 链接时才允许不标注。
  - `trend` 只有在该候选确实带入了实体账本历史（`known_entities`）时才保留，否则强制清空；保留时强制以 `🔗 线索追踪：` 开头。
  - `entities` 经别名表归一并限制每条信号最多 5 个；`concept` 仅对硬核术语输出。
- **JSON Schema + 重试 + 降级**：摘要与聚类输出均由 `jsonschema` 严格校验；每个提供方最多 2 次（第二次把校验错误反馈给模型）；DeepSeek 鉴权失败直接切 Gemini；全部失败降级为“标题 + 原文摘要”，流水线不中断。
- **抓取容错**：每源超时 20s、重试 2 次；本机网络重置 Python TLS 握手时自动改用 `curl` 兜底（Windows 自动 `--ssl-no-revoke`）。
- **静态站**：纯 HTML/CSS/JS，无外部依赖；`dist/` 每次全量重建，`data/` 下每日/周报/实体/健康 JSON 复制到 `dist/data/`，`templates/index.html` 注入构建时间；已生成 `.nojekyll`，可直接作为 GitHub Pages 源。
- **三轨配额与单源上限（第三阶段）**：`select_clusters()` 先按 `track_quota`（A 40% / B 30% / C 30%）为每轨挑候选，再按 `per_source_cap: 2` 限制单源，名额不足时从全局高分池补齐；LLM 辅助聚类在候选池（limit+6）上做，合并后按同一规则重选 final 15 个。这样 arXiv、HN 等高产源不会挤掉其他来源。
- **Hacker News API（第三阶段）**：`fetch.py` 支持 `type: hn`，直接调用 Algolia HN Search API（front page / Show HN + points 过滤），把分数、评论数、作者拼进摘要，供 LLM 判断社区热度；仍走同一套单源隔离、重试与 curl 兜底。
- **PWA 与深链（第三阶段）**：静态站输出 `manifest.webmanifest`、`sw.js`（缓存版本号随构建注入）、192/512 图标；`index.html` 注册 SW；前端解析 `#today/YYYY-MM-DD/<signalId>` 深链并滚动高亮对应卡片；推送 Top 3 与奇点信号标题都链接到对应深链（配置 `SITE_URL` 后生效）。

---

## 十、静态站 4 个标签页

> 界面已改为 **HORIZON INTEL 单色宇宙风**：固定全屏背景图 `templates/assets/bg.jpg`（用户提供的黑洞图，随滚动渐进模糊）、玻璃拟态卡片、右侧阅读抽屉、实体账本时间线、每周复盘 + 新源审批 + 探索雷达、系统健康、全局搜索（按 `/` 呼出）；顶部锚点分区。推送深链 `#today/YYYY-MM-DD/<信号id>` 会直接打开对应信号的阅读抽屉。

| 标签页 | 数据来源 | 功能 |
|---|---|---|
| **今日速览** | `data/index.json` + `data/daily/YYYY-MM-DD.json` | 日期切换；按「宏观共识 / 早期信号 / 奇点探索」三轨分栏；信号卡含 核心事实 / 价值与趋势 / 反方风险 / 🔗 线索追踪 / 概念卡 / 实体标签 / 报道簇（`[原始]` `[交叉印证]` `[政策]` `[反方]`） |
| **实体时间线** | `data/entities.json` | 前端即时搜索（实体名 + 别名），点击任意公司/技术/政策实体，查看跨天演变时间线（日期 / 轨道 / 标题 / 事实 / 原文链接） |
| **每周复盘与新源候选** | `data/weekly/index.json` + `data/weekly/YYYY-Www.json` | 周切换；三轨分布、高频实体、本周亮点信号、Top 5 待审批新源域名（系统只列出、不自动添加） |
| **系统健康状态** | `data/health.json`（由 `data/health/*.json` 汇总） | 各源今日状态、近 7 天成功率、连续失败天数与每日状态点；连续 3 天及以上失败标红告警并置顶提示；最近运行记录（抓取→聚类→入选→写入→LLM→推送） |

本地预览：`python -m src.site serve --port 8765`，浏览器打开 `http://127.0.0.1:8765/`。页面支持浅色/深色主题、手机自适应；`#today` / `#entities` / `#weekly` / `#health` 可直接定位标签页（便于后续微信推送带锚点链接）。

---

## 十一、常见问题

| 现象 | 原因与处理 |
|---|---|
| `python` 提示“未找到”或跳转 Microsoft Store | 系统未安装 Python 或未加入 PATH，去 python.org 安装 3.12 并勾选 *Add to PATH*（或新开终端让 PATH 生效） |
| `ModuleNotFoundError: No module named 'src'` | 没有在项目根目录执行；先 `cd` 到包含 `src/` 的目录再运行 |
| 日志出现 `LLM 不可用，降级为标题速览` | 未配置 Key、Key 无效/余额不足，或模型名不可用；看前面 `LLM 调用/校验失败` 的报错。流水线仍会产出标题速览并照常更新账本/静态站 |
| 日志出现 `LLM 辅助聚类不可用` / `LLM 辅助聚类异常` | 聚类增强步骤失败，沿用确定性聚类结果，不影响主流程；检查 LLM 配置即可 |
| 某个源一直 `[FAIL]` | 已自动重试并隔离；检查该源 URL 是否仍有效，再在 `feeds.yaml` 中替换或设 `enabled: false`。连续 3 天失败会在静态站健康页标红 |
| 日志出现 `改用 curl 兜底` | 正常现象：本机网络对 Python TLS 握手不友好，已自动改用系统 curl 抓取；成功时无影响 |
| PushPlus 返回 `code 903 无效的用户token` | `PUSHPLUS_TOKEN` 填错或过期，重新扫码复制 |
| Server酱返回 400 | `SERVERCHAN_SENDKEY` 无效或未关注/绑定该 Server酱 通道 |
| 想重跑当天而不产生重复数据 | 同一天重跑会按条目 `id` 合并覆盖 `data/YYYY-MM-DD.jsonl`；实体账本同日重跑按 `signal_id` 去重，均**幂等** |
| 实体被拆成两个（如 `OpenAI` 与 `openai`） | `python -m src.entities merge 旧名 规范名`，或手动把别名写进 `data/aliases.json` |
| 无数据时打开静态站 | 页面显示空态提示；先 `python -m src.main` 生成一期数据，再 `python -m src.site build` |
| `data/weekly/` 里暂无新源候选 | 正常：只有报道簇链接里出现未配置的域名才会列出；可在 `data/weekly/YYYY-Www.json` 的 `new_domain_candidates` 查看 |
| 微信推送里只有标题、看不到全文 | 微信限制：Server酱/PushPlus 是「通知 + 点开进入内置网页」；点开消息后正文里有各条深链和「打开手机情报台」按钮。若要常驻，用手机浏览器打开 Pages 地址并「添加到主屏幕」（PWA） |
| 点推送里的标题没有跳转 | 确认 `.env` / 仓库变量里的 `SITE_URL` 已填为 `https://waowaowa.github.io/Frontiers-of-Technology/`，且 Pages 已成功部署一次 |
| 手机怎么像 App 一样用 | Android Chrome / Edge：打开 Pages 地址 → 菜单 →「添加到主屏幕 / 安装应用」；iPhone Safari：分享 →「添加到主屏幕」 |
| 工作流没出现 / 不能手动触发 | workflow 文件必须在默认分支 `main` 上；推到 main 后在 Actions 页可见 |
| Actions 推送被拒绝（workflow 权限） | 若用本机 `gh` 推送且缺 `workflow` scope，执行 `gh auth refresh -h github.com -s workflow` 后重推；GitHub Actions 内部的 `GITHUB_TOKEN` 有 `contents: write` 权限可正常回写 `data/` |
| Pages 404 | Settings → Pages → Source 必须是 **GitHub Actions**，并成功跑过一次 Deploy 步骤（首次部署需 1-2 分钟生效） |
| 周报里的新源候选出现 `calif.io` 等非媒体域名 | 来自 HN 帖子的外链文章域名；属于「本周被引用的新域名」，由你人工决定是否加入 `feeds.yaml`，系统不会自动添加 |

---

## 十二、后续可选项

1. **周报 LLM 复盘**：在确定性统计之上增加 LLM 趋势总结（仍坚持引用链接与 `[模型推断，未验证]` 规则）。
2. **YouTube 官方频道 RSS**：本机网络无法直连 YouTube，频道 ID 未实测；在 Actions 上取消 `feeds.yaml` 末尾注释试跑，确认 `channel_id` 可用后保留。
3. **更多政策源**：白宫 RSS 当前为空、未找到稳定的国内部委 RSS，所以目前只有欧盟委员会源；找到稳定地址后按 `kind: policy` 加入即可。
4. **周报推送**：可在周日把周报链接一并放进微信推送（目前只推日报）。
5. **Android 原生 App**：如后续确实需要，用 TWA / Capacitor 包当前 Pages 站点即可。
