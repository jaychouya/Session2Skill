"""Core data structures for the Session2Skill distillation pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ToolEvent:
    name: str
    command: str = ""
    output: str = ""
    is_error: bool = False


@dataclass
class Turn:
    role: str  # "user" | "assistant" | "tool"
    text: str
    tools: list[ToolEvent] = field(default_factory=list)
    timestamp: str = ""


@dataclass
class SessionTrace:
    session_id: str
    source_path: str
    source_format: str  # "claude_code" | "generic_jsonl" | "markdown"
    turns: list[Turn] = field(default_factory=list)
    project_hint: str = ""


@dataclass
class ValueScore:
    total: int  # 0-100 procedural value score
    worth_distilling: bool
    struggle_to_fix: bool
    error_count: int
    verified_fix_count: int
    command_count: int
    turn_count: int
    reasons: list[str] = field(default_factory=list)


@dataclass
class GoldenSpine:
    problem_statement: str
    pitfalls: list[str] = field(default_factory=list)
    verified_steps: list[str] = field(default_factory=list)
    verification_commands: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)


@dataclass
class SkillDraft:
    slug: str
    name: str
    description: str
    triggers: list[str]
    confidence: float
    source_session: str
    markdown: str
    redacted_count: int = 0
    raw_tokens: int = 0
    skill_tokens: int = 0
    mode: str = "heuristic"  # "heuristic" | "llm"


@dataclass
class DedupDecision:
    action: str  # "CREATE" | "MERGE" | "SKIP"
    similarity: float
    matched_path: str = ""
    matched_name: str = ""
    reason: str = ""
    merged_markdown: str = ""


@dataclass
class LintIssue:
    severity: str  # "error" | "warn"
    code: str
    message: str


@dataclass
class LintReport:
    score: int  # 0-100
    status: str  # "PASS" | "WARN" | "FAIL"
    est_tokens: int
    issues: list[LintIssue] = field(default_factory=list)
