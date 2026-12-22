"""Stage 5: Anti-Skill-Rot Hybrid Semantic Dedup & Section-Aware Merge Engine.

Upgrades over naive word Jaccard:
  1. Hybrid similarity: 60% normalized word tokens + 40% character 3-grams
     (handles morphological variants like `postgres` <-> `postgresql`,
     `psycopg2` <-> `psycopg`, and CJK phrase overlap without external embeddings).
  2. Section-aware merge: inserts novel pitfalls into `## Pitfalls & Dead-Ends to Avoid`
     and novel procedure steps into `## Verified Procedure` instead of blindly dumping
     at the bottom of the file.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from session2skill.models import DedupDecision

TOKEN_RE = re.compile(r"[a-zA-Z0-9_]{2,}|[\u4e00-\u9fff]{2,}")
IGNORE_TOKENS = {
    "name", "description", "triggers", "confidence", "source_session",
    "when", "use", "verified", "procedure", "pitfalls", "avoid", "verification",
    "skill", "bash", "this", "with", "that", "from", "should", "dead", "ends",
}


def _strip_frontmatter(text: str) -> str:
    return re.sub(r"^---[\s\S]*?---\s*", "", text.strip(), count=1)


def _tokenize(text: str) -> set[str]:
    return {t for t in TOKEN_RE.findall(_strip_frontmatter(text).lower()) if t not in IGNORE_TOKENS}


def _char_trigrams(text: str) -> set[str]:
    cleaned = re.sub(r"\s+", " ", re.sub(r"[`#*_\-\[\](){}:.,;\"']", " ", _strip_frontmatter(text).lower())).strip()
    if len(cleaned) < 3:
        return set()
    return {cleaned[i : i + 3] for i in range(len(cleaned) - 2) if not cleaned[i : i + 3].isspace()}


def _set_jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def jaccard_similarity(text_a: str, text_b: str) -> float:
    """Hybrid token + char-3gram similarity in [0.0, 1.0]."""
    tok_sim = _set_jaccard(_tokenize(text_a), _tokenize(text_b))
    tri_sim = _set_jaccard(_char_trigrams(text_a), _char_trigrams(text_b))
    return round(0.6 * tok_sim + 0.4 * tri_sim, 3)


def _extract_section_bullets(markdown: str, heading_pattern: str) -> list[str]:
    match = re.search(rf"(?im)^##\s+[^\n]*{heading_pattern}[^\n]*\n([\s\S]*?)(?=^##\s+|\Z)", markdown)
    if not match:
        return []
    items: list[str] = []
    for line in match.group(1).splitlines():
        s = line.strip()
        if re.match(r"^(?:[-*]|\d+\.)\s+", s):
            core = re.sub(r"^(?:[-*]|\d+\.)\s+", "", s).strip()
            if len(core) >= 8:
                items.append(core)
    return items


def _is_novel(item: str, existing_md: str) -> bool:
    if item.lower() in existing_md.lower():
        return False
    for line in existing_md.splitlines():
        if line.strip() and jaccard_similarity(item, line) >= 0.78:
            return False
    return True


def _insert_into_section(existing_md: str, heading_pattern: str, additions: list[str], prefix: str = "- ") -> str:
    if not additions:
        return existing_md
    pat = re.compile(rf"(?im)(^##\s+[^\n]*{heading_pattern}[^\n]*\n[\s\S]*?)(?=^##\s+|\Z)")
    block = "\n".join(f"{prefix}{item}" for item in additions)
    if pat.search(existing_md):
        return pat.sub(lambda m: m.group(1).rstrip() + "\n" + block + "\n\n", existing_md, count=1)
    return existing_md.rstrip() + f"\n\n## Learned Additions\n{block}\n"


def _bump_frontmatter_metadata(markdown: str) -> str:
    """Increment `merged_count` and refresh `updated_at` in YAML frontmatter when merging."""
    today = date.today().isoformat()
    fm_match = re.match(r"^(---\s*\n)([\s\S]*?)(\n---)", markdown)
    if not fm_match:
        return markdown
    prefix, body, suffix = fm_match.groups()
    if re.search(r"(?m)^merged_count\s*:\s*(\d+)", body):
        body = re.sub(
            r"(?m)^(merged_count\s*:\s*)(\d+)",
            lambda m: f"{m.group(1)}{int(m.group(2)) + 1}",
            body,
            count=1,
        )
    else:
        body = body.rstrip() + "\nmerged_count: 2"
    if re.search(r"(?m)^updated_at\s*:", body):
        body = re.sub(r"(?m)^updated_at\s*:.*$", f"updated_at: {today}", body, count=1)
    else:
        body = body.rstrip() + f"\nupdated_at: {today}"
    return prefix + body + suffix + markdown[fm_match.end() :]


def merge_skill_markdown(existing_md: str, incoming_md: str, source_tag: str = "") -> str:
    """Section-aware merge: appends novel pitfalls and steps into matching sections and bumps provenance."""
    in_pitfalls = [p for p in _extract_section_bullets(incoming_md, "pitfall") if _is_novel(p, existing_md)]
    in_steps = [s for s in _extract_section_bullets(incoming_md, "procedure") if _is_novel(s, existing_md)]

    # Fallback: capture any other bullet lines not already included
    covered = set(in_pitfalls) | set(in_steps)
    extra: list[str] = []
    for line in _strip_frontmatter(incoming_md).splitlines():
        s = line.strip()
        if re.match(r"^(?:[-*]|\d+\.)\s+", s):
            core = re.sub(r"^(?:[-*]|\d+\.)\s+", "", s).strip()
            if len(core) >= 8 and core not in covered and _is_novel(core, existing_md):
                extra.append(core)

    if not in_pitfalls and not in_steps and not extra:
        return existing_md

    merged = _bump_frontmatter_metadata(existing_md)
    if in_steps:
        merged = _insert_into_section(merged, "procedure", in_steps, prefix="- ")
    if in_pitfalls:
        merged = _insert_into_section(merged, "pitfall", in_pitfalls, prefix="- ")
    if extra:
        header = f"\n## Learned Updates ({source_tag})" if source_tag else "\n## Learned Updates"
        merged = merged.rstrip() + "\n" + header + "\n" + "\n".join(f"- {e}" for e in extra) + "\n"
    return merged.rstrip() + "\n"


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
        reason=f"Overlaps `{matched_name}` ({best_sim:.0%}) — section-merging novel steps/pitfalls to prevent Skill Rot.",
        merged_markdown=merged,
    )
