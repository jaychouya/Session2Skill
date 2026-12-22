"""Stage 2: Procedural Value Scorer & Error-Aware Golden Spine Extractor.

First-principles rule:
  - Failed dead-end commands belong STRICTLY in `Pitfalls & Dead-Ends to Avoid`.
  - Only commands that succeeded (or appeared in the verified resolution phase)
    belong in `Verified Procedure` / `Verification`.
"""

from __future__ import annotations

import re
from collections import Counter

from session2skill.models import GoldenSpine, SessionTrace, ValueScore
from session2skill.parsers import looks_like_error

SUCCESS_MARKERS = (
    "all tests passed",
    "tests passed",
    "exit code 0",
    "exited with code 0",
    "succeeded",
    "fixed",
    "resolved",
    "works now",
    "working now",
    "build succeeded",
    "deployed",
    "verified",
    "解决",
    "通过",
    "成功",
    "搞定",
)

COMMAND_LINE_RE = re.compile(
    r"(?m)^\s*(?:\$\s*)?((?:git|gh|pip|uv|pytest|python|npm|pnpm|yarn|npx|docker|kubectl|curl|cargo|go|make|bash|sh|chmod|systemctl|nginx|psql|redis-cli)\s+[^\n`]{3,140})"
)

CODE_FENCE_CMD_RE = re.compile(r"```(?:bash|sh|shell|powershell|ps1|zsh|cmd)?\n([\s\S]*?)```", re.IGNORECASE)

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "have", "your", "into",
    "when", "then", "will", "been", "were", "what", "should", "could", "would",
    "about", "after", "before", "using", "used", "error", "file", "line", "code",
    "help", "please", "thanks", "thank", "sure", "okay", "hello", "just",
}


def _looks_like_success(text: str) -> bool:
    lower = (text or "").lower()
    return any(m in lower for m in SUCCESS_MARKERS)


def _extract_commands(trace: SessionTrace) -> tuple[list[str], set[str], set[str]]:
    """Return `(all_commands, failed_commands, succeeded_commands)`."""
    cmds: list[str] = []
    seen: set[str] = set()
    failed: set[str] = set()
    succeeded: set[str] = set()

    def _add(raw: str) -> str:
        cleaned = raw.strip().lstrip("$ ").strip()
        if len(cleaned) < 4:
            return ""
        if cleaned not in seen:
            seen.add(cleaned)
            cmds.append(cleaned)
        return cleaned

    for turn in trace.turns:
        for ev in turn.tools:
            if ev.command:
                c = _add(ev.command)
                if c:
                    if ev.is_error:
                        failed.add(c)
                    elif ev.output:
                        succeeded.add(c)
        for block in CODE_FENCE_CMD_RE.findall(turn.text):
            for line in block.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if COMMAND_LINE_RE.match(line):
                    _add(line)
        for m in COMMAND_LINE_RE.findall(turn.text):
            _add(m)

    # Commands that failed earlier and never succeeded on their own are pure dead-ends
    only_failed = failed - succeeded
    return cmds, only_failed, succeeded


def score_session(trace: SessionTrace, min_score: int = 45) -> ValueScore:
    """Score a session 0-100 on whether it contains reusable procedural knowledge."""
    turn_count = len(trace.turns)
    if turn_count == 0:
        return ValueScore(0, False, False, 0, 0, 0, 0, ["Empty session"])

    error_indices: list[int] = []
    success_indices: list[int] = []

    for idx, turn in enumerate(trace.turns):
        has_err = any(ev.is_error for ev in turn.tools) or looks_like_error(turn.text)
        has_ok = any(not ev.is_error and _looks_like_success(ev.output) for ev in turn.tools) or _looks_like_success(turn.text)
        if has_err:
            error_indices.append(idx)
        if has_ok:
            success_indices.append(idx)

    commands, _, _ = _extract_commands(trace)
    error_count = len(error_indices)
    struggle_to_fix = bool(error_indices and success_indices and max(success_indices) > min(error_indices))
    verified_fix_count = len([s for s in success_indices if not error_indices or s > min(error_indices)])

    score = 0
    reasons: list[str] = []

    if struggle_to_fix:
        score += 45
        reasons.append(f"Struggle-to-fix arc detected ({error_count} error(s) -> verified resolution)")
    elif error_count > 0 and verified_fix_count == 0:
        score += 10
        reasons.append("Errors present without clear verified resolution (likely dead-end)")

    if commands:
        cmd_pts = min(30, 10 + len(commands) * 5)
        score += cmd_pts
        reasons.append(f"{len(commands)} reusable CLI/tool command(s)")

    if turn_count >= 4:
        depth_pts = min(25, 10 + turn_count * 2)
        score += depth_pts
        reasons.append(f"Multi-turn workflow ({turn_count} turns)")
    elif turn_count <= 2 and not commands:
        reasons.append("Short Q&A / chitchat — low procedural value")

    score = max(0, min(100, score))
    return ValueScore(
        total=score,
        worth_distilling=score >= min_score,
        struggle_to_fix=struggle_to_fix,
        error_count=error_count,
        verified_fix_count=verified_fix_count,
        command_count=len(commands),
        turn_count=turn_count,
        reasons=reasons,
    )


def extract_golden_spine(trace: SessionTrace) -> GoldenSpine:
    """Prune chitchat & failed dead-ends and extract Problem -> Pitfalls -> Verified Fix."""
    user_turns = [t.text.strip() for t in trace.turns if t.role == "user" and t.text.strip()]
    problem = user_turns[0].splitlines()[0][:220] if user_turns else f"Workflow from {trace.session_id}"

    all_cmds, only_failed_cmds, succeeded_cmds = _extract_commands(trace)

    pitfalls: list[str] = []
    verified_steps: list[str] = []
    verification_cmds: list[str] = []

    for idx, turn in enumerate(trace.turns):
        for ev in turn.tools:
            if ev.is_error:
                snippet = (ev.output or "").splitlines()[0][:180]
                if ev.command and snippet:
                    pitfall = f"Avoid `{ev.command}` failing with: {snippet}"
                elif snippet:
                    pitfall = f"Error encountered: {snippet}"
                else:
                    pitfall = f"Avoid failing command `{ev.command}`"
                if pitfall not in pitfalls:
                    pitfalls.append(pitfall)
            elif ev.command and ev.command not in only_failed_cmds:
                if ev.command in succeeded_cmds or any(k in ev.command.lower() for k in ("test", "pytest", "check", "verify", "status")):
                    if ev.command not in verification_cmds:
                        verification_cmds.append(ev.command)
                else:
                    step = f"Run `{ev.command}`"
                    if step not in verified_steps:
                        verified_steps.append(step)

        # Capture structured resolution bullets from the resolution half of the session
        if turn.role == "assistant" and idx >= max(0, len(trace.turns) // 2 - 1):
            for line in turn.text.splitlines():
                stripped = line.strip()
                if re.match(r"^(?:[-*]|\d+\.)\s+", stripped):
                    clean_step = re.sub(r"^(?:[-*]|\d+\.)\s+", "", stripped).strip()
                    if 10 <= len(clean_step) <= 220 and clean_step not in verified_steps:
                        verified_steps.append(clean_step)

    # Ensure verified commands that succeeded never get lost, while excluding dead-end failed commands
    for cmd in all_cmds:
        if cmd in only_failed_cmds:
            continue
        if cmd in succeeded_cmds or any(k in cmd.lower() for k in ("test", "pytest", "check", "verify", "status")):
            if cmd not in verification_cmds:
                verification_cmds.append(cmd)
        elif f"Run `{cmd}`" not in verified_steps and len(verified_steps) < 8:
            verified_steps.append(f"Run `{cmd}`")

    corpus = " ".join([problem, *pitfalls, *verified_steps])
    tokens = re.findall(r"[a-zA-Z][a-zA-Z0-9_-]{2,}|[\u4e00-\u9fff]{2,}", corpus.lower())
    counts = Counter(t for t in tokens if t not in STOPWORDS)
    keywords = [w for w, _ in counts.most_common(8)]

    return GoldenSpine(
        problem_statement=problem,
        pitfalls=pitfalls[:6],
        verified_steps=verified_steps[:8],
        verification_commands=verification_cmds[:4],
        keywords=keywords,
    )
