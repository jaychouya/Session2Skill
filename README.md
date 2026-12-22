<div align="center">

# Session2Skill

**Procedural Memory Engine for AI Coding Agents**  
*Stop re-teaching your agent the same debugging workflow twice. Automatically distill real Claude Code / Cursor troubleshooting sessions into deduplicated, secret-redacted `SKILL.md` playbooks.*

[![CI](https://github.com/jaychouya/Session2Skill/actions/workflows/ci.yml/badge.svg)](https://github.com/jaychouya/Session2Skill/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10+-3776AB.svg)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero%20(stdlib)-10b981.svg)](#quick-start)
[![MCP Native](https://img.shields.io/badge/MCP-5%20Stdio%20Tools-8b5cf6.svg)](#mcp-server-claude-code--cursor)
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

| Capability | Naive Prompt Wrapper | **Session2Skill v0.2** |
| :--- | :---: | :---: |
| `tool_use_id` Error Pairing | ❌ Mixes dead-ends into steps | ✅ Separates failed commands into Pitfalls |
| Struggle-to-Resolution Signal Scorer (`0-100`) | ❌ Dumps all chats | ✅ Filters chitchat & unresolved dead-ends |
| Pre-LLM Secret & PII Redaction Firewall | ❌ Leaks `.env` / keys | ✅ Masks `sk-*`, `ghp_*`, DB URIs, emails, paths |
| 6-Point Skill Linter & Supply-Chain Guard | ❌ Trusts arbitrary `SKILL.md` | ✅ Blocks hidden Unicode, prompt injection, `curl \| sh` & Context Rot |
| Anti-Skill-Rot Hybrid 3-gram Section Merge | ❌ Creates duplicates | ✅ `CREATE` / section-aware `MERGE` / `SKIP` |
| One-Command Batch Harvest + Stdio MCP | ❌ Manual one-by-one | ✅ `session2skill sync --dry-run` + 5 MCP tools |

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

## Quick Start (Zero External Dependencies)

```bash
git clone https://github.com/jaychouya/Session2Skill.git
cd Session2Skill
pip install -e .
```

### 1. One-Command Batch Sync (Preview first with `--dry-run`)

```bash
# Preview what will be created, merged, or skipped across your sessions:
session2skill sync examples --target claude --dry-run

# Harvest & install into Claude Code (.claude/skills/) or Cursor (.cursor/rules/*.mdc):
session2skill sync examples --target claude
session2skill sync examples --target cursor
```

### 2. Audit any existing `SKILL.md` / `.mdc` for bloat, secrets & prompt injection

```bash
session2skill lint .claude/skills
# Checks YAML frontmatter, token budget (<1200 tok), secret leaks,
# hidden zero-width Unicode spoofing, and unsafe shell / prompt-injection patterns.
```

### 3. Scan or Distill a single session (`$0` offline OR `--llm`)

```bash
# Zero-cost offline deterministic distillation:
session2skill distill examples/claude_code_debugging_session.jsonl

# Optional: refine with any OpenAI-compatible model (DeepSeek / OpenAI / Qwen / Ollama):
export SESSION2SKILL_API_KEY="sk-..."
session2skill distill examples/claude_code_debugging_session.jsonl --llm --model deepseek-chat
```

### 3. Install with Anti-Skill-Rot Dedup (`CREATE` / `MERGE` / `SKIP`)

```bash
# Install into Claude Code (.claude/skills/<slug>/SKILL.md)
session2skill install examples/claude_code_debugging_session.jsonl --target claude

# Or convert & install directly into Cursor (.cursor/rules/<slug>.mdc)
session2skill install examples/claude_code_debugging_session.jsonl --target cursor

# Supported targets: claude | cursor | windsurf | antigravity
```

### 4. Auto-scan when a Claude Code session ends (Stop Hook)

```bash
session2skill hook --project-dir .
# Safely adds a non-destructive Stop hook into .claude/settings.local.json
```

---

## MCP Server (Claude Code / Cursor)

Session2Skill ships with a **pure Python stdlib JSON-RPC 2.0 stdio MCP server** exposing 4 live tools (`scan_sessions`, `distill_session`, `check_skill_overlap`, `install_skill`).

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
