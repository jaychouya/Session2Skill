"""Occam's Razor CLI for Session2Skill.

One default command handles 90% of usage safely (dry-run by default):
    session2skill [paths...]                  # Preview harvest plan (dry-run)
    session2skill [paths...] --apply          # Distill, redact, lint, dedup & install

Three focused utility verbs cover the rest:
    session2skill lint <path>                 # 6-point quality & prompt-injection audit
    session2skill hook                        # Wire Claude Code Stop hook
    session2skill mcp                         # Run zero-dependency stdio MCP server

Legacy explicit verbs (`scan`, `distill`, `install`, `sync`) remain supported.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from session2skill import __version__
from session2skill.distiller import distill_session
from session2skill.installer import VALID_TARGETS, install_skill_draft, write_claude_hook
from session2skill.linter import lint_skill_markdown
from session2skill.mcp_server import serve_stdio
from session2skill.parsers import discover_session_files, parse_session_file
from session2skill.scorer import score_session

SUBCOMMANDS = {"lint", "hook", "mcp", "scan", "distill", "install", "sync"}


def _run_harvest(
    *,
    paths: list[str],
    target: str,
    project_dir: str,
    min_score: int,
    limit: int,
    use_llm: bool,
    base_url: str | None,
    model: str | None,
    apply_changes: bool,
    as_json: bool,
) -> int:
    files = discover_session_files(paths or None, limit=limit)
    summary = {"CREATE": 0, "MERGE": 0, "SKIP": 0, "LOW_SIGNAL": 0}
    records = []
    total_raw_tok = 0
    total_skill_tok = 0

    for f in files:
        trace = parse_session_file(f)
        sc = score_session(trace, min_score=min_score)
        if not sc.worth_distilling:
            summary["LOW_SIGNAL"] += 1
            records.append({"file": f.name, "score": sc.total, "action": "LOW_SIGNAL", "path": ""})
            continue
        draft, _ = distill_session(trace, use_llm=use_llm, base_url=base_url, model=model)
        decision, dest = install_skill_draft(
            draft,
            project_dir=project_dir,
            target=target,
            dry_run=not apply_changes,
        )
        summary[decision.action] = summary.get(decision.action, 0) + 1
        total_raw_tok += draft.raw_tokens
        total_skill_tok += draft.skill_tokens
        records.append(
            {
                "file": f.name,
                "slug": draft.slug,
                "score": sc.total,
                "action": decision.action,
                "reason": decision.reason,
                "path": str(dest) if dest else "",
                "redacted": draft.redacted_count,
                "raw_tokens": draft.raw_tokens,
                "skill_tokens": draft.skill_tokens,
            }
        )

    saved_pct = round((1 - total_skill_tok / total_raw_tok) * 100, 1) if total_raw_tok > 0 else 0.0

    if as_json:
        print(
            json.dumps(
                {
                    "applied": apply_changes,
                    "dry_run": not apply_changes,
                    "target": target,
                    "summary": summary,
                    "tokens": {"raw": total_raw_tok, "skill": total_skill_tok, "saved_pct": saved_pct},
                    "items": records,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if not records:
        print("No sessions found. Try: `session2skill examples` or pass a session path.")
        return 0

    mode_tag = "[APPLIED]" if apply_changes else "[DRY-RUN]"
    print(
        f"{mode_tag} Session2Skill ({target}) - "
        f"CREATE={summary['CREATE']} | MERGE={summary['MERGE']} | SKIP={summary['SKIP']} | LOW_SIGNAL={summary['LOW_SIGNAL']}"
    )
    if total_raw_tok > 0:
        print(f"          Context compression: ~{total_raw_tok} -> ~{total_skill_tok} tokens ({saved_pct}% saved)")
    print()
    for rec in records:
        suffix = f" -> {rec['path']}" if rec["path"] else ""
        red = f" (redacted {rec['redacted']})" if rec.get("redacted") else ""
        print(f"  [{rec['action']:10s}] score={rec['score']:3d} | {rec['file']}{suffix}{red}")
    if not apply_changes and (summary["CREATE"] or summary["MERGE"]):
        print("\nRun again with `--apply` to write these skills.")
    return 0


def _cmd_scan(args: argparse.Namespace) -> int:
    files = discover_session_files(args.paths or None, limit=args.limit)
    rows = [(f, parse_session_file(f)) for f in files]
    scored = [(f, t, score_session(t, min_score=args.min_score)) for f, t in rows]
    scored.sort(key=lambda item: item[2].total, reverse=True)

    if args.json:
        payload = [
            {
                "path": str(f),
                "format": t.source_format,
                "score": sc.total,
                "worth_distilling": sc.worth_distilling,
                "struggle_to_fix": sc.struggle_to_fix,
                "errors": sc.error_count,
                "commands": sc.command_count,
                "reasons": sc.reasons,
            }
            for f, t, sc in scored
        ]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    for f, _, sc in scored:
        badge = "[DISTILL]" if sc.worth_distilling else "[SKIP]   "
        print(f"  {badge} score={sc.total:3d}/100 | cmds={sc.command_count:2d} | {f.name}")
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
        print(f"Distilled `{draft.slug}` (score={sc.total}/100, redacted={draft.redacted_count}) -> {out_path}")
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
        print(f"Skipped `{trace.session_id}` (score={sc.total}/100). Pass --force to override.")
        return 0

    decision, dest = install_skill_draft(
        draft,
        project_dir=args.project_dir,
        target=args.target,
        force=args.force,
        dry_run=args.dry_run,
    )
    if args.json:
        print(json.dumps({"decision": asdict(decision), "path": str(dest) if dest else "", "redacted": draft.redacted_count}, ensure_ascii=False, indent=2))
        return 0
    print(f"[{decision.action}] {decision.reason}" + (f"\n  Target ({args.target}): {dest}" if dest else ""))
    return 0


def _cmd_lint(args: argparse.Namespace) -> int:
    target = Path(args.path)
    if not target.exists():
        print(f"Path not found: {target}")
        return 1
    files = [target] if target.is_file() else [p for p in target.rglob("*") if p.is_file() and p.suffix.lower() in (".md", ".mdc")]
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


def _build_default_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="session2skill",
        description="Distill AI coding sessions into redacted, linted, deduplicated SKILL.md playbooks (dry-run by default).",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("paths", nargs="*", help="Session files or folders (default: auto-discover local agent logs)")
    p.add_argument("--apply", action="store_true", help="Write CREATE/MERGE changes to disk (default is dry-run)")
    p.add_argument("--dry-run", action="store_true", help="Explicitly preview without writing (default)")
    p.add_argument("--target", choices=VALID_TARGETS, default="claude", help="Target IDE/agent (default: claude)")
    p.add_argument("--project-dir", default=".", help="Project root directory (default: .)")
    p.add_argument("--min-score", type=int, default=45, help="Minimum procedural score (default: 45)")
    p.add_argument("--limit", type=int, default=20, help="Max recent sessions to inspect")
    p.add_argument("--llm", action="store_true", help="Refine drafts via OpenAI-compatible LLM")
    p.add_argument("--base-url", help="OpenAI-compatible API base URL")
    p.add_argument("--model", help="Model name for --llm mode")
    p.add_argument("--json", action="store_true", help="Output structured JSON")
    return p


def _build_subcommand_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="session2skill")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_lint = sub.add_parser("lint", help="Audit SKILL.md / .mdc files for quality, bloat, secrets & prompt injection")
    p_lint.add_argument("path")
    p_lint.add_argument("--json", action="store_true")
    p_lint.set_defaults(func=_cmd_lint)

    p_hook = sub.add_parser("hook", help="Install Claude Code Stop hook")
    p_hook.add_argument("--project-dir", default=".")
    p_hook.set_defaults(func=lambda a: (print(f"Installed Claude Code Stop hook into {write_claude_hook(a.project_dir)}"), 0)[1])

    p_mcp = sub.add_parser("mcp", help="Run zero-dependency JSON-RPC 2.0 stdio MCP server")
    p_mcp.set_defaults(func=lambda _a: serve_stdio())

    # Backward-compatible explicit subcommands
    p_sync = sub.add_parser("sync", help="Alias for default harvest command (applies unless --dry-run)")
    p_sync.add_argument("paths", nargs="*")
    p_sync.add_argument("--target", choices=VALID_TARGETS, default="claude")
    p_sync.add_argument("--project-dir", default=".")
    p_sync.add_argument("--min-score", type=int, default=45)
    p_sync.add_argument("--limit", type=int, default=20)
    p_sync.add_argument("--llm", action="store_true")
    p_sync.add_argument("--base-url")
    p_sync.add_argument("--model")
    p_sync.add_argument("--dry-run", action="store_true")
    p_sync.add_argument("--json", action="store_true")
    p_sync.set_defaults(
        func=lambda a: _run_harvest(
            paths=a.paths, target=a.target, project_dir=a.project_dir,
            min_score=a.min_score, limit=a.limit, use_llm=a.llm,
            base_url=a.base_url, model=a.model, apply_changes=not a.dry_run, as_json=a.json,
        )
    )

    p_scan = sub.add_parser("scan", help="Score and list sessions")
    p_scan.add_argument("paths", nargs="*")
    p_scan.add_argument("--min-score", type=int, default=45)
    p_scan.add_argument("--limit", type=int, default=20)
    p_scan.add_argument("--json", action="store_true")
    p_scan.set_defaults(func=_cmd_scan)

    p_distill = sub.add_parser("distill", help="Distill one session to stdout or file")
    p_distill.add_argument("session")
    p_distill.add_argument("--slug")
    p_distill.add_argument("--out")
    p_distill.add_argument("--llm", action="store_true")
    p_distill.add_argument("--base-url")
    p_distill.add_argument("--model")
    p_distill.set_defaults(func=_cmd_distill)

    p_inst = sub.add_parser("install", help="Distill and install one session")
    p_inst.add_argument("session")
    p_inst.add_argument("--target", choices=VALID_TARGETS, default="claude")
    p_inst.add_argument("--project-dir", default=".")
    p_inst.add_argument("--slug")
    p_inst.add_argument("--llm", action="store_true")
    p_inst.add_argument("--base-url")
    p_inst.add_argument("--model")
    p_inst.add_argument("--dry-run", action="store_true")
    p_inst.add_argument("--force", action="store_true")
    p_inst.add_argument("--json", action="store_true")
    p_inst.set_defaults(func=_cmd_install)

    return parser


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw and raw[0] in SUBCOMMANDS:
        args = _build_subcommand_parser().parse_args(raw)
        return int(args.func(args))

    args = _build_default_parser().parse_args(raw)
    return _run_harvest(
        paths=args.paths,
        target=args.target,
        project_dir=args.project_dir,
        min_score=args.min_score,
        limit=args.limit,
        use_llm=args.llm,
        base_url=args.base_url,
        model=args.model,
        apply_changes=bool(args.apply) and not bool(args.dry_run),
        as_json=args.json,
    )


if __name__ == "__main__":
    raise SystemExit(main())
