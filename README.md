<div align="center">

# Session2Skill

**Procedural Memory Engine for AI Coding Agents**  
*Stop re-teaching your agent the same debugging workflow twice. Automatically distill real Claude Code / Cursor troubleshooting sessions into deduplicated, secret-redacted `SKILL.md` playbooks.*

[![CI](https://github.com/jaychouya/Session2Skill/actions/workflows/ci.yml/badge.svg)](https://github.com/jaychouya/Session2Skill/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10+-blue.svg)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero_stdlib_only-brightgreen.svg)](#quick-start)
[![MCP Server](https://img.shields.io/badge/MCP-5_Stdio_Tools-purple.svg)](#mcp-server-claude-code--cursor)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

[English](./README.md) · [简体中文](./README_CN.md) · [Companion: MemoryAgent](https://github.com/jaychouya/MemoryAgent)

<br />

<img src="docs/assets/demo.svg" alt="Session2Skill Pipeline Demo" width="100%" />

</div>

---

## Why Session2Skill?

Every day, developers spend 40 minutes guiding **Claude Code**, **Cursor**, or **Codex** through a gnarly bug (Docker wheel builds, flaky CI health checks, Windows proxy quirks, deployment scripts). The moment you close the tab, **that procedural knowledge evaporates**.

Naive "chat-to-skill" scripts fail in practice for three reasons:
1. **Noise & Chitchat Pollution** — Turning every short Q&A into a skill bloats `.claude/skills/` with junk.
2. **Skill Rot (Duplicates)** — Creating a brand-new skill every session leaves 50 overlapping, contradictory rules.
3. **Secret Leakage** — Raw logs contain `sk-*` keys, DB passwords, emails, and local user paths that should never enter Git.

**Session2Skill** solves this from first principles with a **zero-dependency 5-stage deterministic + optional LLM pipeline**:

## How Session2Skill Compares (2026 Ecosystem)

| Project | Best At | Friction / Trade-off | **Session2Skill v0.3** |
| :--- | :--- | :--- | :--- |
| **[NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent)** | Built-in self-evolving agent runtime | Requires switching to the full Hermes runtime | Works alongside **any** agent you already use — including **Claude Code, Cursor, Hermes, Windsurf & Antigravity** |
| **[sybil-solutions/skill-distill](https://github.com/sybil-solutions/skill-distill)** | Teacher–student tmux skill eval loops | Heavy setup (tmux + frontier teacher + student API cost) | **Zero external deps · `$0` offline mode** (or optional `--llm`), runs in <1s |
| **[alirezarezvani/claude-skills](https://github.com/alirezarezvani/claude-skills)** | Cross-agent skill conversion & registry | Converts existing skills; doesn't mine raw debug logs | Mines raw sessions via **`tool_use_id` error pairing**, strips secrets, lints prompt-injection & merges sections |

**One principle (Occam's Razor):** *One safe dry-run command. Zero dependencies. Zero secret leaks. Zero Skill Rot.*

---

## The Cognitive Memory Stack

**Session2Skill** is designed as the procedural-memory counterpart to **[jaychouya/MemoryAgent](https://github.com/jaychouya/MemoryAgent)**:

```mermaid
flowchart LR
    U["Developer + AI Coding Agent<br/>(Claude Code / Cursor / Windsurf)"]
    U --> MA["MemoryAgent<br/>Declarative Memory<br/>Who you are · Preferences · Project facts"]
    U --> S2S["Session2Skill<br/>Procedural Memory<br/>How you solve hard problems · Pitfalls · Playbooks"]
    S2S --> SK[".claude/skills/ · .cursor/rules/*.mdc"]
```

- **MemoryAgent** remembers *who you are* (**Declarative Memory**).
- **Session2Skill** remembers *how you solved hard problems* (**Procedural Memory**).

---

## Quick Start

> One command · Safe dry-run by default · Zero external dependencies

```bash
git clone https://github.com/jaychouya/Session2Skill.git
cd Session2Skill
pip install -e .

# 1. Preview what will be distilled, redacted & merged (safe dry-run by default):
session2skill examples

# Example output:
# [DRY-RUN] Session2Skill (claude) - CREATE=1 | MERGE=0 | SKIP=0 | LOW_SIGNAL=1
#           Context compression: ~440 -> ~200 tokens (54.5% saved)
#
#   [CREATE    ] score= 95 | claude_code_debugging_session.jsonl -> .claude/skills/docker-build-postgres-psycopg/SKILL.md (redacted 2)
#   [LOW_SIGNAL] score=  0 | chitchat_noise_session.jsonl

# 2. Actually write skills (also prints context token compression %):
session2skill examples --apply --target claude
# Supported targets: claude | cursor (.mdc) | hermes | windsurf | antigravity
```

### 3 Focused Utility Commands

```bash
# Audit any existing SKILL.md / .mdc for bloat, secret leaks & prompt injection:
session2skill lint .claude/skills

# Auto-preview after every Claude Code session ends (Stop Hook):
session2skill hook --project-dir .

# Refine with any OpenAI-compatible model (DeepSeek / OpenAI / Qwen / Ollama):
export SESSION2SKILL_API_KEY="sk-..."
session2skill --apply --llm --model deepseek-chat
```

---

## MCP Server (Claude Code / Cursor)

Session2Skill ships with a **pure Python stdlib JSON-RPC 2.0 stdio MCP server** exposing **5 live tools** (`scan_sessions`, `distill_session`, `lint_skill`, `check_skill_overlap`, `install_skill`).

Add to `.mcp.json` or `.cursor/mcp.json`:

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

Then just ask your agent:
> *"Scan my recent debugging sessions, distill the highest-value one into a SKILL.md, check for overlap, and install it into this repo."*

---

## Run Tests

```bash
python -m unittest discover -s tests -v
```

## License

MIT License — Copyright (c) 2026 [jaychouya](https://github.com/jaychouya)
