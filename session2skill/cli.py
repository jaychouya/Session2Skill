"""Command-line interface for Session2Skill."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from session2skill import __version__
from session2skill.distiller import distill_session
from session2skill.installer import VALID_TARGETS, install_skill_draft, write_claude_hook
from session2skill.mcp_server import serve_stdio
from session2skill.parsers import discover_session_files, parse_session_file
from session2skill.scorer import score_session


def _cmd_scan(args: argparse.Namespace) -> int:
    files = discover_session_files(args.paths or None, limit=args.limit)
    rows = []
    for f in files:
        trace = parse_session_file(f)
        sc = score_session(trace, min_score=args.min_score)
        rows.append((f, trace, sc))

    rows.sort(key=lambda item: item[2].total, reverse=True)

    if args.json:
        payload = [
            {
                "path": str(f),
                "format": trace.source_format,
                "score": sc.total,
                "worth_distilling": sc.worth_distilling,
                "struggle_to_fix": sc.struggle_to_fix,
                "errors": sc.error_count,
                "commands": sc.command_count,
                "reasons": sc.reasons,
            }
            for f, trace, sc in rows
        ]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if not rows:
        print("No session files found. Pass a path explicitly: `session2skill scan ./examples`")
        return 0

    print(f"Scanned {len(rows)} session(s) (threshold >= {args.min_score}):\n")
    for f, trace, sc in rows:
        badge = "[DISTILL]" if sc.worth_distilling else "[SKIP]   "
        arc = "struggle->fix" if sc.struggle_to_fix else "linear"
        print(f"  {badge} score={sc.total:3d}/100 | {arc:13s} | cmds={sc.command_count:2d} | {f.name}")
        for r in sc.reasons:
            print(f"             - {r}")
    return 0


def _cmd_distill(args: argparse.Namespace) -> int:
    trace = parse_session_file(args.session)
    draft, sc = distill_session(
        trace,
        use_llm=args.llm,
        base_url=args.base_url,
        model=args.model,
        custom_slug=args.slug,
    )
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(draft.markdown, encoding="utf-8")
        print(
            f"Distilled `{draft.slug}` (score={sc.total}/100, mode={draft.mode}, "
            f"redacted={draft.redacted_count}) -> {out_path}"
        )
    else:
        print(draft.markdown)
    return 0


def _cmd_install(args: argparse.Namespace) -> int:
    trace = parse_session_file(args.session)
    draft, sc = distill_session(
        trace,
        use_llm=args.llm,
        base_url=args.base_url,
        model=args.model,
        custom_slug=args.slug,
    )
    if not sc.worth_distilling and not args.force:
        print(
            f"Skipped `{trace.session_id}`: procedural score {sc.total}/100 is below threshold. "
            "Pass --force to distill anyway."
        )
        return 0

    decision, dest = install_skill_draft(
        draft,
        project_dir=args.project_dir,
        target=args.target,
        force=args.force,
    )
    if args.json:
        print(json.dumps({"decision": asdict(decision), "path": str(dest) if dest else "", "redacted": draft.redacted_count}, ensure_ascii=False, indent=2))
        return 0

    print(f"[{decision.action}] {decision.reason}")
    if dest:
        print(f"  Target ({args.target}): {dest}")
    if draft.redacted_count:
        print(f"  Security: redacted {draft.redacted_count} secret/PII occurrence(s) before writing.")
    return 0


def _cmd_hook(args: argparse.Namespace) -> int:
    dest = write_claude_hook(args.project_dir)
    print(f"Installed Claude Code Stop hook into {dest}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="session2skill",
        description="Procedural memory engine: distill AI troubleshooting sessions into deduplicated, redacted SKILL.md playbooks.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Scan sessions and rank by Struggle->Resolution procedural value")
    p_scan.add_argument("paths", nargs="*", help="Session files or directories (defaults to ~/.claude/projects etc.)")
    p_scan.add_argument("--min-score", type=int, default=45, help="Threshold score (default: 45)")
    p_scan.add_argument("--limit", type=int, default=20, help="Max files to inspect")
    p_scan.add_argument("--json", action="store_true", help="Output structured JSON")
    p_scan.set_defaults(func=_cmd_scan)

    p_distill = sub.add_parser("distill", help="Distill a single session into a redacted SKILL.md")
    p_distill.add_argument("session", help="Path to .jsonl or .md session log")
    p_distill.add_argument("--slug", help="Override generated skill slug")
    p_distill.add_argument("--out", help="Write SKILL.md to file instead of stdout")
    p_distill.add_argument("--llm", action="store_true", help="Refine draft via OpenAI-compatible LLM")
    p_distill.add_argument("--base-url", help="OpenAI-compatible API base URL")
    p_distill.add_argument("--model", help="Model name for --llm mode")
    p_distill.set_defaults(func=_cmd_distill)

    p_inst = sub.add_parser("install", help="Distill, dedup/merge, and install into Claude Code / Cursor / Windsurf / Antigravity")
    p_inst.add_argument("session", help="Path to .jsonl or .md session log")
    p_inst.add_argument("--target", choices=VALID_TARGETS, default="claude", help="IDE skill target (default: claude)")
    p_inst.add_argument("--project-dir", default=".", help="Project root directory (default: .)")
    p_inst.add_argument("--slug", help="Override generated skill slug")
    p_inst.add_argument("--llm", action="store_true", help="Refine draft via OpenAI-compatible LLM")
    p_inst.add_argument("--base-url", help="OpenAI-compatible API base URL")
    p_inst.add_argument("--model", help="Model name for --llm mode")
    p_inst.add_argument("--force", action="store_true", help="Bypass score threshold and dedup checks")
    p_inst.add_argument("--json", action="store_true", help="Output structured JSON")
    p_inst.set_defaults(func=_cmd_install)

    p_hook = sub.add_parser("hook", help="Install a Claude Code Stop hook for automatic end-of-session scanning")
    p_hook.add_argument("--project-dir", default=".", help="Project root directory")
    p_hook.set_defaults(func=_cmd_hook)

    p_mcp = sub.add_parser("mcp", help="Run zero-dependency JSON-RPC 2.0 stdio MCP server")
    p_mcp.set_defaults(func=lambda _args: serve_stdio())

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
