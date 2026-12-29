# 部署手册 / Deployment Guide

两种方式任选其一：**一键脚本（推荐）** 或 **手动逐步配置**。全程免费（public 仓库的 GitHub Actions 与 GitHub Pages 不收费）。

---

## 方式 A：一键脚本（推荐）

### 前置条件

1. GitHub 账号，且已 [Fork / Use this template](https://github.com/waowaowa/Frontiers-of-Technology) 或已把本项目推到自己的仓库；
2. 本机装好 Python 3.11+ 与 [GitHub CLI (`gh`)](https://cli.github.com/)，并已登录：

   ```bash
   gh auth login        # 浏览器/设备码授权；不需要把 GitHub 密码交给任何脚本
   ```

3. 准备好你自己的密钥与推送渠道（至少）：

   | 项 | 获取地址 |
   |---|---|
   | DeepSeek API Key（主模型） | https://platform.deepseek.com/api_keys |
   | Gemini API Key（可选备用） | https://aistudio.google.com/apikey |
   | Server酱 SendKey（微信推送，二选一） | https://sct.ftqq.com |
   | PushPlus Token（微信推送，二选一） | https://www.pushplus.plus |

### 执行

在仓库根目录：

```bash
python scripts/setup.py
```

常见参数：

```bash
python scripts/setup.py --repo yourname/your-repo   # 手动指定目标仓库
python scripts/setup.py --skip-push                  # 只配 Secrets/Pages，不 git push
python scripts/setup.py --no-run                     # 不触发第一次 workflow_dispatch
```

### 脚本会做什么

1. 检查 Python / git / `gh` 登录状态与目标仓库；
2. 以**不回显**方式收集 DeepSeek / Gemini Key 与 Server酱 / PushPlus Token；
3. 写入本地 `.env`（`.gitignore` 已忽略；权限收紧）；
4. `gh secret set` 写入仓库 Secrets：`DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL`、`GEMINI_API_KEY`、`GEMINI_MODEL`、`SERVERCHAN_SENDKEY`、`PUSHPLUS_TOKEN`（留空项自动跳过）；
5. `gh variable set SITE_URL` 写入站点地址（默认 `https://<owner>.github.io/<repo>/`）；
6. 检查 GitHub Pages；未开启则调用 API 开启为 **GitHub Actions** 模式（无权限时提示你手动去 Settings → Pages 选择）；
7. `git push -u origin <当前分支>`；
8. 触发 `daily_brief.yml`（`workflow_dispatch -f force=true`）——完成后微信收到第一份日报，站点自动部署上线。

> 脚本不会索要 GitHub 密码，不会打印密钥，也不会把任何 Token 写进仓库。
> 想确认是否成功：`gh run list --workflow daily_brief.yml --limit 3`，等最新一次变为 `success`，再打开 Pages 地址。

---

## 方式 B：手动配置

### 1. 推送代码到自己的仓库

```bash
git clone https://github.com/waowaowa/Frontiers-of-Technology.git
# 或者 Fork 后 clone 你自己的仓库
git remote set-url origin https://github.com/<你的用户名>/<仓库名>.git
git push -u origin main
```

### 2. 配置 Repository Secrets

仓库 → **Settings → Secrets and variables → Actions → New repository secret**：

| Secret | 说明 | 示例 |
|---|---|---|
| `DEEPSEEK_API_KEY` | DeepSeek API Key（官网或中转站） | `sk-...` |
| `DEEPSEEK_BASE_URL` | 官网或中转站的 OpenAI 兼容地址 | `https://api.deepseek.com` 或 `https://<中转站>/v1` |
| `DEEPSEEK_MODEL` | 模型名 | `deepseek-chat` 或 `deepseek-v4-flash` |
| `GEMINI_API_KEY` | 备用 LLM Key（可留空） | `AIza...` |
| `GEMINI_MODEL` | Gemini 模型名（可留空） | `gemini-3.5-flash-lite` |
| `SERVERCHAN_SENDKEY` | Server酱 SendKey（与 PushPlus 二选一/都填） | `SCT...` |
| `PUSHPLUS_TOKEN` | PushPlus Token | `...` |

### 3. 配置 Repository Variable

**Settings → Secrets and variables → Actions → Variables → New repository variable**：

- `SITE_URL` = `https://<你的用户名>.github.io/<仓库名>/`
  （不配置时工作流会自动推导默认 Pages 地址。）

### 4. 开启 GitHub Pages

**Settings → Pages → Build and deployment → Source = GitHub Actions**（若已由脚本开启则无需操作）。

### 5. 触发第一次运行

Actions 页面 → **Daily Tech Brief → Run workflow**（或命令行）：

```bash
gh workflow run daily_brief.yml --ref main -f force=true
gh run watch
```

成功后：

- 站点：`https://<你的用户名>.github.io/<仓库名>/`
- 微信：Server酱 / PushPlus 收到完整日报
- 数据回写：`chore(data): daily brief YYYY-MM-DD` 提交到 `main`

---

## 工作流触发机制（免费）

`daily_brief.yml` 的 `on.schedule` 配了 **11 条错峰 cron**：北京时间 09:07、09:22、09:37、09:52、10:07 … 11:37（UTC 01:00–03:37），每 15 分钟一条。

- GitHub 的 cron 在整点/高负载时会排队延迟数分钟到数小时，且不承诺准点（付费版也不承诺）；
- 多条错峰 + **幂等守卫**（若 `data/今天.jsonl` 已存在 → 跳过后续全部步骤）：只要 09:07–11:37 之间任意一条 tick 实际执行，当天日报就会完成；后续 tick 自动跳过，不会重复推送/部署；
- 手动触发默认也会被守卫拦住（当天已有数据）；要强制重跑：`gh workflow run daily_brief.yml -f force=true`。
- 守卫对「开启了定时推送」的仓库会同时检查 `data/health/今日.json` 的 `push` 是否成功：只有数据已生成**且**已推送成功才跳过；所以调试运行（不推送）不会导致当天定时推送被吞掉，后续 tick 会自动补发。

### 主从隔离 / 调试不推送

- 定时任务是否发微信由仓库变量 **`PUSH_ENABLED`** 控制：只有 `PUSH_ENABLED=true` 且 `GITHUB_EVENT_NAME=schedule` 时才会推送。
  - 维护者主仓库应设置 `PUSH_ENABLED=true`；
  - 别人 Fork 默认不会发任何微信；`scripts/setup.py` 在填了他们自己的推送 Token 后会在**他们自己的仓库**设置 `PUSH_ENABLED=true`，消息只发给他们自己；
  - Fork 不会继承原仓库 Secrets；本工作流没有 `push` 触发器，上游更新不会触发别人的工作流。
- **手动触发（workflow_dispatch）默认是调试模式：不推送微信**（仍会生成数据、提交、部署 Pages）。要测试推送时显式勾选/传入 `push=true`：

  ```bash
  gh workflow run daily_brief.yml -f force=true              # 调试重跑：不发微信
  gh workflow run daily_brief.yml -f force=true -f push=true  # 重跑并测试微信推送
  ```

### 想更接近 9:00 准点？

用外部免费定时器在 09:00 调 GitHub API 触发 `workflow_dispatch`：

- Cloudflare Workers Cron Triggers（免费额度够用）
- cron-job.org（免费）
- 需要给一个细粒度 PAT（Actions: write 权限），成本 0。

---

## 微信推送渠道

### Server酱 Turbo

1. 打开 https://sct.ftqq.com ，微信扫码登录；
2. 复制 **SendKey**（`SCT` 开头）；
3. 按上面方式填入 `SERVERCHAN_SENDKEY`（脚本或 Secrets）；
4. 关注「方糖」服务号并确保通道已绑定。

### PushPlus

1. 打开 https://www.pushplus.plus ，微信扫码登录；
2. 复制 **Token**；
3. 填入 `PUSHPLUS_TOKEN`。

两者可同时填（同时推送，任一成功即视为送达）；都失败时流水线返回非 0，工作流会自动重试。

**消息形态**：微信聊天列表里只显示简短标题（微信平台限制）；点开消息进入详情页就是**完整日报**（Top 3 + 奇点信号 + 三轨全部信号 + 每条标题的站内深链 + 「打开手机情报台」）。站内已为每条信号提供「站内精读」，不必跳转外网原文。

---

## 本地运行与调试

```bash
python -m src.main --dry-run          # 抓取 + 确定性聚类 + 打印候选（不调用 LLM、不写文件）
python -m src.main --no-push          # 完整流水线（聚类/摘要/实体/精读/雷达/静态站），不发微信
python -m src.main                    # 完整运行（含推送）
python -m src.site build              # 只重建 dist/
python -m src.site serve --port 8765  # 本地预览 http://127.0.0.1:8765/
python -m src.weekly                  # 只重算周报
python -m src.entities list           # 查看实体账本
python -m src.entities merge 旧名 规范名  # 合并实体
```

> 本地网络访问部分外网不稳定时：抓取层会自动回退到系统 `curl`；若仍失败只记健康日志，不影响整体。**建议在 GitHub Actions 上跑正式日报**（海外节点抓取最稳，站内精读也依赖海外节点）。

---

## 排障

| 现象 | 处理 |
|---|---|
| 工作流没出现 / 不能触发 | workflow 文件必须在默认分支 `main` 上 |
| `git push` 被拒：缺 `workflow` 权限 | `gh auth refresh -h github.com -s workflow` 后重推（仅首次手动配置时会遇到） |
| Pages 404 | Settings → Pages → Source 必须是 **GitHub Actions**，并成功跑过一次 Deploy |
| Pages 生效慢 | 首次部署需 1–2 分钟；之后约 1 分钟 |
| 收不到微信推送 | 查 Actions 日志 `push` 结果；核对 SendKey/Token；Server酱 需关注方糖服务号；PushPlus 错误码 903 = token 无效 |
| LLM 不可用/降级 | 看日志 `LLM 调用/校验失败`；Key 无效/余额不足/模型名不可用；会自动切备用，全部失败降级为标题速览并照常出报 |
| 某个源一直失败 | 已重试并隔离；在 `feeds.yaml` 修 URL 或 `enabled: false`；连续失败天数会记入 `data/health/`（公开页面不展示健康页） |
| 某条没有站内精读 | 原文付费墙/反爬/Twitter 登录墙时：Google News 跳转链接会尝试解析真实页；仍失败会生成「（原文抓取受限…）」速读兜底 |
| 想重跑当天 | `gh workflow run daily_brief.yml -f force=true`（会替换当日数据并重新部署） |
| 周报没有新源候选 | 正常：只有报道簇链接出现未配置域名才会列出 |
| 本地 `python` 找不到 | 安装 Python 3.11+ 并勾选 Add to PATH；或使用项目 `.venv` |
