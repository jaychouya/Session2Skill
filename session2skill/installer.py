"""Multi-target skill installer, Skill Quality Gate enforcement & Claude Code Stop-hook helper.

Targets:
  - claude      -> <project>/.claude/skills/<slug>/SKILL.md
  - cursor      -> <project>/.cursor/rules/<slug>.mdc
  - windsurf    -> <project>/.windsurf/rules/<slug>.md
  - antigravity -> <project>/.agents/skills/<slug>/SKILL.md
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from session2skill.dedup import check_overlap
from session2skill.linter import lint_skill_markdown
from session2skill.models import DedupDecision, SkillDraft

VALID_TARGETS = ("claude", "cursor", "hermes", "windsurf", "antigravity", "memoryagent")


def target_skills_root(project_dir: str | Path, target: str) -> Path:
    base = Path(project_dir)
    if target == "claude":
        return base / ".claude" / "skills"
    if target == "cursor":
        return base / ".cursor" / "rules"
    if target == "hermes":
        return base / ".hermes" / "skills"
    if target == "windsurf":
        return base / ".windsurf" / "rules"
    if target == "antigravity":
        return base / ".agents" / "skills"
    if target == "memoryagent":
        return base / "memories" / "procedural"
    raise ValueError(f"Unsupported target '{target}'. Choose from: {', '.join(VALID_TARGETS)}")


def _format_for_memoryagent(draft: SkillDraft) -> str:
    """Format distilled skill as a native MemoryAgent Markdown + YAML procedural memory card."""
    body = re.sub(r"^---[\s\S]*?---\s*", "", draft.markdown, count=1).strip()
    desc = draft.description.replace('"', "'")
    triggers_yaml = "\n".join(f"  - {t}" for t in draft.triggers) if draft.triggers else f"  - {draft.slug}"
    return "\n".join(
        [
            "---",
            f"name: {draft.slug}",
            "memory_type: procedural",
            f'description: "{desc}"',
            "triggers:",
            triggers_yaml,
            f"confidence: {draft.confidence:.2f}",
            f"source_session: {draft.source_session}",
            "---",
            "",
            body,
            "",
        ]
    )


def _format_for_cursor_mdc(draft: SkillDraft) -> str:
    """Convert standard SKILL.md into Cursor `.mdc` frontmatter format."""
    body = re.sub(r"^---[\s\S]*?---\s*", "", draft.markdown, count=1).strip()
    desc = draft.description.replace('"', "'")
    return "\n".join(
        [
            "---",
            f'description: "{desc}"',
            "alwaysApply: false",
            "---",
            "",
            body,
            "",
        ]
    )


def install_skill_draft(
    draft: SkillDraft,
    *,
    project_dir: str | Path = ".",
    target: str = "claude",
    force: bool = False,
    dry_run: bool = False,
) -> tuple[DedupDecision, Path | None]:
    """Lint, dedup/merge, and install a distilled skill safely."""
    root = target_skills_root(project_dir, target)
    if target == "cursor":
        content = _format_for_cursor_mdc(draft)
    elif target == "memoryagent":
        content = _format_for_memoryagent(draft)
    else:
        content = draft.markdown

    # Hard quality & security gate before writing anything to disk
    lint = lint_skill_markdown(content)
    if lint.status == "FAIL" and not force:
        err_codes = ", ".join(i.code for i in lint.issues if i.severity == "error")
        return (
            DedupDecision(
                action="SKIP",
                similarity=0.0,
                reason=f"Blocked by Skill Quality Gate ({err_codes}). Pass --force to override.",
            ),
            None,
        )

    if not force:
        decision = check_overlap(content, root, source_tag=draft.source_session)
    else:
        decision = DedupDecision(action="CREATE", similarity=0.0, reason="Forced create (--force).")

    if decision.action == "SKIP":
        return decision, Path(decision.matched_path) if decision.matched_path else None

    if decision.action == "MERGE" and decision.matched_path:
        dest = Path(decision.matched_path)
        if not dry_run:
            dest.write_text(decision.merged_markdown, encoding="utf-8")
        return decision, dest

    if target in ("claude", "hermes", "antigravity"):
        dest = root / draft.slug / "SKILL.md"
    elif target == "cursor":
        dest = root / f"{draft.slug}.mdc"
    else:
        dest = root / f"{draft.slug}.md"

    if not dry_run:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
    return decision, dest


def generate_claude_stop_hook_config() -> dict:
    """Return a Claude Code `.claude/settings.local.json` snippet for auto-scanning sessions."""
    return {
        "hooks": {
            "Stop": [
                {
                    "matcher": "",
                    "hooks": [
                        {
                            "type": "command",
                            "command": "session2skill --target claude --limit 3 --min-score 55",
                        }
                    ],
                }
            ]
        }
    }


def convert_skills_across_targets(
    *,
    project_dir: str | Path = ".",
    source_target: str = "claude",
    dest_target: str = "cursor",
    dry_run: bool = False,
) -> list[dict]:
    """Port and re-lint all skills from one agent host format to another (e.g. claude -> cursor/hermes)."""
    src_root = target_skills_root(project_dir, source_target)
    if not src_root.exists():
        return []
    files = sorted(p for p in src_root.rglob("*") if p.is_file() and p.suffix.lower() in (".md", ".mdc"))
    results = []
    for f in files:
        raw = f.read_text(encoding="utf-8", errors="replace")
        slug = f.parent.name if f.name.lower() == "skill.md" else f.stem
        desc_m = re.search(r'(?m)^description\s*:\s*"?([^"\n]+)"?', raw)
        desc = desc_m.group(1).strip() if desc_m else f"Converted skill: {slug}"
        # Normalize Cursor .mdc back to standard SKILL.md frontmatter when exporting out of Cursor
        if source_target == "cursor" and dest_target != "cursor":
            body = re.sub(r"^---[\s\S]*?---\s*", "", raw, count=1).strip()
            md = f'---\nname: {slug}\ndescription: "{desc}"\ntriggers:\n  - {slug}\n---\n\n{body}\n'
        else:
            md = raw
        draft = SkillDraft(
            slug=slug,
            name=slug.replace("-", " ").title(),
            description=desc,
            triggers=[slug],
            confidence=0.9,
            source_session=f"convert:{source_target}",
            markdown=md,
        )
        decision, dest = install_skill_draft(draft, project_dir=project_dir, target=dest_target, dry_run=dry_run)
        results.append(
            {
                "slug": slug,
                "action": decision.action,
                "reason": decision.reason,
                "source": str(f),
                "dest": str(dest) if dest else "",
            }
        )
    return results


def onboard_project(project_dir: str | Path = ".", *, target: str = "all") -> list[Path]:
    """One-command zero-config onboarding: wire MCP server + Claude Code Stop hook safely."""
    base = Path(project_dir)
    written: list[Path] = []
    mcp_entry = {"command": "session2skill", "args": ["mcp"]}

    def _merge_mcp(cfg_path: Path) -> None:
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        existing: dict = {}
        if cfg_path.exists():
            try:
                existing = json.loads(cfg_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                existing = {}
        existing.setdefault("mcpServers", {})
        existing["mcpServers"]["session2skill"] = mcp_entry
        cfg_path.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append(cfg_path)

    if target in ("claude", "all"):
        _merge_mcp(base / ".mcp.json")
        written.append(write_claude_hook(base))
    if target in ("cursor", "all"):
        _merge_mcp(base / ".cursor" / "mcp.json")
    return written


def write_claude_hook(project_dir: str | Path) -> Path:
    """Merge the Session2Skill Stop hook safely into `<project>/.claude/settings.local.json`."""
    settings_path = Path(project_dir) / ".claude" / "settings.local.json"
    settings_path.parent.mkdir(parents=True, exist_ok=True)

    existing: dict = {}
    if settings_path.exists():
        try:
            existing = json.loads(settings_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing = {}

    hook_cfg = generate_claude_stop_hook_config()
    existing.setdefault("hooks", {})
    existing["hooks"].setdefault("Stop", [])
    already = any("session2skill" in json.dumps(entry) for entry in existing["hooks"]["Stop"])
    if not already:
        existing["hooks"]["Stop"].extend(hook_cfg["hooks"]["Stop"])

    settings_path.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return settings_path
