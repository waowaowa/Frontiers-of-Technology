# 安全策略 / Security Policy

## 报告漏洞

如果你发现安全问题（例如密钥泄露风险、模板注入/XSS、工作流权限过宽等），请**不要**直接开公开 Issue，请通过 GitHub 仓库的 **Security → Report a vulnerability** 私信维护者，邮件或私信标题注明 `HORIZON INTEL security`。

我们会在 72 小时内确认，并在修复后与你确认是否公开致谢。

## 密钥与隐私

- `.env` 已被 `.gitignore` 忽略；`scripts/setup.py` 不会回显密钥，也不会向仓库提交任何 Token。
- GitHub Actions 通过 **Repository Secrets** 注入密钥；工作流日志不会打印密钥值。
- 仓库中的 `data/` 是公开的情报产物（新闻标题、摘要、链接等），部署为公开站点前请自行评估是否包含你不希望公开的信息。
- 不要在自己的 fork/PR 里粘贴真实的 API Key、Server酱 SendKey、PushPlus Token 或 `.env` 内容。
