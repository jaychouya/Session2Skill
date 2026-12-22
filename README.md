<div align="center">

# Session2Skill

**Procedural Memory Engine for AI Coding Agents**  
*Stop re-teaching your agent the same debugging workflow twice. Automatically distill real Claude Code / Cursor troubleshooting sessions into deduplicated, secret-redacted `SKILL.md` playbooks.*

[![CI](https://github.com/jaychouya/Session2Skill/actions/workflows/ci.yml/badge.svg)](https://github.com/jaychouya/Session2Skill/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10+-blue.svg)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero_stdlib_only-brightgreen.svg)](#quick-start)
[![MCP Server](https://img.shields.io/badge/MCP-6_Stdio_Tools-purple.svg)](#mcp-server-claude-code--cursor)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

[English](./README.md) · [简体中文](./README_CN.md) · [Changelog](./CHANGELOG.md) · [Companion: MemoryAgent](https://github.com/jaychouya/MemoryAgent)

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

| Project | Best At | Friction / Trade-off | **Session2Skill v0.5** |
| :--- | :--- | :--- | :--- |
| **[NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent)** | Built-in self-evolving agent runtime | Requires switching to the full Hermes runtime | Works alongside **any** agent (**Claude Code · Cursor `state.vscdb` · Hermes · Windsurf · Antigravity**) + `merged_count` lifecycle tracking |
| **[sybil-solutions/skill-distill](https://github.com/sybil-solutions/skill-distill)** | Teacher–student tmux skill eval loops | Heavy setup (tmux + frontier teacher + student API cost) | **Zero deps · `$0` offline distillation + sub-second Trigger Precision/Recall `eval`** (or optional `--llm`) |
| **[alirezarezvani/claude-skills](https://github.com/alirezarezvani/claude-skills)** | Cross-agent skill conversion & registry | Converts existing skills; doesn't mine raw debug logs | **Both** mines raw logs (`tool_use_id` error pairing) **AND** converts across hosts (`session2skill convert --from claude --to cursor`) |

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

> One command · Safe dry-run by default · Auto-discovers **Claude Code** (`~/.claude/projects`) & **Cursor** (`state.vscdb`) · Zero external dependencies

```bash
# Option A: 1-line install directly from GitHub
pip install git+https://github.com/jaychouya/Session2Skill.git

# Option B: Zero-install run with uvx
uvx --from git+https://github.com/jaychouya/Session2Skill.git session2skill --diff

# 1. Preview what will be distilled, redacted & merged (safe dry-run + unified diff):
session2skill examples --diff

# 2. Actually write skills (also prints context token compression %):
session2skill examples --apply --target claude
# Supported targets: claude | cursor (.mdc) | hermes | windsurf | antigravity | memoryagent
```

### Power Commands (Zero Config · Eval · CI Gate · Cross-Agent Bridge)

```bash
# 1-command onboarding: writes .mcp.json, .cursor/mcp.json & Claude Stop hook:
session2skill init --target all

# Drop-in CI gate (exits non-zero on prompt injection, secret leak, bloat, or low Trigger F1):
session2skill check --target claude --sessions-dir examples --min-f1 0.80

# Export procedural memories natively into jaychouya/MemoryAgent (memories/procedural/*.md):
session2skill examples --apply --target memoryagent

# Port skills across agent hosts (claude <-> cursor <-> hermes <-> windsurf <-> memoryagent):
session2skill convert --from claude --to cursor

# View health table (lint score, merges, stale >90d & token budget):
session2skill list --target claude
```

---

## MCP Server (Claude Code / Cursor)

Session2Skill ships with a **pure Python stdlib JSON-RPC 2.0 stdio MCP server** exposing **6 live tools** (`scan_sessions`, `distill_session`, `lint_skill`, `check_skill_overlap`, `eval_skills`, `install_skill`).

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
