"""Sub-second deterministic Skill Trigger Precision / Recall / F1 Evaluator.

Closes the evaluation loop without burning LLM tokens or requiring tmux loops:
  - Checks whether each installed skill ACTUALLY fires on relevant problem queries (Recall)
  - Checks whether installed skills stay SILENT on unrelated chitchat/negative probes (Precision)
  - Flags overly narrow (UNDER-TRIGGER) or overly broad (OVER-TRIGGER) skill triggers
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from session2skill.dedup import jaccard_similarity
from session2skill.parsers import discover_session_files, parse_session_file
from session2skill.scorer import score_session

DEFAULT_NEGATIVE_PROBES = (
    "What is the difference between TCP and UDP in one sentence?",
    "Translate 'good morning' into Japanese and French.",
    "Write a short haiku about autumn rain.",
)


@dataclass
class SkillMeta:
    name: str
    path: str
    description: str
    triggers: list[str]
    source_session: str


@dataclass
class EvalProbeResult:
    query: str
    expected_trigger: bool
    matched_skills: list[str]
    top_score: float
    outcome: str  # "TP" | "TN" | "FP" | "FN"


@dataclass
class TriggerEvalReport:
    skills_count: int
    positive_probes: int
    negative_probes: int
    precision: float
    recall: float
    f1: float
    false_trigger_rate: float
    probes: list[EvalProbeResult] = field(default_factory=list)


def _parse_skill_meta(path: Path) -> SkillMeta:
    text = path.read_text(encoding="utf-8", errors="replace")
    name = path.parent.name if path.name.lower() == "skill.md" else path.stem
    desc_m = re.search(r'(?m)^description\s*:\s*"?([^"\n]+)"?', text)
    src_m = re.search(r"(?m)^source_session\s*:\s*(\S+)", text)

    triggers: list[str] = []
    trig_block = re.search(r"(?ms)^triggers\s*:\s*\n((?:\s*-\s*[^\n]+\n?)+)", text)
    if trig_block:
        triggers = [
            re.sub(r"^\s*-\s*", "", line).strip().strip("\"'")
            for line in trig_block.group(1).splitlines()
            if line.strip().startswith("-")
        ]
    if not triggers:
        triggers = [w for w in re.split(r"[-_\s]+", name) if len(w) >= 2]

    return SkillMeta(
        name=name,
        path=str(path),
        description=desc_m.group(1).strip() if desc_m else name,
        triggers=triggers,
        source_session=src_m.group(1).strip() if src_m else "",
    )


def score_trigger_match(query: str, skill: SkillMeta) -> float:
    """Compute a deterministic [0.0, 1.0] trigger match score between a user query and a skill."""
    q_lower = query.lower()
    hits = sum(1 for t in skill.triggers if t and t.lower() in q_lower)
    trigger_ratio = min(1.0, hits / max(1, min(3, len(skill.triggers))))
    desc_sim = jaccard_similarity(query, f"{skill.name} {skill.description} {' '.join(skill.triggers)}")
    return round(min(1.0, 0.65 * trigger_ratio + 0.35 * min(1.0, desc_sim * 2.2)), 3)


def evaluate_skill_triggers(
    skills_dir: str | Path,
    sessions_dir: str | Path | None = None,
    *,
    threshold: float = 0.35,
) -> TriggerEvalReport:
    """Evaluate Trigger Precision, Recall, F1 & False-Trigger Rate across installed skills."""
    root = Path(skills_dir)
    skill_files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in (".md", ".mdc")) if root.exists() else []
    skills = [_parse_skill_meta(p) for p in skill_files]

    positives: list[str] = []
    negatives: list[str] = list(DEFAULT_NEGATIVE_PROBES)

    if sessions_dir:
        for sf in discover_session_files([sessions_dir], limit=30):
            trace = parse_session_file(sf)
            user_lines = [t.text.strip().splitlines()[0][:200] for t in trace.turns if t.role == "user" and t.text.strip()]
            if not user_lines:
                continue
            sc = score_session(trace)
            if sc.worth_distilling:
                positives.append(user_lines[0])
            elif user_lines[0] not in negatives:
                negatives.append(user_lines[0])

    # Fallback: derive positive probes from each skill's own description if no sessions_dir passed
    if not positives:
        positives = [re.sub(r"(?i)^verified procedure for:\s*", "", s.description) for s in skills]

    tp = tn = fp = fn = 0
    probe_results: list[EvalProbeResult] = []

    def _run_probe(query: str, expect_hit: bool) -> None:
        nonlocal tp, tn, fp, fn
        scored = [(s.name, score_trigger_match(query, s)) for s in skills]
        matched = [name for name, sc in scored if sc >= threshold]
        top_sc = max((sc for _, sc in scored), default=0.0)
        fired = bool(matched)
        if expect_hit and fired:
            outcome = "TP"
            tp += 1
        elif expect_hit and not fired:
            outcome = "FN"
            fn += 1
        elif not expect_hit and fired:
            outcome = "FP"
            fp += 1
        else:
            outcome = "TN"
            tn += 1
        probe_results.append(EvalProbeResult(query=query, expected_trigger=expect_hit, matched_skills=matched, top_score=top_sc, outcome=outcome))

    for q in positives:
        _run_probe(q, True)
    for q in negatives:
        _run_probe(q, False)

    precision = round(tp / (tp + fp), 3) if (tp + fp) else 1.0
    recall = round(tp / (tp + fn), 3) if (tp + fn) else 1.0
    f1 = round(2 * precision * recall / (precision + recall), 3) if (precision + recall) else 0.0
    false_trigger = round(fp / max(1, len(negatives)), 3)

    return TriggerEvalReport(
        skills_count=len(skills),
        positive_probes=len(positives),
        negative_probes=len(negatives),
        precision=precision,
        recall=recall,
        f1=f1,
        false_trigger_rate=false_trigger,
        probes=probe_results,
    )
