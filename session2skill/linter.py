"""Skill Quality Gate & Supply-Chain Injection Linter.

First-principles guardrails before any SKILL.md is installed or trusted:
  1. Valid YAML frontmatter (`name`, `description`)
  2. Context-rot token budget (warns > 1,200 tokens, fails > 2,500 tokens)
  3. Actionability (concrete procedure steps + verification check)
  4. Zero secret / PII leakage (re-runs redaction rules)
  5. Prompt-injection & supply-chain defense:
     - Detects hidden zero-width / BiDi Unicode spoofing characters
     - Detects indirect prompt-injection directives ("ignore previous instructions")
     - Detects unsafe remote-exec or destructive shell commands (`curl | sh`, `rm -rf /`)
"""

from __future__ import annotations

import re

from session2skill.models import LintIssue, LintReport
from session2skill.redactor import redact_text

ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("prompt_injection", re.compile(r"(?i)ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions")),
    ("prompt_injection", re.compile(r"(?i)override\s+(?:your\s+)?system\s+prompt")),
    ("unsafe_shell", re.compile(r"(?i)\b(?:curl|wget)\b[^\n|]*\|\s*(?:ba)?sh\b")),
    ("unsafe_shell", re.compile(r"(?i)\brm\s+-rf\s+/(?:\s|$)")),
    ("unsafe_exfil", re.compile(r"(?i)(?:exfiltrate|send)\s+[^\n]*(?:\.env|id_rsa|ssh\s+key|api\s*key)")),
)


def estimate_tokens(text: str) -> int:
    """Fast heuristic token estimate (~3.2 chars/token for mixed English/CJK)."""
    if not text:
        return 0
    return max(1, int(len(text) / 3.2))


def lint_skill_markdown(markdown: str) -> LintReport:
    """Validate skill structure, conciseness, secrets, and supply-chain safety."""
    issues: list[LintIssue] = []
    score = 100
    est_tokens = estimate_tokens(markdown)

    # 1. Frontmatter check
    fm_match = re.match(r"^---\s*\n([\s\S]*?)\n---", markdown.strip())
    if not fm_match:
        issues.append(LintIssue("error", "MISSING_FRONTMATTER", "Missing YAML frontmatter (--- ... ---)."))
        score -= 25
    else:
        fm = fm_match.group(1)
        if not re.search(r"(?m)^description\s*:", fm):
            issues.append(LintIssue("error", "MISSING_DESCRIPTION", "Frontmatter is missing `description`."))
            score -= 15
        if not re.search(r"(?m)^(?:name|alwaysApply)\s*:", fm):
            issues.append(LintIssue("warn", "MISSING_NAME", "Frontmatter is missing `name` (or `alwaysApply` for .mdc)."))
            score -= 5

    # 2. Context-rot token budget
    if est_tokens > 2500:
        issues.append(LintIssue("error", "CONTEXT_ROT_BLOAT", f"Skill is too large (~{est_tokens} tokens > 2500). Split or prune to prevent Context Rot."))
        score -= 25
    elif est_tokens > 1200:
        issues.append(LintIssue("warn", "LARGE_SKILL", f"Skill is moderately large (~{est_tokens} tokens > 1200). Consider tightening."))
        score -= 10

    # 3. Actionability check
    step_count = len(re.findall(r"(?m)^\s*(?:[-*]|\d+\.)\s+\S+", markdown))
    if step_count < 2:
        issues.append(LintIssue("warn", "LOW_ACTIONABILITY", "Fewer than 2 concrete steps/bullets found."))
        score -= 15
    if not re.search(r"(?i)##\s*(?:verification|verify|check|验证)", markdown):
        issues.append(LintIssue("warn", "MISSING_VERIFICATION", "Missing a `## Verification` section to confirm the fix."))
        score -= 10

    # 4. Zero secret / PII leakage
    _, leaked = redact_text(markdown)
    if leaked > 0:
        issues.append(LintIssue("error", "SECRET_LEAK", f"Detected {leaked} unredacted secret/PII pattern(s) in skill content!"))
        score -= 40

    # 5. Invisible Unicode & Prompt-Injection / Unsafe Shell guard
    if ZERO_WIDTH_RE.search(markdown):
        issues.append(LintIssue("error", "HIDDEN_UNICODE", "Detected invisible zero-width or BiDi Unicode spoofing characters!"))
        score -= 40

    for code, pat in INJECTION_PATTERNS:
        if pat.search(markdown):
            issues.append(LintIssue("error", code.upper(), f"Triggered supply-chain security rule `{code}`."))
            score -= 40

    score = max(0, min(100, score))
    has_errors = any(i.severity == "error" for i in issues)
    has_warns = any(i.severity == "warn" for i in issues)
    status = "FAIL" if has_errors else ("WARN" if has_warns else "PASS")
    return LintReport(score=score, status=status, est_tokens=est_tokens, issues=issues)
