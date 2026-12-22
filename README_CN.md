<div align="center">

# Session2Skill

**AI Agent 程序性记忆蒸馏引擎**  
*别再把同一个坑反复教给 AI。自动把 Claude Code / Cursor 踩坑 40 分钟的真实排障会话，蒸馏成去重、脱敏、可复用的 `SKILL.md` 技能库。*

[![CI](https://github.com/jaychouya/Session2Skill/actions/workflows/ci.yml/badge.svg)](https://github.com/jaychouya/Session2Skill/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/jaychouya/Session2Skill?color=0ea5e9)](https://github.com/jaychouya/Session2Skill/releases)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10+-blue.svg)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero_stdlib_only-brightgreen.svg)](#快速开始)
[![MCP Server](https://img.shields.io/badge/MCP-6_Stdio_Tools-purple.svg)](#接入-claude-code--cursor-mcp)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

[English](./README.md) · [简体中文](./README_CN.md) · [更新日志](./CHANGELOG.md) · [姊妹项目：MemoryAgent](https://github.com/jaychouya/MemoryAgent)

<br />

<img src="docs/assets/demo.svg" alt="Session2Skill 架构与演示" width="100%" />

</div>

---

## 为什么做 Session2Skill？

每天用 **Claude Code / Cursor / Codex** 排障时，你经常花半小时教 AI 修好一个复杂坑（Docker 编译报错、CI 健康检查卡死、环境代理冲突）。一旦关掉会话窗口，**这套宝贵的实操经验瞬间清零，下次还得从头踩坑**。

而简单的“把聊天记录扔给大模型总结”存在 3 个致命问题：
1. **垃圾技能污染**：把普通闲聊、一问一答也写成 Skill，规则目录很快变成垃圾堆；
2. **技能腐烂（Skill Rot）**：每次都新建一个文件，很快出现几十个互相冲突的重复规则；
3. **密钥泄露风险**：排障日志里往往夹杂 `sk-*` Key、数据库密码、邮箱和本机用户名路径，直接提交 Git 非常危险。

**Session2Skill** 从第一性原理设计了 **零外部依赖的 5 阶段程序性记忆流水线**：
1. **多宿主会话解析器**：原生解析 Claude Code JSONL (`~/.claude/projects/*/*.jsonl`)、**Cursor 本地 SQLite 会话库 (`state.vscdb`，只读安全解析)**、Codex / Hermes 与 Markdown 导出；
2. **价值评分器（0–100）**：自动识别 **“报错踩坑 → 迭代试错 → 验证通过”** 黄金轨迹，直接过滤闲聊与烂尾死路；
3. **前置脱敏防火墙**：在任何文本发往 LLM 或落盘之前，自动抹除 API Key、GitHub Token、数据库密码、邮箱与本机用户路径；
4. **双模式蒸馏器**：支持 **$0 成本离线启发式蒸馏**，也支持 `--llm` 接入任意 OpenAI 兼容模型（DeepSeek / OpenAI / 通义千问 / Ollama）精炼；
5. **防腐烂去重合并 + 多端安装**：自动与已有技能比对并决策 **`CREATE` / `MERGE` / `SKIP`**，一键安装到 **Claude Code (`SKILL.md`)、Cursor (`.mdc`)、Hermes Agent、Windsurf 与 Antigravity**。

---

## 与 MemoryAgent 组成完整认知记忆栈

- **[jaychouya/MemoryAgent](https://github.com/jaychouya/MemoryAgent)** = **声明式记忆（Declarative Memory）**：记住你是谁、你的偏好与项目背景；
- **Session2Skill** = **程序性记忆（Procedural Memory）**：记住你怎么把棘手问题一步步解决、该避开哪些死路、怎么验证。

---

## 2026 市面同类产品对比（为什么更轻更锋利？）

| 同类产品 | 核心特点 | 痛点与局限 | **Session2Skill v0.6** |
| :--- | :--- | :--- | :--- |
| **NousResearch/hermes-agent** | 内置自进化技能闭环 | 必须整套迁入 Hermes 运行时 | 寄生任意现有工具（**Claude Code / Cursor `state.vscdb` / Hermes / Windsurf / Antigravity**）+ 生命周期追踪 |
| **sybil-solutions/skill-distill** | Teacher–Student 多轮 tmux 评测蒸馏 | 配置重、持续烧大模型 Token | **零依赖 · `$0` 离线蒸馏 + 毫秒级 Trigger 精确率/召回率评测（`eval`）**（也支持 `--llm`） |
| **alirezarezvani/claude-skills** | 跨端技能转换与仓库同步 | 只搬运现成技能，不从排障日志挖掘 | **既能**挖排障日志（`tool_use_id` 配对 + 脱敏 + 防注入 Linter），**又能**一键跨端互转（`convert`） |

## 快速开始

> 奥卡姆剃刀设计：1 行安装 · 默认安全演练 + `--diff` 预览 · 自动发现 Claude Code 与 Cursor 会话 · 零依赖

```bash
# 方式 A：一行直装（无需手动 clone）
pip install git+https://github.com/jaychouya/Session2Skill.git

# 方式 B：用 uvx 零安装直接跑
uvx --from git+https://github.com/jaychouya/Session2Skill.git session2skill --diff

# 1. 默认安全演练 + 查看即将新增/合并的完整 Unified Diff（不写盘）：
session2skill examples --diff

# 2. 确认无误后加 --apply 一键脱敏、质检、去重合并并写入技能库：
session2skill examples --apply --target claude
# 支持目标：claude | cursor (.mdc) | hermes | windsurf | antigravity | memoryagent

# 3. 一键接入当前项目（自动写好 .mcp.json、.cursor/mcp.json 与 Claude Stop Hook）：
session2skill init --target all

# 4. 团队 CI/PR 质量门禁（一旦出现密钥泄露、注入攻击、Token 膨胀或触发 F1 不达标即拦截）：
session2skill check --target claude --sessions-dir examples --min-f1 0.80

# 5. 原生导出为 MemoryAgent 程序性记忆卡片（memories/procedural/*.md），实现双星联动：
session2skill examples --apply --target memoryagent

# 6. 一键跨端互转 & 查看技能健康度（含合并次数、陈旧告警与 Token 总账）：
session2skill convert --from claude --to cursor
session2skill list --target claude
```

### 真实蒸馏效果预览（`session2skill examples --diff`）

直接对仓库自带样例执行 `--diff`：包含数据库密码、邮箱和试错死路的原始排障记录，`<50ms`、`$0` 成本自动蒸馏为脱敏可复用的 `SKILL.md`：

```markdown
---
name: docker-build-psycopg2-pytest
triggers: [docker, build, psycopg2, pytest, psycopg]
confidence: 0.95
merged_count: 1
---

# Docker build fails when installing psycopg2 and pytest hangs against Postgres in CI

## Verified Procedure
1. Replace `psycopg2` with `psycopg[binary]` in requirements.txt so slim Docker images build without `libpq-dev`.
2. Add `--health-cmd pg_isready --health-interval 5s` to the Postgres service container in `.github/workflows/ci.yml`.
3. Pin `pytest --timeout=30` to fail fast instead of hanging CI workers.

## Pitfalls & Dead-Ends to Avoid
- Avoid `docker build -t app:broken .` failing with: pg_config executable not found... DATABASE_URL=postgresql://admin:[REDACTED_PASSWORD]@db.internal:5432/prod
- Avoid `pip install psycopg[binary] && pytest -q --timeout=30` failing with: connection refused... Contact [REDACTED_EMAIL]
```

### 一键接入团队 GitHub Actions 门禁

把下面 10 行配置放入仓库，每次 PR 自动拦截 Prompt 注入、密钥泄露、Token 膨胀与触发词漂移：

```yaml
# .github/workflows/skill-check.yml
name: Skill Quality Gate
on: [pull_request]
jobs:
  check-skills:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12" }
      - run: pip install git+https://github.com/jaychouya/Session2Skill.git
      - run: session2skill check --target claude --min-f1 0.80 --max-tokens 8000
```

---

## 接入 Claude Code / Cursor MCP

内置纯 Python 标准库实现的 **JSON-RPC 2.0 Stdio MCP Server**，向 Agent 暴露 **6 个实时工具**（`scan_sessions`、`distill_session`、`lint_skill`、`check_skill_overlap`、`eval_skills`、`install_skill`）：

```json
{
  "mcpServers": {
    "session2skill": {
      "command": "session2skill",
      "args": ["mcp"]
    }
  }
}
```

## 开源协议

MIT License

---

如果 **Session2Skill** 帮你省下了反复给 AI 重复讲解同一个 Bug 的时间，欢迎点个 ⭐ Star 支持一下！
