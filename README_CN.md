<div align="center">

# Session2Skill

**AI Agent 程序性记忆蒸馏引擎**  
*别再把同一个坑反复教给 AI。自动把 Claude Code / Cursor 踩坑 40 分钟的真实排障会话，蒸馏成去重、脱敏、可复用的 `SKILL.md` 技能库。*

[![CI](https://github.com/jaychouya/Session2Skill/actions/workflows/ci.yml/badge.svg)](https://github.com/jaychouya/Session2Skill/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10+-3776AB.svg)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-零外部依赖-10b981.svg)](#快速开始)
[![MCP Native](https://img.shields.io/badge/MCP-5%20Stdio%20Tools-8b5cf6.svg)](#接入-claude-code--cursor-mcp)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

[English](./README.md) · [简体中文](./README_CN.md) · [姊妹项目：MemoryAgent](https://github.com/jaychouya/MemoryAgent)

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
1. **多宿主会话解析器**：原生解析 Claude Code JSONL (`~/.claude/projects/*/*.jsonl`)、Codex/通用 JSONL 与 Markdown 对话导出；
2. **价值评分器（0–100）**：自动识别 **“报错踩坑 → 迭代试错 → 验证通过”** 黄金轨迹，直接过滤闲聊与烂尾死路；
3. **前置脱敏防火墙**：在任何文本发往 LLM 或落盘之前，自动抹除 API Key、GitHub Token、数据库密码、邮箱与本机用户路径；
4. **双模式蒸馏器**：支持 **$0 成本离线启发式蒸馏**，也支持 `--llm` 接入任意 OpenAI 兼容模型（DeepSeek / OpenAI / 通义千问 / Ollama）精炼；
5. **防腐烂去重合并 + 多端安装**：自动与已有技能比对并决策 **`CREATE` / `MERGE` / `SKIP`**，一键安装到 **Claude Code (`SKILL.md`)、Cursor (`.mdc`)、Windsurf 与 Antigravity**。

---

## 与 MemoryAgent 组成完整认知记忆栈

- **[jaychouya/MemoryAgent](https://github.com/jaychouya/MemoryAgent)** = **声明式记忆（Declarative Memory）**：记住你是谁、你的偏好与项目背景；
- **Session2Skill** = **程序性记忆（Procedural Memory）**：记住你怎么把棘手问题一步步解决、该避开哪些死路、怎么验证。

---

## 快速开始（纯 Python 标准库，零依赖）

```bash
git clone https://github.com/jaychouya/Session2Skill.git
cd Session2Skill
pip install -e .
```

```bash
# 1. 一键批量预览 & 收割高价值会话（自动跳过闲聊、脱敏、质量门禁、去重合并）
session2skill sync examples --target claude --dry-run
session2skill sync examples --target claude

# 2. 对已有技能目录做 6 项质量与安全审计（防 Token 膨胀、防密钥泄露、防隐藏零宽字符/Prompt 注入）
session2skill lint .claude/skills

# 3. 单会话扫描、离线蒸馏或安装到 Cursor (.mdc)
session2skill scan examples
session2skill install examples/claude_code_debugging_session.jsonl --target cursor

# 4. 为当前项目安装 Claude Code Stop Hook（会话结束自动提示收割）
session2skill hook --project-dir .
```

---

## 接入 Claude Code / Cursor MCP

内置纯 Python 标准库实现的 **JSON-RPC 2.0 Stdio MCP Server**，向 Agent 暴露 4 个实时工具（`scan_sessions`、`distill_session`、`check_skill_overlap`、`install_skill`）：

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
