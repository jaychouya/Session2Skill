"""Occam's Razor CLI for Session2Skill v0.4.

One default command handles 90% of usage safely (dry-run by default):
    session2skill [paths...]                  # Preview harvest plan (dry-run)
    session2skill [paths...] --diff           # Inspect exact unified diff before writing
    session2skill [paths...] --apply          # Distill, redact, lint, dedup & install

Four focused utility verbs cover the rest:
    session2skill list                        # Health table of installed skills (lint + tokens)
    session2skill lint <path>                 # 6-point quality & prompt-injection audit
    session2skill hook                        # Wire Claude Code Stop hook
    session2skill mcp                         # Run zero-dependency stdio MCP server
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path

from session2skill import __version__
from session2skill.distiller import distill_session
from session2skill.evaluator import evaluate_skill_triggers
from session2skill.installer import (
    VALID_TARGETS,
    convert_skills_across_targets,
    install_skill_draft,
    onboard_project,
    target_skills_root,
    write_claude_hook,
)
from session2skill.linter import lint_skill_markdown
from session2skill.mcp_server import serve_stdio
from session2skill.parsers import default_session_roots, discover_session_files, parse_session_file
from session2skill.scorer import score_session

SUBCOMMANDS = {"init", "list", "lint", "eval", "check", "convert", "hook", "mcp", "scan", "distill", "install", "sync"}


def _build_unified_diff(dest: Path, proposed_text: str) -> str:
    old_lines = dest.read_text(encoding="utf-8", errors="replace").splitlines() if dest.exists() else []
    new_lines = proposed_text.splitlines()
    from_label = str(dest) if dest.exists() else "/dev/null"
    diff = difflib.unified_diff(old_lines, new_lines, fromfile=from_label, tofile=str(dest), lineterm="")
    return "\n".join(diff)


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
    show_diff: bool,
    as_json: bool,
) -> int:
    files = discover_session_files(paths or None, limit=limit)
    summary = {"CREATE": 0, "MERGE": 0, "SKIP": 0, "LOW_SIGNAL": 0}
    records = []
    diffs: list[tuple[str, str]] = []
    total_raw_tok = 0
    total_skill_tok = 0

    for f in files:
        trace = parse_session_file(f)
        sc = score_session(trace, min_score=min_score)
        if not sc.worth_distilling:
            summary["LOW_SIGNAL"] += 1
            records.append({"file": f.name, "format": trace.source_format, "score": sc.total, "action": "LOW_SIGNAL", "path": ""})
            continue

        draft, _ = distill_session(trace, use_llm=use_llm, base_url=base_url, model=model)
        # Capture pre-write diff if requested before modifying disk
        pre_decision, pre_dest = install_skill_draft(draft, project_dir=project_dir, target=target, dry_run=True)
        diff_text = ""
        if show_diff and pre_dest is not None and pre_decision.action in ("CREATE", "MERGE"):
            proposed = pre_decision.merged_markdown if pre_decision.action == "MERGE" else draft.markdown
            diff_text = _build_unified_diff(pre_dest, proposed)

        if apply_changes:
            decision, dest = install_skill_draft(draft, project_dir=project_dir, target=target, dry_run=False)
        else:
            decision, dest = pre_decision, pre_dest

        summary[decision.action] = summary.get(decision.action, 0) + 1
        total_raw_tok += draft.raw_tokens
        total_skill_tok += draft.skill_tokens
        if diff_text:
            diffs.append((f.name, diff_text))
        records.append(
            {
                "file": f.name,
                "format": trace.source_format,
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
        checked = ", ".join(str(r) for r in default_session_roots()) or "~/.claude/projects, Cursor workspaceStorage"
        print(f"No sessions found (checked: {checked}).")
        print("Try: `session2skill examples --diff` or pass a path to your .jsonl / .md / state.vscdb file.")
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

    if diffs:
        print("\n--- Proposed SKILL Diff ---")
        for fname, dtext in diffs:
            print(f"\n# Source: {fname}")
            print(dtext)

    if not apply_changes and (summary["CREATE"] or summary["MERGE"]):
        hint = "--apply" if show_diff else "--diff` to inspect changes or `--apply"
        print(f"\nRun again with `{hint}` to write these skills.")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    """List installed skills in the project with lint health, token cost & triggers."""
    root = Path(args.path) if args.path else target_skills_root(args.project_dir, args.target)
    if not root.exists():
        print(f"No skills directory found at {root}. Run `session2skill --apply --target {args.target}` first.")
        return 0

    files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in (".md", ".mdc"))
    if not files:
        print(f"No installed skills in {root}.")
        return 0

    rows = []
    total_tokens = 0
    for f in files:
        text = f.read_text(encoding="utf-8", errors="replace")
        rep = lint_skill_markdown(text)
        total_tokens += rep.est_tokens
        name = f.parent.name if f.name.lower() == "skill.md" else f.stem
        desc_m = re.search(r'(?m)^description\s*:\s*"?([^"\n]+)"?', text)
        desc = desc_m.group(1).strip() if desc_m else ""
        mc_m = re.search(r"(?m)^merged_count\s*:\s*(\d+)", text)
        upd_m = re.search(r"(?m)^updated_at\s*:\s*(\S+)", text)
        upd_str = upd_m.group(1) if upd_m else ""
        is_stale = False
        if upd_str:
            try:
                age_days = (date.today() - date.fromisoformat(upd_str[:10])).days
                is_stale = age_days > args.stale_days
            except ValueError:
                is_stale = False
        rows.append(
            {
                "name": name,
                "status": rep.status,
                "score": rep.score,
                "tokens": rep.est_tokens,
                "merged_count": int(mc_m.group(1)) if mc_m else 1,
                "updated_at": upd_str,
                "stale": is_stale,
                "path": str(f),
                "description": desc,
            }
        )

    if args.json:
        print(json.dumps({"root": str(root), "count": len(rows), "total_tokens": total_tokens, "skills": rows}, ensure_ascii=False, indent=2))
        return 0

    print(f"Installed skills in {root} ({len(rows)} skill(s), ~{total_tokens} tokens total):\n")
    for r in rows:
        stale_tag = " [STALE]" if r["stale"] else ""
        meta_bits = f"x{r['merged_count']}" + (f" | {r['updated_at']}" if r["updated_at"] else "")
        print(f"  [{r['status']:4s}] {r['score']:3d}/100 | ~{r['tokens']:4d} tok | {meta_bits:15s} | {r['name']}{stale_tag}")
        if r["description"]:
            print(f"         {r['description'][:95]}")
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    """CI quality gate: combines 6-point security/bloat lint + Trigger Precision/Recall F1 gate."""
    skills_root = Path(args.skills_dir) if args.skills_dir else target_skills_root(args.project_dir, args.target)
    if not skills_root.exists():
        print(f"[FAIL] Skills directory not found: {skills_root}")
        return 1

    files = sorted(p for p in skills_root.rglob("*") if p.is_file() and p.suffix.lower() in (".md", ".mdc"))
    lint_fails = []
    total_tokens = 0
    for f in files:
        rep = lint_skill_markdown(f.read_text(encoding="utf-8", errors="replace"))
        total_tokens += rep.est_tokens
        if rep.status == "FAIL":
            lint_fails.append({"path": str(f), "codes": [i.code for i in rep.issues if i.severity == "error"]})

    eval_rep = evaluate_skill_triggers(skills_root, args.sessions_dir, threshold=args.threshold)
    passed = (
        len(lint_fails) == 0
        and eval_rep.f1 >= args.min_f1
        and eval_rep.false_trigger_rate <= args.max_false_trigger
        and total_tokens <= args.max_total_tokens
    )

    if args.json:
        print(
            json.dumps(
                {
                    "passed": passed,
                    "skills": len(files),
                    "total_tokens": total_tokens,
                    "lint_fails": lint_fails,
                    "eval": asdict(eval_rep),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if passed else 1

    verdict = "PASS" if passed else "FAIL"
    print(
        f"[{verdict}] Session2Skill CI Gate ({len(files)} skill(s), ~{total_tokens}/{args.max_total_tokens} tok)\n"
        f"  Lint errors: {len(lint_fails)} | Trigger F1: {eval_rep.f1:.1%} (min {args.min_f1:.0%}) | "
        f"False-Trigger: {eval_rep.false_trigger_rate:.1%} (max {args.max_false_trigger:.0%})"
    )
    for lf in lint_fails:
        print(f"  [LINT FAIL] {lf['path']}: {', '.join(lf['codes'])}")
    return 0 if passed else 1


def _cmd_init(args: argparse.Namespace) -> int:
    """One-command zero-config onboarding: writes .mcp.json, .cursor/mcp.json & Claude Stop hook."""
    written = onboard_project(args.project_dir, target=args.target)
    if args.json:
        print(json.dumps({"written": [str(p) for p in written]}, ensure_ascii=False, indent=2))
        return 0
    print(f"Session2Skill onboarded ({args.target}):")
    for p in written:
        print(f"  + {p}")
    return 0


def _cmd_convert(args: argparse.Namespace) -> int:
    """Cross-agent skill converter (e.g. claude -> cursor / hermes / windsurf / antigravity)."""
    results = convert_skills_across_targets(
        project_dir=args.project_dir,
        source_target=args.source,
        dest_target=args.dest,
        dry_run=args.dry_run,
    )
    if args.json:
        print(json.dumps({"from": args.source, "to": args.dest, "dry_run": args.dry_run, "items": results}, ensure_ascii=False, indent=2))
        return 0
    if not results:
        print(f"No skills found in `{args.source}` target under {args.project_dir}.")
        return 0
    tag = "[DRY-RUN] " if args.dry_run else ""
    print(f"{tag}Converted {len(results)} skill(s) from `{args.source}` -> `{args.dest}`:\n")
    for r in results:
        print(f"  [{r['action']:6s}] {r['slug']}" + (f" -> {r['dest']}" if r["dest"] else ""))
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    """Sub-second deterministic Trigger Precision / Recall / F1 evaluation."""
    skills_root = Path(args.skills_dir) if args.skills_dir else target_skills_root(args.project_dir, args.target)
    rep = evaluate_skill_triggers(skills_root, args.sessions_dir, threshold=args.threshold)
    if args.json:
        print(json.dumps(asdict(rep), ensure_ascii=False, indent=2))
        return 0
    print(
        f"Trigger Eval ({rep.skills_count} skill(s) | {rep.positive_probes} pos, {rep.negative_probes} neg probes):\n"
        f"  Precision={rep.precision:.1%} | Recall={rep.recall:.1%} | F1={rep.f1:.1%} | False-Trigger={rep.false_trigger_rate:.1%}\n"
    )
    for pr in rep.probes:
        matched = ", ".join(pr.matched_skills) if pr.matched_skills else "none"
        print(f"  [{pr.outcome}] score={pr.top_score:.2f} | matched={matched} | {pr.query[:75]}")
    return 0


def _cmd_scan(args: argparse.Namespace) -> int:
    files = discover_session_files(args.paths or None, limit=args.limit)
    scored = [(f, t, score_session(t, min_score=args.min_score)) for f in files for t in [parse_session_file(f)]]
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

    for f, t, sc in scored:
        badge = "[DISTILL]" if sc.worth_distilling else "[SKIP]   "
        print(f"  {badge} score={sc.total:3d}/100 | {t.source_format:12s} | cmds={sc.command_count:2d} | {f.name}")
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
    p.add_argument("paths", nargs="*", help="Session files or folders (default: auto-discover Claude Code, Cursor, Codex & Hermes)")
    p.add_argument("--diff", action="store_true", help="Print unified diff of proposed CREATE/MERGE skill changes")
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

    p_init = sub.add_parser("init", help="Zero-config onboard: wire MCP server + Claude Code Stop hook")
    p_init.add_argument("--target", choices=("claude", "cursor", "all"), default="all")
    p_init.add_argument("--project-dir", default=".")
    p_init.add_argument("--json", action="store_true")
    p_init.set_defaults(func=_cmd_init)

    p_list = sub.add_parser("list", help="Show health table of installed skills (lint score, merges, staleness & token budget)")
    p_list.add_argument("path", nargs="?", help="Optional explicit skills directory")
    p_list.add_argument("--target", choices=VALID_TARGETS, default="claude")
    p_list.add_argument("--project-dir", default=".")
    p_list.add_argument("--stale-days", type=int, default=90, help="Flag skills older than N days as STALE (default: 90)")
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(func=_cmd_list)

    p_check = sub.add_parser("check", help="CI gate: fail non-zero on lint errors, trigger F1 drop, false triggers, or token bloat")
    p_check.add_argument("skills_dir", nargs="?", help="Optional explicit skills directory")
    p_check.add_argument("--sessions-dir", help="Optional directory of session files for trigger probes")
    p_check.add_argument("--target", choices=VALID_TARGETS, default="claude")
    p_check.add_argument("--project-dir", default=".")
    p_check.add_argument("--threshold", type=float, default=0.35)
    p_check.add_argument("--min-f1", type=float, default=0.80)
    p_check.add_argument("--max-false-trigger", type=float, default=0.10)
    p_check.add_argument("--max-total-tokens", type=int, default=8000)
    p_check.add_argument("--json", action="store_true")
    p_check.set_defaults(func=_cmd_check)

    p_eval = sub.add_parser("eval", help="Evaluate skill Trigger Precision, Recall, F1 & False-Trigger Rate ($0, <50ms)")
    p_eval.add_argument("skills_dir", nargs="?", help="Optional explicit skills directory")
    p_eval.add_argument("--sessions-dir", help="Optional directory of session files to derive positive/negative probes")
    p_eval.add_argument("--target", choices=VALID_TARGETS, default="claude")
    p_eval.add_argument("--project-dir", default=".")
    p_eval.add_argument("--threshold", type=float, default=0.35)
    p_eval.add_argument("--json", action="store_true")
    p_eval.set_defaults(func=_cmd_eval)

    p_conv = sub.add_parser("convert", help="Port skills across agent hosts (claude <-> cursor <-> hermes <-> windsurf <-> antigravity)")
    p_conv.add_argument("--from", dest="source", choices=VALID_TARGETS, required=True)
    p_conv.add_argument("--to", dest="dest", choices=VALID_TARGETS, required=True)
    p_conv.add_argument("--project-dir", default=".")
    p_conv.add_argument("--dry-run", action="store_true")
    p_conv.add_argument("--json", action="store_true")
    p_conv.set_defaults(func=_cmd_convert)

    p_lint = sub.add_parser("lint", help="Audit SKILL.md / .mdc files for quality, bloat, secrets & prompt injection")
    p_lint.add_argument("path")
    p_lint.add_argument("--json", action="store_true")
    p_lint.set_defaults(func=_cmd_lint)

    p_hook = sub.add_parser("hook", help="Install Claude Code Stop hook")
    p_hook.add_argument("--project-dir", default=".")
    p_hook.set_defaults(func=lambda a: (print(f"Installed Claude Code Stop hook into {write_claude_hook(a.project_dir)}"), 0)[1])

    p_mcp = sub.add_parser("mcp", help="Run zero-dependency JSON-RPC 2.0 stdio MCP server")
    p_mcp.set_defaults(func=lambda _a: serve_stdio())

    p_sync = sub.add_parser("sync", help="Alias for default harvest command (applies unless --dry-run)")
    p_sync.add_argument("paths", nargs="*")
    p_sync.add_argument("--target", choices=VALID_TARGETS, default="claude")
    p_sync.add_argument("--project-dir", default=".")
    p_sync.add_argument("--min-score", type=int, default=45)
    p_sync.add_argument("--limit", type=int, default=20)
    p_sync.add_argument("--llm", action="store_true")
    p_sync.add_argument("--base-url")
    p_sync.add_argument("--model")
    p_sync.add_argument("--diff", action="store_true")
    p_sync.add_argument("--dry-run", action="store_true")
    p_sync.add_argument("--json", action="store_true")
    p_sync.set_defaults(
        func=lambda a: _run_harvest(
            paths=a.paths, target=a.target, project_dir=a.project_dir,
            min_score=a.min_score, limit=a.limit, use_llm=a.llm,
            base_url=a.base_url, model=a.model, apply_changes=not a.dry_run,
            show_diff=bool(a.diff), as_json=a.json,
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
    # Prevent Windows cp1252/gbk console crashes when printing CJK/UTF-8 skill descriptions or diffs
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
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
        show_diff=bool(args.diff),
        as_json=args.json,
    )


if __name__ == "__main__":
    raise SystemExit(main())
