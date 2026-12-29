#!/usr/bin/env python3
"""HORIZON INTEL 一键部署向导（GitHub Actions + GitHub Pages + 微信推送）。

它做的事：
  1. 检查本机环境（Python、git 仓库、gh CLI 登录）
  2. 引导你填入 LLM Key 与微信推送 Token（本地写入 .env，敏感输入不回显）
  3. 自动写入当前 GitHub 仓库的 Actions Secrets 与 SITE_URL 变量
  4. 自动开启 GitHub Pages（GitHub Actions 模式）
  5. 可选：推送代码、触发第一次工作流运行

它不需要、也不会索要你的 GitHub 密码或 API Key 明文回显——GitHub 登录走官方 `gh auth login`（浏览器/设备码）。
用法：
  gh auth login          # 只需首次执行一次
  python scripts/setup.py
  python scripts/setup.py --repo yourname/your-repo --skip-push --no-run
"""
from __future__ import annotations

import argparse
import getpass
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"
WORKFLOW = ROOT / ".github" / "workflows" / "daily_brief.yml"

ENV_KEYS = [
    "DEEPSEEK_API_KEY",
    "DEEPSEEK_BASE_URL",
    "DEEPSEEK_MODEL",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "SERVERCHAN_SENDKEY",
    "PUSHPLUS_TOKEN",
    "SITE_URL",
]

SECRET_KEYS = [
    "DEEPSEEK_API_KEY",
    "DEEPSEEK_BASE_URL",
    "DEEPSEEK_MODEL",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "SERVERCHAN_SENDKEY",
    "PUSHPLUS_TOKEN",
]


def setup_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def color(text: str, code: str) -> str:
    if os.name == "nt" and not os.environ.get("WT_SESSION") and not os.environ.get("TERM"):
        return text
    return f"\033[{code}m{text}\033[0m"


def info(text: str) -> None:
    print(color("›", "36") + " " + text)


def ok(text: str) -> None:
    print(color("✓", "32") + " " + text)


def warn(text: str) -> None:
    print(color("!", "33") + " " + text)


def fail(text: str) -> None:
    print(color("✗", "31") + " " + text)


def run(cmd: list[str], *, input_text: str | None = None, check: bool = True, quiet: bool = True) -> subprocess.CompletedProcess:
    """执行命令；quiet=True 时不回显 stdout，避免把令牌写进终端历史/日志。"""
    proc = subprocess.run(cmd, input=input_text, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "").strip()[:400] or f"命令失败：{' '.join(cmd[:3])} ...")
    if not quiet:
        if proc.stdout:
            print(proc.stdout.strip())
        if proc.stderr:
            print(proc.stderr.strip())
    return proc


def ask(prompt: str, default: str = "", *, secret: bool = False, allow_empty: bool = False) -> str:
    hint = f"（回车使用默认值）" if default and not secret else ""
    label = f"{prompt}{hint}: "
    while True:
        try:
            value = getpass.getpass(label) if secret else input(label)
        except (EOFError, KeyboardInterrupt):
            print()
            raise SystemExit("已取消配置。")
        value = (value or "").strip()
        if value:
            return value
        if default:
            return default
        if allow_empty:
            return ""
        fail("该项不能为空，请重新输入。")


def load_existing_env() -> dict[str, str]:
    data: dict[str, str] = {}
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            data[key.strip()] = value.strip()
    return data


def write_env(values: dict[str, str]) -> None:
    lines = ["# 由 scripts/setup.py 生成；已被 .gitignore 忽略，不会提交到 Git。", ""]
    for key in ENV_KEYS:
        lines.append(f"{key}={values.get(key, '')}")
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        os.chmod(ENV_PATH, 0o600)
    except OSError:
        pass


def check_environment() -> None:
    info("检查本机环境…")
    if sys.version_info < (3, 11):
        fail(f"需要 Python 3.11+，当前是 {sys.version.split()[0]}")
        raise SystemExit(1)
    if not (ROOT / "requirements.txt").exists() or not (ROOT / "src" / "main.py").exists():
        fail("请在项目根目录运行本脚本（需包含 src/main.py 与 requirements.txt）。")
        raise SystemExit(1)
    if shutil.which("gh") is None:
        fail("未找到 GitHub CLI（gh）。请先安装：https://cli.github.com/ 然后执行 gh auth login")
        raise SystemExit(1)
    if shutil.which("git") is None:
        fail("未找到 git，请先安装 Git。")
        raise SystemExit(1)
    status = run(["gh", "auth", "status"], check=False)
    if status.returncode != 0:
        fail("gh 尚未登录 GitHub。请先在终端执行：gh auth login（浏览器登录，无需在本脚本输入密码）")
        raise SystemExit(1)
    ok("Python / git / gh 就绪，GitHub 已登录。")


def detect_repo(explicit: str | None) -> str:
    if explicit:
        return explicit.strip()
    proc = run(["gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"], check=False)
    if proc.returncode == 0 and proc.stdout.strip():
        repo = proc.stdout.strip().splitlines()[0]
        ok(f"检测到当前仓库：{repo}")
        return repo
    warn("无法从当前目录识别 GitHub 仓库。")
    return ask("请输入目标仓库（owner/repo，例：yourname/Frontiers-of-Technology）")


def collect_settings(repo: str, non_interactive: bool = False) -> dict[str, str]:
    existing = load_existing_env()
    owner, _, name = repo.partition("/")
    default_site = existing.get("SITE_URL") or (f"https://{owner}.github.io/{name}/" if owner and name else "")

    if non_interactive:
        def preset(key: str) -> str:
            return (os.environ.get(key) or existing.get(key) or "").strip()

        deepseek_base = preset("DEEPSEEK_BASE_URL") or "https://api.deepseek.com"
        if "api.deepseek.com" in deepseek_base.lower():
            default_model = preset("DEEPSEEK_MODEL") or "deepseek-chat"
        else:
            default_model = preset("DEEPSEEK_MODEL") or "deepseek-v4-flash"
        info("非交互模式：读取 .env / 环境变量中的现有值，缺省项自动补默认值（不会提问）。")
        return {
            "DEEPSEEK_API_KEY": preset("DEEPSEEK_API_KEY"),
            "DEEPSEEK_BASE_URL": deepseek_base,
            "DEEPSEEK_MODEL": default_model,
            "GEMINI_API_KEY": preset("GEMINI_API_KEY"),
            "GEMINI_MODEL": preset("GEMINI_MODEL") or "gemini-3.5-flash-lite",
            "SERVERCHAN_SENDKEY": preset("SERVERCHAN_SENDKEY"),
            "PUSHPLUS_TOKEN": preset("PUSHPLUS_TOKEN"),
            "SITE_URL": preset("SITE_URL") or default_site,
        }

    print()
    print(color("── LLM 配置 ─────────────────────────────────────────────", "1"))
    print("  主模型用 DeepSeek（官网或 OpenAI 兼容中转站均可）；Gemini 仅在 DeepSeek 失败时兜底。")
    print("  DeepSeek Key 申请：https://platform.deepseek.com/api_keys")
    print("  Gemini Key 申请：  https://aistudio.google.com/apikey （可留空）")
    deepseek_key = ask("DeepSeek API Key（sk-...，可留空先用 Gemini 跑）", existing.get("DEEPSEEK_API_KEY", ""), secret=True, allow_empty=True)
    deepseek_base = ask("DeepSeek Base URL", existing.get("DEEPSEEK_BASE_URL") or "https://api.deepseek.com")
    if "api.deepseek.com" in deepseek_base.lower():
        default_model = existing.get("DEEPSEEK_MODEL") or "deepseek-chat"
    else:
        # 非官网地址（OpenAI 兼容中转站）常见模型名与官网不同，可按中转站文档修改
        default_model = existing.get("DEEPSEEK_MODEL") or "deepseek-v4-flash"
    deepseek_model = ask("DeepSeek 模型名", default_model)
    if not deepseek_key:
        warn("未填 DeepSeek Key，将使用 Gemini 兜底模型。")
    gemini_key = ask("Gemini API Key（可留空）", existing.get("GEMINI_API_KEY", ""), secret=True, allow_empty=True)
    gemini_model = ask("Gemini 模型名", existing.get("GEMINI_MODEL") or "gemini-3.5-flash-lite")

    print()
    print(color("── 微信推送配置 ─────────────────────────────────────────", "1"))
    print("  Server酱 Turbo：https://sct.ftqq.com 微信扫码登录 → 复制 SendKey（SCT 开头）")
    print("  PushPlus：      https://www.pushplus.plus 微信扫码登录 → 复制 Token")
    print("  两者至少填一个；都填会同时推送（任一成功即视为送达）。")
    serverchan = ask("Server酱 SendKey（SCT...，可留空）", existing.get("SERVERCHAN_SENDKEY", ""), secret=True, allow_empty=True)
    pushplus = ask("PushPlus Token（可留空）", existing.get("PUSHPLUS_TOKEN", ""), secret=True, allow_empty=True)
    if not serverchan and not pushplus:
        warn("未填任何推送 Token：日报仍会生成并部署到 Pages，但不会发微信通知。")

    print()
    print(color("── 站点地址 ─────────────────────────────────────────────", "1"))
    print("  默认是 GitHub Pages 地址；推送里的「打开手机情报台」和每条信号深链会用到它。")
    site_url = ask("SITE_URL", default_site)

    return {
        "DEEPSEEK_API_KEY": deepseek_key,
        "DEEPSEEK_BASE_URL": deepseek_base,
        "DEEPSEEK_MODEL": deepseek_model,
        "GEMINI_API_KEY": gemini_key,
        "GEMINI_MODEL": gemini_model,
        "SERVERCHAN_SENDKEY": serverchan,
        "PUSHPLUS_TOKEN": pushplus,
        "SITE_URL": site_url,
    }


def apply_to_github(repo: str, values: dict[str, str]) -> None:
    print()
    info(f"写入 GitHub Secrets → {repo}")
    for key in SECRET_KEYS:
        value = values.get(key, "").strip()
        if not value:
            print(f"  - {key}: 留空，跳过")
            continue
        # 通过 stdin 传值，避免出现在进程参数/日志中
        run(["gh", "secret", "set", key, "--repo", repo], input_text=value)
        print(f"  - {key}: 已写入")
    if values.get("SITE_URL"):
        run(["gh", "variable", "set", "SITE_URL", "--repo", repo, "--body", values["SITE_URL"]])
        ok(f"仓库变量 SITE_URL = {values['SITE_URL']}")
    # 主从隔离开关：只有本仓库显式开启 PUSH_ENABLED=true，定时任务才会发微信推送（手动调试默认不发）
    if values.get("SERVERCHAN_SENDKEY") or values.get("PUSHPLUS_TOKEN"):
        run(["gh", "variable", "set", "PUSH_ENABLED", "--repo", repo, "--body", "true"])
        ok("已开启定时微信推送：仓库变量 PUSH_ENABLED=true（手动触发默认不推送，只有勾选 push=true 才发）")
    else:
        warn("未配置微信推送 Token：跳过 PUSH_ENABLED 开关（之后想开启推送，重新运行本脚本或手动设置仓库变量 PUSH_ENABLED=true）")

    info("检查/开启 GitHub Pages（GitHub Actions 模式）…")
    check = run(["gh", "api", f"repos/{repo}/pages"], check=False)
    if check.returncode == 0:
        ok("GitHub Pages 已开启。")
    else:
        enable = run(["gh", "api", "-X", "POST", f"repos/{repo}/pages", "-f", "build_type=workflow"], check=False)
        if enable.returncode == 0:
            ok("GitHub Pages 已开启（Source = GitHub Actions）。")
        else:
            warn("自动开启 Pages 失败（可能权限不足）；请手动到仓库 Settings → Pages → Source 选择「GitHub Actions」。")
            print("  详情：" + (enable.stderr or enable.stdout).strip()[:200])


def push_repo(repo: str) -> bool:
    print()
    branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], check=False).stdout.strip() or "main"
    remote = run(["git", "remote", "get-url", "origin"], check=False).stdout.strip()
    if not remote:
        warn("未配置 git remote origin，跳过推送。请先 git remote add origin https://github.com/" + repo + ".git")
        return False
    if repo.lower() not in remote.lower():
        warn(f"当前 origin（{remote}）与目标仓库 {repo} 不一致，跳过自动推送。")
        return False
    info(f"推送当前分支 {branch} → origin …")
    proc = run(["git", "push", "-u", "origin", branch], check=False)
    if proc.returncode != 0:
        warn("推送失败（可能是网络或权限问题）。请稍后手动执行：git push -u origin " + branch)
        print("  " + (proc.stderr or proc.stdout).strip()[:300])
        return False
    ok("代码已推送。")
    return True


def trigger_first_run() -> None:
    if not WORKFLOW.exists():
        warn("未找到 .github/workflows/daily_brief.yml，跳过首次触发。")
        return
    print()
    info("触发第一次工作流运行（workflow_dispatch, force=true）…")
    proc = run(["gh", "workflow", "run", "daily_brief.yml", "--ref", "main", "-f", "force=true"], check=False)
    if proc.returncode != 0:
        warn("触发失败（可能工作流还未被 GitHub 索引，稍等 10 秒后到仓库 Actions 页面点 Run workflow）。")
        print("  " + (proc.stderr or proc.stdout).strip()[:240])
        return
    ok("已触发。可执行 `gh run watch` 查看进度；完成后微信会收到第一份日报，Pages 也会自动部署。")


def print_summary(values: dict[str, str], repo: str) -> None:
    print()
    print(color("══════════ 配置完成 ══════════", "1"))
    print(f"  GitHub 仓库： https://github.com/{repo}")
    print(f"  站点地址：    {values.get('SITE_URL') or '(未设置)'}")
    print(f"  LLM 主：      DeepSeek（{values.get('DEEPSEEK_MODEL')}）" + ("  [已配置 Key]" if values.get("DEEPSEEK_API_KEY") else "  [未配置]"))
    print(f"  LLM 备：      Gemini（{values.get('GEMINI_MODEL')}）" + ("  [已配置 Key]" if values.get("GEMINI_API_KEY") else "  [未配置]"))
    print(f"  微信推送：    " + ("Server酱 " if values.get("SERVERCHAN_SENDKEY") else "") + ("PushPlus " if values.get("PUSHPLUS_TOKEN") else "") or "未配置")
    print(f"  本地 .env：   {ENV_PATH}（已加入 .gitignore，不会提交）")
    print()
    print("  本地测试：  python -m src.main --dry-run    /    python -m src.site serve --port 8765")
    print("  查看运行：  gh run list --workflow daily_brief.yml --limit 3")
    print("  说明：GitHub Actions 的 cron 可能有几分钟到数小时排队延迟；工作流已用多条错峰 cron + 当日幂等守卫缓解。")
    print()


def main(argv: list[str] | None = None) -> int:
    setup_console()
    parser = argparse.ArgumentParser(description="HORIZON INTEL 一键部署向导（GitHub Actions + Pages + 微信推送）")
    parser.add_argument("--repo", help="目标仓库 owner/repo（默认自动识别当前仓库）")
    parser.add_argument("--skip-push", action="store_true", help="不执行 git push")
    parser.add_argument("--no-run", action="store_true", help="不触发第一次 workflow_dispatch")
    parser.add_argument("--non-interactive", action="store_true", help="不提问：直接使用 .env / 环境变量里的现有值（适合自动化/复跑）")
    args = parser.parse_args(argv)

    print()
    print(color("HORIZON INTEL · 前沿科技情报台 · 部署向导", "1"))
    print("本脚本只调用官方 `gh` CLI 与你交互的 Token；不会索要 GitHub 密码，也不会在屏幕上回显密钥。")
    check_environment()
    repo = detect_repo(args.repo)
    values = collect_settings(repo, non_interactive=args.non_interactive)

    write_env(values)
    ok(f"本地 .env 已写入：{ENV_PATH}")

    apply_to_github(repo, values)

    pushed = True
    if not args.skip_push:
        pushed = push_repo(repo)
    else:
        info("已按 --skip-push 跳过推送。")

    if not args.no_run and pushed:
        trigger_first_run()
    elif not args.no_run and not pushed:
        warn("代码尚未推送，暂不触发工作流。推送后执行：gh workflow run daily_brief.yml --ref main")

    print_summary(values, repo)
    return 0


if __name__ == "__main__":
    sys.exit(main())
