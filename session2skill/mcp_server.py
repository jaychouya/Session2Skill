"""Zero-dependency JSON-RPC 2.0 stdio MCP Server for Session2Skill.

Exposes 5 live procedural-memory & security tools to Claude Code, Cursor,
Windsurf, OpenCode, or Antigravity:
  1. scan_sessions        — Rank local sessions by Struggle->Resolution procedural value
  2. distill_session      — Redact secrets & distill a session into SKILL.md
  3. lint_skill           — Run 6-point Quality Gate & Supply-Chain Injection Guard
  4. check_skill_overlap  — Anti-Skill-Rot hybrid 3-gram dedup (CREATE / MERGE / SKIP)
  5. install_skill        — Lint, dedup/merge, and install into Claude/Cursor/Windsurf/Antigravity
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from typing import Any, TextIO

from session2skill import __version__
from session2skill.dedup import check_overlap
from session2skill.distiller import distill_session
from session2skill.evaluator import evaluate_skill_triggers
from session2skill.installer import VALID_TARGETS, install_skill_draft
from session2skill.linter import lint_skill_markdown
from session2skill.models import SkillDraft
from session2skill.parsers import discover_session_files, parse_session_file
from session2skill.scorer import score_session

TOOLS_SPEC = [
    {
        "name": "scan_sessions",
        "description": "Scan local Claude Code / Codex / Markdown sessions and rank them by procedural value (Struggle -> Verified Fix score).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Optional directory or file path to scan. Defaults to local agent session folders."},
                "min_score": {"type": "integer", "description": "Minimum procedural score (0-100) to mark as worth distilling.", "default": 45},
                "limit": {"type": "integer", "description": "Maximum number of recent files to inspect.", "default": 20},
            },
        },
    },
    {
        "name": "distill_session",
        "description": "Redact secrets/PII, prune dead-end failures, and distill a session log into a structured SKILL.md playbook.",
        "inputSchema": {
            "type": "object",
            "required": ["session_path"],
            "properties": {
                "session_path": {"type": "string", "description": "Path to a .jsonl or .md session transcript."},
                "use_llm": {"type": "boolean", "description": "Refine draft via OpenAI-compatible LLM (uses env API key).", "default": False},
                "slug": {"type": "string", "description": "Optional custom skill slug name."},
            },
        },
    },
    {
        "name": "lint_skill",
        "description": "Audit any SKILL.md or .mdc file for YAML validity, context-rot token bloat, secret leaks, hidden zero-width Unicode, and prompt-injection / unsafe shell patterns.",
        "inputSchema": {
            "type": "object",
            "required": ["skill_markdown"],
            "properties": {
                "skill_markdown": {"type": "string", "description": "Full Markdown text of the skill to lint."},
            },
        },
    },
    {
        "name": "check_skill_overlap",
        "description": "Check whether a candidate SKILL.md overlaps existing skills to prevent Skill Rot (returns CREATE, MERGE, or SKIP).",
        "inputSchema": {
            "type": "object",
            "required": ["skill_markdown", "skills_dir"],
            "properties": {
                "skill_markdown": {"type": "string", "description": "Candidate SKILL.md text."},
                "skills_dir": {"type": "string", "description": "Target directory containing existing skills."},
            },
        },
    },
    {
        "name": "eval_skills",
        "description": "Evaluate installed skills for Trigger Precision, Recall, F1 & False-Trigger Rate against positive and negative probes ($0, sub-second).",
        "inputSchema": {
            "type": "object",
            "required": ["skills_dir"],
            "properties": {
                "skills_dir": {"type": "string", "description": "Directory containing installed SKILL.md / .mdc files."},
                "sessions_dir": {"type": "string", "description": "Optional directory of session files to derive real probes."},
                "threshold": {"type": "number", "default": 0.35},
            },
        },
    },
    {
        "name": "install_skill",
        "description": "Lint, dedup/merge, and install a distilled SKILL.md into Claude Code, Cursor (.mdc), Windsurf, or Antigravity.",
        "inputSchema": {
            "type": "object",
            "required": ["slug", "skill_markdown"],
            "properties": {
                "slug": {"type": "string", "description": "Skill slug identifier (e.g. fix-docker-postgres)."},
                "skill_markdown": {"type": "string", "description": "Full SKILL.md markdown content."},
                "target": {"type": "string", "enum": list(VALID_TARGETS), "default": "claude"},
                "project_dir": {"type": "string", "default": "."},
                "force": {"type": "boolean", "default": False},
                "dry_run": {"type": "boolean", "default": False},
            },
        },
    },
]


def dispatch_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "scan_sessions":
        path_arg = arguments.get("path")
        min_score = int(arguments.get("min_score", 45))
        limit = int(arguments.get("limit", 20))
        files = discover_session_files([path_arg] if path_arg else None, limit=limit)
        results = []
        for f in files:
            try:
                trace = parse_session_file(f)
                sc = score_session(trace, min_score=min_score)
                results.append(
                    {
                        "path": str(f),
                        "session_id": trace.session_id,
                        "format": trace.source_format,
                        "score": sc.total,
                        "worth_distilling": sc.worth_distilling,
                        "struggle_to_fix": sc.struggle_to_fix,
                        "errors": sc.error_count,
                        "commands": sc.command_count,
                        "reasons": sc.reasons,
                    }
                )
            except Exception as exc:
                results.append({"path": str(f), "error": str(exc)})
        results.sort(key=lambda r: r.get("score", -1), reverse=True)
        return {"scanned": len(results), "sessions": results}

    if name == "distill_session":
        trace = parse_session_file(arguments["session_path"])
        draft, val_score = distill_session(
            trace,
            use_llm=bool(arguments.get("use_llm", False)),
            custom_slug=arguments.get("slug"),
        )
        lint = lint_skill_markdown(draft.markdown)
        return {"draft": asdict(draft), "value_score": asdict(val_score), "lint": asdict(lint)}

    if name == "lint_skill":
        report = lint_skill_markdown(str(arguments["skill_markdown"]))
        return asdict(report)

    if name == "check_skill_overlap":
        decision = check_overlap(arguments["skill_markdown"], arguments["skills_dir"])
        return asdict(decision)

    if name == "eval_skills":
        rep = evaluate_skill_triggers(
            arguments["skills_dir"],
            arguments.get("sessions_dir"),
            threshold=float(arguments.get("threshold", 0.35)),
        )
        return asdict(rep)

    if name == "install_skill":
        slug = str(arguments["slug"])
        md = str(arguments["skill_markdown"])
        draft = SkillDraft(
            slug=slug,
            name=slug.replace("-", " ").title(),
            description=f"Installed skill: {slug}",
            triggers=[slug],
            confidence=0.85,
            source_session="mcp",
            markdown=md,
        )
        decision, dest = install_skill_draft(
            draft,
            project_dir=arguments.get("project_dir", "."),
            target=arguments.get("target", "claude"),
            force=bool(arguments.get("force", False)),
            dry_run=bool(arguments.get("dry_run", False)),
        )
        return {
            "decision": asdict(decision),
            "installed_path": str(dest) if dest else "",
        }

    raise ValueError(f"Unknown tool: {name}")


def handle_rpc_request(req: dict[str, Any]) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 message and return a response dict (or None for notifications)."""
    method = req.get("method", "")
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "notifications/initialized" or req_id is None:
        return None

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "session2skill", "version": __version__},
            },
        }

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SPEC}}

    if method == "tools/call":
        tool_name = str(params.get("name", ""))
        tool_args = params.get("arguments") or {}
        try:
            payload = dispatch_tool(tool_name, tool_args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Error: {exc}"}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio(stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> int:
    """Run newline-delimited JSON-RPC 2.0 MCP loop over stdio."""
    for raw in stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
            stdout.write(json.dumps(err) + "\n")
            stdout.flush()
            continue
        resp = handle_rpc_request(req)
        if resp is not None:
            stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0
