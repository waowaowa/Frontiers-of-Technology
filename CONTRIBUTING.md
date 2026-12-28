# 参与贡献 / Contributing

感谢你愿意改进 **HORIZON INTEL · 前沿科技情报台**！欢迎 Issue 和 PR。

## 适合上手的贡献方向

- **补充数据源**：在 `config/feeds.yaml` 的 `feeds:` 追加一个稳定 RSS/Atom 源（或 `type: hn` 的 Hacker News 搜索源），跑一次 `python -m src.main --dry-run` 确认能抓到条目即可。
- **改进领域词表**：在 `data/domain_keywords.json` 为新领域补充英文关键词与别名，让探索雷达能为它自动生成 arXiv / HN 探索源。
- **修 Bug / 提升容错**：抓取解析、聚类阈值、实体归一、静态站交互等。
- **文档与翻译**：README、`docs/` 里的说明、英文翻译。
- **界面与可视化**：`templates/` 下的单色宇宙风界面（纯 HTML/CSS/JS，无构建步骤）。

## 本地开发

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env   # 至少填一个 LLM Key 才能跑真实摘要；全空也能跑通抓取/聚类/辐射/静态站（降级为标题速览）

python -m src.main --dry-run          # 只抓取 + 确定性聚类 + 打印候选，不花 Token、不写文件
python -m src.main --no-push          # 完整流程但不发微信
python -m src.site serve --port 8765  # 本地预览静态站
```

## 提交 PR 前请自检

1. `python -m src.main --dry-run` 能跑通，新加源没有持续报错；
2. 如果改了 `templates/`，用浏览器在桌面（1440 宽）与手机（390 宽）各看一遍、无横向溢出；`node --check templates/assets/app.js` 或 `esprima` 语法检查通过；
3. **不要提交 `.env`、密钥、Token，或任何真实的个人凭据**；`dist/` 已在 `.gitignore`；
4. 新增外部数据源请确认是公开、稳定、无需登录/反爬绕过的 RSS/API；
5. LLM 提示词或输出字段变更时，记得同步更新 `README.md` / `docs/ARCHITECTURE.md` 与 `src/llm.py` 的 JSON Schema。

## 提交信息与分支约定

- 分支：`feat/xxx`、`fix/xxx`、`docs/xxx`；
- Commit 风格：`feat: ...` / `fix: ...` / `docs: ...` / `chore(data): ...`；
- 一个 PR 只做一件事，附上动机与验证方式（截图/日志）。

## 行为准则

保持友善、就事论事；不欢迎针对个人的攻击、骚扰或歧视性言论。
