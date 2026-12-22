"""Stage 4: Dual-mode SKILL.md Distiller.

1. Offline Heuristic Mode ($0 cost, deterministic): transforms the redacted Golden Spine
   into a clean, standards-compliant SKILL.md with YAML frontmatter.
2. Optional LLM Refinement Mode (--llm): calls any OpenAI-compatible HTTP endpoint
   using Python stdlib `urllib.request` (zero external SDK dependencies!) AFTER redaction.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from datetime import date
from typing import Any

from session2skill.linter import estimate_tokens
from session2skill.models import GoldenSpine, SessionTrace, SkillDraft, ValueScore
from session2skill.redactor import redact_text
from session2skill.scorer import extract_golden_spine, score_session


def _clean_title(problem: str, fallback: str) -> str:
    """Turn the opening problem sentence into a concise, human-readable H1 title."""
    cleaned = re.sub(r"(?i)\s*(?:help me fix it\.?|please help\.?|thanks!?|请帮我解决|帮我修一下|谢谢[！!]?)\s*$", "", problem).strip()
    cleaned = cleaned.rstrip(".。!！?？,，;；:：、")
    if 6 <= len(cleaned) <= 88:
        return cleaned
    if len(cleaned) > 88:
        cut = cleaned[:85]
        if " " in cut[40:]:
            cut = cut.rsplit(" ", 1)[0]
        return cut.rstrip(".。!！?？,，;；:：、 ") + "..."
    return fallback.replace("-", " ").title()


def _clean_pitfall(raw: str) -> str:
    """Avoid stuttering prefixes like `Error encountered: Error:`."""
    return re.sub(r"(?i)failing with:\s*error:\s*", "failing with: ", raw).replace("Error encountered: Error: ", "Error encountered: ")
def make_slug(text: str, fallback: str = "distilled-skill") -> str:
    ascii_words = re.findall(r"[a-zA-Z0-9]+", text.lower())
    if ascii_words:
        slug = "-".join(ascii_words[:5])[:48].strip("-")
        if len(slug) >= 3:
            return slug
    clean_fallback = re.sub(r"[^a-z0-9-]+", "-", fallback.lower()).strip("-")
    return clean_fallback[:48] or "distilled-skill"


def _render_heuristic_markdown(
    slug: str,
    title: str,
    description: str,
    triggers: list[str],
    confidence: float,
    source_session: str,
    spine: GoldenSpine,
) -> str:
    trigger_yaml = "\n".join(f"  - {t}" for t in triggers) if triggers else "  - troubleshooting"
    pitfall_lines = (
        "\n".join(f"- {_clean_pitfall(p)}" for p in spine.pitfalls)
        if spine.pitfalls
        else "- Verify prerequisites and environment state before applying changes."
    )
    # Avoid duplicating verification commands verbatim inside Verified Procedure
    verify_set = {v.strip() for v in spine.verification_commands}
    deduped_steps = [s for s in spine.verified_steps if s.strip().removeprefix("Run `").removesuffix("`") not in verify_set]
    step_lines = (
        "\n".join(f"{i}. {s}" for i, s in enumerate(deduped_steps, start=1))
        if deduped_steps
        else "1. Reproduce the issue minimally.\n2. Apply the verified fix.\n3. Re-run checks to confirm resolution."
    )
    verify_lines = (
        "\n".join(f"```bash\n{cmd}\n```" for cmd in spine.verification_commands)
        if spine.verification_commands
        else "- Confirm the original error no longer reproduces and all checks pass."
    )

    today = date.today().isoformat()
    return "\n".join(
        [
            "---",
            f"name: {slug}",
            f'description: "{description.replace(chr(34), chr(39))}"',
            "triggers:",
            trigger_yaml,
            f"confidence: {confidence:.2f}",
            "merged_count: 1",
            f"created_at: {today}",
            f"updated_at: {today}",
            f"source_session: {source_session}",
            "---",
            "",
            f"# {title}",
            "",
            "## When to Use",
            f"Use this skill when encountering: **{spine.problem_statement}**",
            "",
            "## Verified Procedure",
            step_lines,
            "",
            "## Pitfalls & Dead-Ends to Avoid",
            pitfall_lines,
            "",
            "## Verification",
            verify_lines,
            "",
        ]
    )


def _call_openai_compatible(
    *,
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout: int = 45,
) -> str:
    endpoint = base_url.rstrip("/") + "/chat/completions"
    body = json.dumps(
        {
            "model": model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data: dict[str, Any] = json.loads(resp.read().decode("utf-8"))
    return str(data["choices"][0]["message"]["content"]).strip()


def distill_session(
    trace: SessionTrace,
    *,
    use_llm: bool = False,
    api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
    custom_slug: str | None = None,
) -> tuple[SkillDraft, ValueScore]:
    """Redact secrets, extract the golden spine, and distill a ready-to-install SKILL.md."""
    val_score = score_session(trace)
    spine = extract_golden_spine(trace)

    # Stage 3: Redact ALL sensitive data BEFORE LLM call or SKILL.md generation
    total_redactions = 0
    clean_problem, c = redact_text(spine.problem_statement)
    total_redactions += c
    clean_pitfalls: list[str] = []
    for p in spine.pitfalls:
        cp, c = redact_text(p)
        total_redactions += c
        clean_pitfalls.append(cp)
    clean_steps: list[str] = []
    for s in spine.verified_steps:
        cs, c = redact_text(s)
        total_redactions += c
        clean_steps.append(cs)
    clean_verifies: list[str] = []
    for v in spine.verification_commands:
        cv, c = redact_text(v)
        total_redactions += c
        clean_verifies.append(cv)

    clean_spine = GoldenSpine(
        problem_statement=clean_problem,
        pitfalls=clean_pitfalls,
        verified_steps=clean_steps,
        verification_commands=clean_verifies,
        keywords=spine.keywords,
    )

    slug = custom_slug or make_slug(" ".join(clean_spine.keywords[:4]) or clean_problem, fallback=trace.session_id)
    title = _clean_title(clean_problem, slug)
    description = f"Verified procedure for: {clean_problem[:110]}"
    triggers = clean_spine.keywords[:5] or [slug]
    confidence = round(min(0.98, max(0.35, val_score.total / 100.0)), 2)

    markdown = _render_heuristic_markdown(
        slug=slug,
        title=title,
        description=description,
        triggers=triggers,
        confidence=confidence,
        source_session=trace.session_id,
        spine=clean_spine,
    )
    mode = "heuristic"

    if use_llm:
        key = api_key or os.environ.get("SESSION2SKILL_API_KEY") or os.environ.get("OPENAI_API_KEY") or os.environ.get("DEEPSEEK_API_KEY")
        url = base_url or os.environ.get("SESSION2SKILL_BASE_URL") or "https://api.deepseek.com/v1"
        mdl = model or os.environ.get("SESSION2SKILL_MODEL") or "deepseek-chat"
        if not key:
            raise ValueError("LLM mode requested but no API key provided (set SESSION2SKILL_API_KEY or OPENAI_API_KEY).")
        sys_prompt = (
            "You are a senior staff engineer distilling a troubleshooting trajectory into a concise, "
            "high-signal SKILL.md for AI coding agents (Claude Code / Cursor). "
            "Preserve YAML frontmatter (name, description, triggers, confidence, source_session). "
            "Keep only reusable steps, concrete pitfalls to avoid, and verification commands. "
            "Output ONLY raw Markdown."
        )
        llm_out = _call_openai_compatible(
            base_url=url,
            api_key=key,
            model=mdl,
            system_prompt=sys_prompt,
            user_prompt=f"Refine and tighten this drafted SKILL.md without inventing unverified facts:\n\n{markdown}",
        )
        # Re-run redactor on LLM output as defense-in-depth
        markdown, extra_redactions = redact_text(llm_out)
        total_redactions += extra_redactions
        mode = "llm"

    raw_corpus = "\n".join(
        t.text + "\n" + "\n".join(f"{e.command}\n{e.output}" for e in t.tools)
        for t in trace.turns
    )
    draft = SkillDraft(
        slug=slug,
        name=title,
        description=description,
        triggers=triggers,
        confidence=confidence,
        source_session=trace.session_id,
        markdown=markdown,
        redacted_count=total_redactions,
        raw_tokens=estimate_tokens(raw_corpus),
        skill_tokens=estimate_tokens(markdown),
        mode=mode,
    )
    return draft, val_score
