"""Stage 5: Anti-Skill-Rot Semantic Deduplication & Smart Merge Engine.

Prevents `.claude/skills/` or `.cursor/rules/` from bloating into dozens of
contradictory duplicate skills by comparing candidate drafts against existing skills:
  - similarity >= skip_threshold  -> SKIP  (already covered)
  - similarity >= merge_threshold -> MERGE (append only novel pitfalls & steps)
  - otherwise                     -> CREATE (brand-new skill)
"""

from __future__ import annotations

import re
from pathlib import Path

from session2skill.models import DedupDecision

TOKEN_RE = re.compile(r"[a-zA-Z0-9_]{2,}|[\u4e00-\u9fff]{2,}")
IGNORE_TOKENS = {
    "name", "description", "triggers", "confidence", "source_session",
    "when", "use", "verified", "procedure", "pitfalls", "avoid", "verification",
    "skill", "bash", "this", "with", "that", "from", "should",
}


def _tokenize(text: str) -> set[str]:
    return {t for t in TOKEN_RE.findall(text.lower()) if t not in IGNORE_TOKENS}


def jaccard_similarity(text_a: str, text_b: str) -> float:
    toks_a = _tokenize(text_a)
    toks_b = _tokenize(text_b)
    if not toks_a or not toks_b:
        return 0.0
    inter = len(toks_a & toks_b)
    union = len(toks_a | toks_b)
    return round(inter / union, 3)


def _extract_bullets(markdown: str) -> list[str]:
    items: list[str] = []
    for line in markdown.splitlines():
        stripped = line.strip()
        if re.match(r"^(?:[-*]|\d+\.)\s+", stripped):
            items.append(stripped)
    return items


def merge_skill_markdown(existing_md: str, incoming_md: str, source_tag: str = "") -> str:
    """Append only non-duplicate bullets from incoming_md into existing_md."""
    existing_lower = existing_md.lower()
    novel_lines: list[str] = []
    for bullet in _extract_bullets(incoming_md):
        core = re.sub(r"^(?:[-*]|\d+\.)\s+", "", bullet).strip()
        if len(core) < 8:
            continue
        if core.lower() in existing_lower:
            continue
        # Also skip if >80% token overlap with any existing line
        if any(jaccard_similarity(core, line) >= 0.8 for line in existing_md.splitlines() if line.strip()):
            continue
        novel_lines.append(f"- {core}")

    if not novel_lines:
        return existing_md

    header = f"\n## Learned Updates ({source_tag})" if source_tag else "\n## Learned Updates"
    return existing_md.rstrip() + "\n" + header + "\n" + "\n".join(novel_lines) + "\n"


def check_overlap(
    candidate_markdown: str,
    skills_dir: str | Path,
    *,
    merge_threshold: float = 0.35,
    skip_threshold: float = 0.78,
    source_tag: str = "",
) -> DedupDecision:
    """Compare candidate SKILL.md against all existing skills in `skills_dir`."""
    root = Path(skills_dir)
    if not root.exists():
        return DedupDecision(action="CREATE", similarity=0.0, reason="Target skills directory does not exist yet.")

    existing_files = [
        p for p in root.rglob("*")
        if p.is_file() and p.suffix.lower() in (".md", ".mdc")
    ]
    if not existing_files:
        return DedupDecision(action="CREATE", similarity=0.0, reason="No existing skills found.")

    best_sim = 0.0
    best_path: Path | None = None
    best_content = ""

    for f in existing_files:
        content = f.read_text(encoding="utf-8", errors="replace")
        sim = jaccard_similarity(candidate_markdown, content)
        if sim > best_sim:
            best_sim = sim
            best_path = f
            best_content = content

    if best_path is None or best_sim < merge_threshold:
        return DedupDecision(
            action="CREATE",
            similarity=best_sim,
            reason=f"Novel procedure (max overlap {best_sim:.0%} < {merge_threshold:.0%}).",
        )

    matched_name = best_path.parent.name if best_path.name.lower() == "skill.md" else best_path.stem

    if best_sim >= skip_threshold:
        return DedupDecision(
            action="SKIP",
            similarity=best_sim,
            matched_path=str(best_path),
            matched_name=matched_name,
            reason=f"Already covered by `{matched_name}` ({best_sim:.0%} overlap >= {skip_threshold:.0%}).",
        )

    merged = merge_skill_markdown(best_content, candidate_markdown, source_tag=source_tag)
    if merged == best_content:
        return DedupDecision(
            action="SKIP",
            similarity=best_sim,
            matched_path=str(best_path),
            matched_name=matched_name,
            reason=f"Overlap with `{matched_name}` ({best_sim:.0%}) and no novel steps to add.",
        )

    return DedupDecision(
        action="MERGE",
        similarity=best_sim,
        matched_path=str(best_path),
        matched_name=matched_name,
        reason=f"Overlaps `{matched_name}` ({best_sim:.0%}) — merging novel steps/pitfalls to prevent Skill Rot.",
        merged_markdown=merged,
    )
