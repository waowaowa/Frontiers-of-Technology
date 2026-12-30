<div align="center">

# HORIZON INTEL · 前沿科技情报台

**每天北京时间 9 点，自动把全球前沿科技动态编译成一张手机可读的「情报台」：三轨抓取 → 事件聚类 → 实体账本 → LLM 摘要 → 原文精读 → 微信日报 → GitHub Pages。**

[![Daily Tech Brief](https://github.com/waowaowa/Frontiers-of-Technology/actions/workflows/daily_brief.yml/badge.svg)](https://github.com/waowaowa/Frontiers-of-Technology/actions/workflows/daily_brief.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)
[![No Server](https://img.shields.io/badge/backend-GitHub%20Actions%20%2B%20Pages-black.svg)](https://github.com/waowaowa/Frontiers-of-Technology/actions)

[在线示例](https://waowaowa.github.io/Frontiers-of-Technology/) · [部署手册](docs/DEPLOYMENT.md) · [架构与数据格式](docs/ARCHITECTURE.md) · [参与贡献](CONTRIBUTING.md)

</div>

![HORIZON INTEL 首页](docs/screenshots/hero.jpg)

> 个人可维护、零服务器、低维护成本的全球前沿科技与跨界情报自动化系统。
> 你可以直接 Fork / Use this template，把它部署成你自己的每日情报台并推送到你的微信。

---

## 为什么做这个

现在获取信息的方式越来越多，但真正能安静看完的东西好像越来越少。打开手机，推送和热搜一个接一个，观点和情绪常常跑在事实前面，刷了半天，也很难说清自己到底记住了什么。

我关心的内容其实很广。除了科技，商业、政策、科学上的新发现，甚至某个冷门行业里的小变化，都能让我停下来看一看。只是人的精力有限，想主动去找，常常找着找着就被信息流带走了。

所以做了 HORIZON INTEL：信源由我自己挑选，每天早上自动抓取、去重，把同一件事的报道归到一起，再用模型整理出要点，按三个方向分好推给我。在微信里点开就能看完，想细看再去网站上翻。碰到还没覆盖的新领域，它会记下来，下一轮主动去找。

它不猜我喜欢什么，也不替我决定该关心什么，只是帮我挡掉噪音，留下真正值得看的内容。如果你也用得上，可以直接拿去。

---

## ✨ 特性

| 能力 | 说明 |
|---|---|
| 🛰 **三轨分层数据源** | A 宏观共识（TechCrunch / The Verge / Ars Technica / WIRED / 量子位 / 爱范儿 / 欧盟新闻稿）+ B 早期信号（Hacker News API / Show HN / YC / Sequoia / Product Hunt）+ C 奇点探索（arXiv / Nature / Science / MIT TR / IEEE Spectrum / Space.com），默认启用 18 个源，全部为公开 RSS/API，无脆弱爬虫 |
| 🧩 **事件聚类** | 确定性标题相似度先用，再由 LLM 跨语言/跨角度合并同一事件；报道簇带 `[原始]` `[交叉印证]` `[反方]` `[政策]` 标签；多源共振加分；三轨配额 + 单源上限防止单一来源刷屏 |
| 🧬 **轻量实体账本** | `data/entities.json` + `data/aliases.json`（JSONL 思路，无数据库），LLM 抽规范实体、30 天历史对照生成 `🔗 线索追踪：相比 X 月 X 日…`；`python -m src.entities merge` 可手动合并实体 |
| 📝 **JSON Schema 严控 LLM** | 兼容 OpenAI 格式的 DeepSeek 主 / Gemini 备双通道；所有输出经 `jsonschema` 校验，失败自动重试并把错误反馈给模型；全部失败降级为标题速览；没有抓取池内反方链接时 `risk` 强制标注 `[模型推断，未验证]` |
| 📖 **站内精读（原文编译）** | GitHub Actions 海外节点抓取 Top 15 信号原文 → LLM 编译 250–450 字中文精读；抓不到正文（付费墙/反爬/Google News 跳转）自动解析真实链接，仍失败则生成「基于标题与 RSS 摘要」的受限速读兜底；微信里不用跳外网 |
| 🧭 **探索雷达（自迭代）** | LLM 为每条信号标注知识领域；未在 `focus_areas` 的新领域自动生成探索源（Google News 主题搜索 + 可选 arXiv / HN 搜索），14 天 TTL、活跃上限 6 个、自动清理与自愈，逐步拓宽信息面 |
| 📊 **每周复盘 + 新源审批** | 三轨分布、高频实体、本周亮点、Top 5 待审批新源域名（Human-in-the-loop，系统不自动加正式源） |
| 🩺 **健康日志（内部）** | 各源抓取状态、近 7 天成功率、连续失败天数与运行摘要都写入 `data/health/YYYY-MM-DD.json`，供维护者排查；公开页面不展示 |
| 📂 **折叠收纳** | 实体胶囊、当日更多信号、实体时间线、新领域候选都可能随时间变长，均默认折叠成小三角按钮（▼ 展开 / ▲ 收起），也可以直接搜索 |
| 📱 **HORIZON INTEL 界面** | 单色宇宙风、玻璃拟态卡片、阅读抽屉、实体时间线、全局搜索（`/`）、按信号深链定位、PWA「添加到主屏幕」+ 离线缓存；纯 HTML/CSS/JS，无外部 CDN |
| 📲 **微信推送** | Server酱 Turbo / PushPlus：通知里是 Top 3 + 奇点信号，点开是**完整日报**（三轨全部 15 条 + 每条标题深链直达站内对应信号）；原文链接带网址 + 复制按钮 |
| ⚙️ **自动化** | GitHub Actions 每天北京时间 09:00 起错峰触发（多条 cron + 当日幂等守卫，免费），失败自动重试 3 次；自动回写 `data/` 与 `config/auto_feeds.yaml`；自动部署 GitHub Pages。**零服务器、零数据库、零费用**（public 仓库） |

---

## 📸 界面预览

| 今日速览 | 阅读抽屉 |
|---|---|
| ![今日速览](docs/screenshots/daily-brief.jpg) | ![阅读抽屉](docs/screenshots/reading-drawer.jpg) |

| 手机首页（PWA） | 手机阅读抽屉 |
|---|---|
| <img src="docs/screenshots/mobile.jpg" width="280" /> | <img src="docs/screenshots/mobile-drawer.jpg" width="280" /> |

---

---

## 🚀 快速开始（本地 3 分钟）

需要 Python 3.11+（Windows / macOS / Linux 均可）。

```bash
git clone https://github.com/waowaowa/Frontiers-of-Technology.git
cd Frontiers-of-Technology

python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env     # Windows: copy .env.example .env
# 编辑 .env 至少填一个 LLM Key（DeepSeek 或 Gemini）；推送 Token 可先留空

python -m src.main --dry-run          # ① 冒烟：只抓取 + 确定性聚类 + 打印候选（不花 Token）
python -m src.main --no-push          # ② 完整流水线 + 生成静态站，但不发微信
python -m src.site serve --port 8765  # ③ 本地预览：http://127.0.0.1:8765/
python -m src.main                    # ④ 完整运行（含微信推送）
```

> 一个 Key 都不填也能跑：LLM 自动降级为标题速览，推送自动跳过，实体账本 / 雷达 / 静态站仍会生成。

---

## ☁️ 一键部署到自己的 GitHub + 微信

> 全程免费（public 仓库的 GitHub Actions 与 Pages 不收费），不需要服务器。

### 你需要准备

| 东西 | 怎么拿 | 是否必须 |
|---|---|---|
| GitHub 账号 | 已登录 `gh` CLI：`gh auth login`（浏览器授权，脚本不会要你的 GitHub 密码） | ✅ |
| DeepSeek API Key | [platform.deepseek.com](https://platform.deepseek.com/api_keys)（或任意 OpenAI 兼容中转站） | 建议（主模型） |
| Gemini API Key | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) | 可选（备用模型） |
| Server酱 SendKey | [sct.ftqq.com](https://sct.ftqq.com) 微信扫码 → 复制 SendKey | 推送二选一 |
| PushPlus Token | [pushplus.plus](https://www.pushplus.plus) 微信扫码 → 复制 Token | 推送二选一 |

### 三步走

```bash
# 1) Fork 或用 Use this template 创建你自己的仓库，然后 clone 到本地
git clone https://github.com/<你的用户名>/Frontiers-of-Technology.git
cd Frontiers-of-Technology

# 2) 安装 GitHub CLI 并登录（只需一次；浏览器/设备码授权）
gh auth login

# 3) 运行一键部署向导：按提示粘贴上面的 Key / SendKey 即可
python scripts/setup.py
```

`scripts/setup.py` 会自动完成：

1. 检查 Python / git / `gh` 登录状态，识别或询问目标仓库 `owner/repo`；
2. 引导你输入 DeepSeek / Gemini Key 与 Server酱 / PushPlus Token（**敏感输入不回显**）；
3. 写入本地 `.env`（已加入 `.gitignore`，不会被提交）；
4. 通过 `gh secret set` 写入仓库 Secrets（通过 stdin，不进入命令行参数/日志）与 `SITE_URL` 变量；
5. 自动开启 GitHub Pages（GitHub Actions 模式；权限不足时提示手动开启）；
6. `git push` 并触发第一次 `daily_brief.yml`（`force=true`）——完成后你的微信会收到第一份日报，站点部署到：
   `https://<你的用户名>.github.io/<仓库名>/`

常用参数：`--repo owner/repo` 指定仓库、`--skip-push` 只配 Secrets 不推送、`--no-run` 不触发首次运行、`--non-interactive` 不提问直接使用 `.env`/环境变量里的值（适合自动化/复跑）。

> **不想用脚本 / 想了解每一步细节？** 看 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) 的手动部署章节（Secrets 清单、Pages 设置、cron 与幂等守卫、排障）。

### 换到你自己的微信

推送通过 Server酱 / PushPlus 完成，是**每个使用者自己的账号**：你在上一步填入自己的 SendKey/Token，消息就发到你的微信，与其他使用者互不影响。

### 主从隔离：谁该收到微信推送（调试不打扰别人）

- 定时任务是否推送由**仓库变量 `PUSH_ENABLED`** 控制：只有 `PUSH_ENABLED=true` 才会在每天的定时任务里发微信（手动调试默认不发）。
  - 本仓库（维护者主控制器）已开启 `PUSH_ENABLED=true`，每天定时收到自己的日报；
  - 别人 Fork 后默认不会收到任何推送；`scripts/setup.py` 在填了他们自己的 Server酱 / PushPlus Token 后，会自动为**他们自己的仓库**设置 `PUSH_ENABLED=true`，之后只推给**他们自己的微信**（用他们自己的 Token）；
  - 上游仓库的更新不会触发别人 fork 里的工作流（本工作流只有 `schedule` 与 `workflow_dispatch`，没有 `push` 触发；fork 也不会继承原作者的 Secrets）。
- **手动调试不推送**：在 Actions 页面 Run workflow 或 `gh workflow run daily_brief.yml -f force=true` 默认是「调试模式」——照常抓取、生成数据、提交并部署页面，但**不发微信**；要测试推送时再显式加 `-f push=true`（页面勾选 push）。
- **幂等守卫不会吞掉当天的推送**：定时任务只有在「今日数据已生成 **且** 今日微信已推送成功（`data/health/今日.json` 的 `push` 为 ok）」时才跳过。白天跑过不发微信的调试运行后，后续定时 tick 仍会自动补齐当天的微信日报。

---

## ⚙️ 配置说明

全部配置在 `config/feeds.yaml`（人工维护）与 `config/auto_feeds.yaml`（探索雷达自动维护，勿手改也行）。

```yaml
settings:
  window_hours: 24          # 只看过去 24 小时
  summary_chars: 200        # LLM 摘要截断
  max_items_for_llm: 15     # 每日入选信号数
  top_n: 3                  # 微信标题里的 Top N
  track_quota: {A: 0.4, B: 0.3, C: 0.3}   # 三轨配额
  per_source_cap: 2         # 单源最多入选
  focus_areas: [人工智能, 大模型, 具身智能, ...]   # 已跟踪知识领域
  auto_expand: {enabled: true, max_active: 6, ttl_days: 14, min_mentions: 1, ...}
  deep_read: {enabled: true, top_n: 15, max_chars: 2600, fetch_timeout: 15, batch_size: 5}
```

### 环境变量（`.env` / GitHub Secrets）

| 变量 | 说明 |
|---|---|
| `DEEPSEEK_API_KEY` | 主 LLM Key（官网或 OpenAI 兼容中转站） |
| `DEEPSEEK_BASE_URL` | 默认 `https://api.deepseek.com`；中转站填其 `/v1` 地址 |
| `DEEPSEEK_MODEL` | 官网 `deepseek-chat` / `deepseek-flash`；中转站按其支持的模型名 |
| `GEMINI_API_KEY` | 备用 LLM Key（DeepSeek 失败时自动切换） |
| `GEMINI_MODEL` | 默认 `gemini-3.5-flash-lite` |
| `SERVERCHAN_SENDKEY` | Server酱 Turbo SendKey（与 PushPlus 二选一/都填） |
| `PUSHPLUS_TOKEN` | PushPlus Token |
| `SITE_URL` | 站点地址，推送里的深链与「打开手机情报台」用到；`setup.py` 自动写入仓库变量 |

### 增删数据源

在 `config/feeds.yaml` 的 `feeds:` 追加/修改一项即可，无需改代码：

```yaml
- id: my_feed
  name: 我的源
  url: https://example.com/feed.xml
  track: A            # A 宏观共识 / B 早期信号 / C 奇点探索
  lang: zh            # zh / en
  weight: 1.0         # 源权重
  kind: media         # media | policy（policy 源在报道簇里标 [政策]）
  type: rss           # rss | hn（Hacker News Algolia API JSON）
  enabled: true
```

---

## 📱 手机阅读

- **微信推送**：聊天列表只显示标题（微信平台限制）；**点开消息**是完整日报：Top 3 + 奇点信号 + 三轨全部信号（事实/趋势/概念卡）+ 每条标题深链。
- **站内精读**：Top 15 每条都做原文精读（完整正文编译或受限速读兜底），**微信内直接读，不需要跳外网/梯子**。
- **深链**：`https://<站点>/#today/YYYY-MM-DD/<signalId>` 会直接打开该信号的阅读抽屉并高亮。
- **原文入口**：抽屉底部列出报道簇标题，并展示**完整网址 + 「复制链接」按钮**；想核对原文时复制后到系统浏览器（开梯子或分应用代理）打开即可。外网打不开不影响站内阅读。
- **PWA**：手机浏览器打开站点 →「添加到主屏幕 / 安装应用」→ 桌面图标、全屏启动、离线翻看已读数据。

---

## 🧠 自我迭代：探索雷达

1. LLM 为每条信号输出 `fields`（1–3 个知识领域标签，优先用 `focus_areas` 的写法）；
2. `data/radar.json` 累计每个领域的提及次数与例子；不在 `focus_areas`（及 `data/domain_keywords.json` 别名）里的记为 `candidate`；
3. 达到阈值（默认 1 次、回看 14 天）的新领域自动生成探索源，写入 `config/auto_feeds.yaml`，下一轮抓取生效：
   - `探索·<领域>·Google News`（B 轨）
   - 存在英文关键词映射（或本身是英文领域名）时追加 `探索·<领域>·arXiv`（C 轨）与 `探索·<领域>·Hacker News`（B 轨）
4. 上限 `max_active: 6`、存活 `ttl_days: 14` 天，到期自动清理；缺失的探索源自动补回（自愈）；所有动作记入 `data/radar_log.jsonl`，周报里可视化。

---

## 🗂 项目结构

```text
.
├── config/
│   ├── feeds.yaml              # 人工维护的数据源 + 配额 + 雷达/精读参数
│   └── auto_feeds.yaml         # 探索雷达自动维护的探索源
├── data/
│   ├── YYYY-MM-DD.jsonl        # 按日分的信号账本（事件簇 + deep_read + fields + trend…）
│   ├── entities.json           # 实体账本（提及次数 / 首末时间 / 历史）
│   ├── aliases.json            # 实体别名映射
│   ├── domain_keywords.json    # 领域中英关键词 + 别名（探索雷达）
│   ├── radar.json / radar_log.jsonl
│   ├── health/YYYY-MM-DD.json  # 每源抓取健康 + 运行摘要
│   └── weekly/                 # 周报索引与周报
├── src/
│   ├── main.py                 # CLI：python -m src.main [--dry-run|--no-push]
│   ├── config.py / fetch.py    # 配置、RSS/HN 抓取（重试、curl 兜底）
│   ├── cluster.py / dedupe.py  # 事件聚类与相似度
│   ├── entities.py             # 实体账本 + merge CLI
│   ├── llm.py                  # 聚类/摘要/精读（JSON Schema + 重试 + 降级）
│   ├── deepread.py             # 原文抓取 + Google News 解析 + 正文抽取
│   ├── radar.py                # 探索雷达（自迭代）
│   ├── weekly.py               # 周报 + 新源候选
│   ├── push.py                 # Server酱 / PushPlus
│   ├── site.py                 # 静态站生成 + 本地预览
│   └── pipeline.py             # 编排
├── templates/                  # HORIZON INTEL 静态站模板（HTML/CSS/JS/背景图/图标）
├── scripts/setup.py            # 一键部署向导
├── docs/                       # 部署手册 / 架构 / 截图
├── .github/workflows/daily_brief.yml  # 免费错峰 cron + 幂等守卫 + 回写 + Pages 部署
├── requirements.txt
├── CONTRIBUTING.md / SECURITY.md / LICENSE
```

---

## 📚 文档

- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) — 部署手册（脚本 / 手动、Secrets、Pages、微信推送、cron 与幂等守卫、排障）
- [docs/EXTERNAL_CRON.md](docs/EXTERNAL_CRON.md) — 严格 9:00 准点触发（Cloudflare Worker / cron-job.org 免费方案）
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — 流水线、模块职责、数据 Schema、扩展指南（面向开发者与二次开发，普通使用者可忽略）
- [CONTRIBUTING.md](CONTRIBUTING.md) — 参与贡献
- [SECURITY.md](SECURITY.md) — 安全策略

## 🗺 Roadmap

- [ ] 更多可切换的渲染主题（在现有 HORIZON INTEL 之外）
- [ ] Google News 新格式跳转链接解析的更多兜底策略
- [ ] 周报 LLM 叙事复盘（在确定性统计之上）
- [ ] 每周日把周报链接加入微信推送
- [ ] 更多语言（英文界面）

## 🤝 Contributing

欢迎 Issue / PR！上手的第一个贡献通常是**给 `config/feeds.yaml` 加一个好源**，或**在 `data/domain_keywords.json` 补充领域关键词**。详见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## ⚠️ 免责声明

- 本项目仅抓取公开 RSS / API / 公开网页的标题、摘要与链接，并生成摘要与编译稿供个人学习研究；**原始内容版权归原发布方所有**。请遵守目标站点条款与当地法律法规。
- LLM 输出可能存在错误或偏差；没有抓取池内反方链接时，风险判断会被强制标注 `[模型推断，未验证]`，请以原始报道为准。
- 请在合规前提下配置自己的 API Key 与推送渠道；不要将本项目用于绕过任何网站访问限制或大规模抓取。
