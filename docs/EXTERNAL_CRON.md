# 严格 9:00 准点触发 / External Cron (Free)

GitHub Actions 的 `schedule` 在公共仓库上可能整体延迟数小时（本仓库实测 01:07 UTC 的 tick 到 08:07 UTC 才跑），所以工作流已经铺了「宽窗口 cron + 北京时间 09:00 闸门 + 幂等守卫」尽量兜底。

如果你要求**严格北京时间 09:00 准点**，最可靠的是用外部免费定时器在 09:00（UTC 01:00）调用 GitHub API 的 `workflow_dispatch`。推荐 Cloudflare Workers Cron Triggers（免费额度完全够用，每天 1 次请求）。

## 方案一：Cloudflare Worker（免费，推荐）

### 1. 建一个细粒度 PAT（只给 Actions 写权限）

GitHub → Settings → Developer settings → **Fine-grained tokens** → Generate new token：

- Repository access：Only select repositories → 选你的仓库（例如 `waowaowa/Frontiers-of-Technology`）
- Permissions → Repository permissions → **Actions: Read and write**（只需这一项）
- 生成后复制 `github_pat_...`（只显示一次）

### 2. 部署 Worker

Cloudflare Dashboard → Workers & Pages → Create → Create Worker，把下面代码粘进去：

```js
export default {
  async scheduled(event, env, ctx) {
    const url = `https://api.github.com/repos/${env.GH_REPO}/actions/workflows/daily_brief.yml/dispatches`;
    const resp = await fetch(url, {
      method: "POST",
      headers: {
        "Authorization": `Bearer ${env.GH_TOKEN}`,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "horizon-intel-cron",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ ref: "main", inputs: { force: "false", push: "true" } }),
    });
    if (!resp.ok) {
      console.log("dispatch failed", resp.status, await resp.text());
      throw new Error(`GitHub dispatch failed: ${resp.status}`);
    }
    console.log("dispatched daily_brief.yml");
  },
};
```

Worker → Settings → **Variables and Secrets** 添加两个 Secret：

| 名称 | 值 |
|---|---|
| `GH_TOKEN` | 上一步的 `github_pat_...` |
| `GH_REPO` | `你的用户名/仓库名`，例如 `waowaawa/Frontiers-of-Technology` |

Worker → Settings → **Triggers → Cron Triggers** 添加：`0 1 * * *`（UTC 01:00 = 北京时间 09:00）。

完成。Worker 每天 UTC 01:00 触发一次带 `push=true` 的 `workflow_dispatch`（`workflow_dispatch` 走即时队列，不受 cron 排队延迟影响）；工作流守卫仍会检查「今天已推送成功就跳过」，不会重复发。

## 方案二：cron-job.org（免费）

1. 注册 https://cron-job.org 并新建 Cronjob；
2. URL：`https://api.github.com/repos/<owner>/<repo>/actions/workflows/daily_brief.yml/dispatches`
3. 时间：每天 01:00 UTC（页面选择 UTC 01:00）；
4. Method：POST；Headers：
   - `Authorization: Bearer github_pat_...`
   - `Accept: application/vnd.github+json`
   - `Content-Type: application/json`
5. Body：`{"ref":"main","inputs":{"force":"false","push":"true"}}`

## 验证

触发后到 Actions 页面看是否出现一次 `workflow_dispatch` 运行；日志里应显示 `本次运行推送模式: push`，健康文件 `data/health/当天.json` 的 `push` 应为 `ok`。

> 提示：如果你设置了外部定时器，GitHub 自带的多条 cron 仍会保留作为兜底；守卫（已生成且已推送 → 跳过）保证不会重复发微信。
