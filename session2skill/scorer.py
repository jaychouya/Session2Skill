"""Stage 2: Procedural Value Scorer & Golden Spine Extractor.

First-principles rule: NOT every chat deserves a SKILL.md.
A high-value procedural session exhibits:
  1. Struggle -> Resolution (real errors/dead-ends encountered, then verified fix achieved)
  2. Concrete repeatable actions (CLI commands, flags, config patterns, multi-step steps)
  3. Sufficient non-trivial depth (not 1-turn chitchat or unresolved abandonment)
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


def _extract_commands(trace: SessionTrace) -> list[str]:
    cmds: list[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> None:
        cleaned = raw.strip().lstrip("$ ").strip()
        if len(cleaned) < 4 or cleaned in seen:
            return
        seen.add(cleaned)
        cmds.append(cleaned)

    for turn in trace.turns:
        for ev in turn.tools:
            if ev.command:
                _add(ev.command)
        for block in CODE_FENCE_CMD_RE.findall(turn.text):
            for line in block.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if COMMAND_LINE_RE.match(line):
                    _add(line)
        for m in COMMAND_LINE_RE.findall(turn.text):
            _add(m)
    return cmds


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

    commands = _extract_commands(trace)
    error_count = len(error_indices)
    struggle_to_fix = bool(error_indices and success_indices and max(success_indices) > min(error_indices))
    verified_fix_count = len([s for s in success_indices if not error_indices or s > min(error_indices)])

    score = 0
    reasons: list[str] = []

    # 1. Struggle -> Resolution arc (highest procedural signal: up to 45 pts)
    if struggle_to_fix:
        score += 45
        reasons.append(f"Struggle-to-fix arc detected ({error_count} error(s) -> verified resolution)")
    elif error_count > 0 and verified_fix_count == 0:
        score += 10
        reasons.append("Errors present without clear verified resolution (likely dead-end)")

    # 2. Repeatable command / tool execution density (up to 30 pts)
    if commands:
        cmd_pts = min(30, 10 + len(commands) * 5)
        score += cmd_pts
        reasons.append(f"{len(commands)} reusable CLI/tool command(s)")

    # 3. Multi-step depth (up to 25 pts)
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
    """Prune chitchat and extract the Problem -> Pitfalls -> Verified Fix spine."""
    user_turns = [t.text.strip() for t in trace.turns if t.role == "user" and t.text.strip()]
    problem = user_turns[0].splitlines()[0][:220] if user_turns else f"Workflow from {trace.session_id}"

    pitfalls: list[str] = []
    verified_steps: list[str] = []
    verification_cmds: list[str] = []

    for idx, turn in enumerate(trace.turns):
        # Capture failed tool outputs / errors as "Pitfalls to Avoid"
        for ev in turn.tools:
            if ev.is_error:
                snippet = (ev.output or ev.command or "").splitlines()[0][:180]
                if snippet:
                    pitfall = f"Avoid `{ev.command}` failing with: {snippet}" if ev.command else f"Error encountered: {snippet}"
                    if pitfall not in pitfalls:
                        pitfalls.append(pitfall)
            elif ev.command:
                if any(k in ev.command.lower() for k in ("test", "pytest", "check", "verify", "status", "curl")):
                    if ev.command not in verification_cmds:
                        verification_cmds.append(ev.command)
                else:
                    step = f"Run `{ev.command}`"
                    if step not in verified_steps:
                        verified_steps.append(step)

        # Capture assistant resolution bullets from the latter half of the session
        if turn.role == "assistant" and idx >= max(0, len(trace.turns) // 2 - 1):
            for line in turn.text.splitlines():
                stripped = line.strip()
                if re.match(r"^(?:[-*]|\d+\.)\s+", stripped):
                    clean_step = re.sub(r"^(?:[-*]|\d+\.)\s+", "", stripped).strip()
                    if 10 <= len(clean_step) <= 220 and clean_step not in verified_steps:
                        verified_steps.append(clean_step)

    all_cmds = _extract_commands(trace)
    for cmd in all_cmds:
        if any(k in cmd.lower() for k in ("test", "pytest", "check", "verify", "status")):
            if cmd not in verification_cmds:
                verification_cmds.append(cmd)
        elif f"Run `{cmd}`" not in verified_steps and len(verified_steps) < 8:
            verified_steps.append(f"Run `{cmd}`")

    # Extract domain keywords for slug/triggers/dedup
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
