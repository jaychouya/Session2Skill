# Changelog

All notable changes to **Session2Skill** are documented here.

## [0.6.0] - 2026-12-22
- **Drop-In CI Quality Gate (`session2skill check`)**: Combines 6-point security/bloat linting, Trigger F1 threshold, false-trigger ceiling, and total token budget into a single non-zero-exit CI command for pull requests.
- **Native `MemoryAgent` Procedural Bridge (`--target memoryagent`)**: Exports distilled skills into `memories/procedural/<slug>.md` with `memory_type: procedural` YAML frontmatter for direct recall inside [jaychouya/MemoryAgent](https://github.com/jaychouya/MemoryAgent).
- **Staleness Detection (`list --stale-days`)**: Automatically flags aging skills (`[STALE]`) based on `updated_at` provenance.

## [0.5.0] - 2026-12-22
- **Sub-Second Trigger Precision/Recall Evaluator (`session2skill eval` + `eval_skills` MCP tool)**: `$0` deterministic evaluation of Precision, Recall, F1, and False-Trigger Rate against positive and negative probes.
- **Cross-Agent Skill Converter (`session2skill convert`)**: Ports skills cleanly across `claude`, `cursor` (`.mdc`), `hermes`, `windsurf`, and `antigravity`.
- **Zero-Config Onboarding (`session2skill init`)**: Writes `.mcp.json`, `.cursor/mcp.json`, and Claude Code Stop hooks in one command.
- **Provenance Lifecycle Tracking**: Tracks `created_at`, `updated_at`, and `merged_count` across merges.

## [0.4.0] - 2026-12-22
- **Read-Only Cursor SQLite Parser (`state.vscdb`)**: Auto-discovers and parses Cursor workspace chat history via stdlib `sqlite3`.
- **Unified `--diff` Preview & `session2skill list`**: Inspect exact line-level changes before `--apply`, and monitor installed skill health & token totals.
- **Cleaner Bilingual Distillation**: Strips conversational boilerplate from titles, deduplicates verification steps, and includes Chinese troubleshooting examples.

## [0.3.0] - 2026-12-22
- **Occam's Razor CLI**: Bare `session2skill` runs a safe dry-run harvest by default (`--apply` to write), reports context token compression %, and adds `hermes` target support.

## [0.2.0] - 2026-12-22
- **`tool_use_id` Error Pairing**: Separates failed dead-end commands strictly into Pitfalls.
- **6-Point Skill Linter & Supply-Chain Injection Guard**: Detects missing frontmatter, Context Rot bloat, leaked secrets, zero-width Unicode spoofing, prompt injection, and unsafe shell pipes.
- **Hybrid 3-Gram Section-Aware Merge**: Merges novel steps/pitfalls into matching sections.

## [0.1.0] - 2026-12-22
- Initial zero-dependency Python CLI + JSON-RPC 2.0 stdio MCP server.
