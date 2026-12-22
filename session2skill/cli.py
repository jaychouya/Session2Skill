"""Command-line interface for Session2Skill."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from session2skill import __version__
from session2skill.distiller import distill_session
from session2skill.installer import VALID_TARGETS, install_skill_draft, write_claude_hook
from session2skill.linter import lint_skill_markdown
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
    lint = lint_skill_markdown(draft.markdown)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(draft.markdown, encoding="utf-8")
        print(
            f"Distilled `{draft.slug}` (score={sc.total}/100, lint={lint.status}:{lint.score}, "
            f"tokens~{lint.est_tokens}, redacted={draft.redacted_count}) -> {out_path}"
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
        dry_run=args.dry_run,
    )
    if args.json:
        print(
            json.dumps(
                {"decision": asdict(decision), "path": str(dest) if dest else "", "redacted": draft.redacted_count, "dry_run": args.dry_run},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    prefix = "[DRY-RUN] " if args.dry_run else ""
    print(f"{prefix}[{decision.action}] {decision.reason}")
    if dest:
        print(f"  Target ({args.target}): {dest}")
    if draft.redacted_count:
        print(f"  Security: redacted {draft.redacted_count} secret/PII occurrence(s) before writing.")
    return 0


def _cmd_sync(args: argparse.Namespace) -> int:
    """Batch-harvest high-value sessions into deduplicated skills in one command."""
    files = discover_session_files(args.paths or None, limit=args.limit)
    summary = {"CREATE": 0, "MERGE": 0, "SKIP": 0, "LOW_SIGNAL": 0}
    records = []

    for f in files:
        trace = parse_session_file(f)
        sc = score_session(trace, min_score=args.min_score)
        if not sc.worth_distilling:
            summary["LOW_SIGNAL"] += 1
            records.append({"file": f.name, "score": sc.total, "action": "LOW_SIGNAL", "path": ""})
            continue
        draft, _ = distill_session(trace, use_llm=args.llm, base_url=args.base_url, model=args.model)
        decision, dest = install_skill_draft(
            draft,
            project_dir=args.project_dir,
            target=args.target,
            dry_run=args.dry_run,
        )
        summary[decision.action] = summary.get(decision.action, 0) + 1
        records.append(
            {
                "file": f.name,
                "slug": draft.slug,
                "score": sc.total,
                "action": decision.action,
                "reason": decision.reason,
                "path": str(dest) if dest else "",
                "redacted": draft.redacted_count,
            }
        )

    if args.json:
        print(json.dumps({"dry_run": args.dry_run, "summary": summary, "items": records}, ensure_ascii=False, indent=2))
        return 0

    tag = "[DRY-RUN] " if args.dry_run else ""
    print(
        f"{tag}Session2Skill sync ({args.target}) — "
        f"CREATE={summary['CREATE']} | MERGE={summary['MERGE']} | SKIP={summary['SKIP']} | LOW_SIGNAL={summary['LOW_SIGNAL']}\n"
    )
    for rec in records:
        print(f"  [{rec['action']:10s}] score={rec['score']:3d} | {rec['file']}" + (f" -> {rec['path']}" if rec["path"] else ""))
    return 0


def _cmd_lint(args: argparse.Namespace) -> int:
    """Audit existing SKILL.md / .mdc files for quality, context bloat, secrets & prompt injection."""
    target = Path(args.path)
    if not target.exists():
        print(f"Path not found: {target}")
        return 1
    files = [target] if target.is_file() else [p for p in target.rglob("*") if p.is_file() and p.suffix.lower() in (".md", ".mdc")]
    if not files:
        print(f"No .md / .mdc skill files found in {target}")
        return 0

    any_fail = False
    reports = []
    for f in sorted(files):
        rep = lint_skill_markdown(f.read_text(encoding="utf-8", errors="replace"))
        if rep.status == "FAIL":
            any_fail = True
        reports.append({"path": str(f), **asdict(rep)})

    if args.json:
        print(json.dumps(reports, ensure_ascii=False, indent=2))
        return 1 if any_fail else 0

    for rep in reports:
        print(f"  [{rep['status']:4s}] score={rep['score']:3d}/100 | ~{rep['est_tokens']:4d} tok | {rep['path']}")
        for issue in rep["issues"]:
            print(f"         ({issue['severity'].upper()}) {issue['code']}: {issue['message']}")
    return 1 if any_fail else 0


def _cmd_hook(args: argparse.Namespace) -> int:
    dest = write_claude_hook(args.project_dir)
    print(f"Installed Claude Code Stop hook into {dest}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="session2skill",
        description="Procedural memory engine: distill AI troubleshooting sessions into deduplicated, redacted, linted SKILL.md playbooks.",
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

    p_inst = sub.add_parser("install", help="Lint, dedup/merge, and install a single session skill")
    p_inst.add_argument("session", help="Path to .jsonl or .md session log")
    p_inst.add_argument("--target", choices=VALID_TARGETS, default="claude", help="IDE skill target (default: claude)")
    p_inst.add_argument("--project-dir", default=".", help="Project root directory (default: .)")
    p_inst.add_argument("--slug", help="Override generated skill slug")
    p_inst.add_argument("--llm", action="store_true", help="Refine draft via OpenAI-compatible LLM")
    p_inst.add_argument("--base-url", help="OpenAI-compatible API base URL")
    p_inst.add_argument("--model", help="Model name for --llm mode")
    p_inst.add_argument("--dry-run", action="store_true", help="Preview CREATE/MERGE/SKIP without writing files")
    p_inst.add_argument("--force", action="store_true", help="Bypass score threshold, lint gate, and dedup checks")
    p_inst.add_argument("--json", action="store_true", help="Output structured JSON")
    p_inst.set_defaults(func=_cmd_install)

    p_sync = sub.add_parser("sync", help="Batch-harvest all high-value sessions into deduplicated skills")
    p_sync.add_argument("paths", nargs="*", help="Session files or directories (defaults to local agent folders)")
    p_sync.add_argument("--target", choices=VALID_TARGETS, default="claude", help="IDE skill target (default: claude)")
    p_sync.add_argument("--project-dir", default=".", help="Project root directory (default: .)")
    p_sync.add_argument("--min-score", type=int, default=45, help="Threshold score (default: 45)")
    p_sync.add_argument("--limit", type=int, default=20, help="Max files to inspect")
    p_sync.add_argument("--llm", action="store_true", help="Refine drafts via OpenAI-compatible LLM")
    p_sync.add_argument("--base-url", help="OpenAI-compatible API base URL")
    p_sync.add_argument("--model", help="Model name for --llm mode")
    p_sync.add_argument("--dry-run", action="store_true", help="Preview harvest plan without modifying files")
    p_sync.add_argument("--json", action="store_true", help="Output structured JSON")
    p_sync.set_defaults(func=_cmd_sync)

    p_lint = sub.add_parser("lint", help="Audit SKILL.md / .mdc files for quality, bloat, secrets & prompt injection")
    p_lint.add_argument("path", help="Skill file or directory to audit")
    p_lint.add_argument("--json", action="store_true", help="Output structured JSON")
    p_lint.set_defaults(func=_cmd_lint)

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
