"""Stage 3: Deterministic secret & PII redaction firewall.

Runs BEFORE any text is sent to an external LLM or written to SKILL.md,
preventing API keys, bearer tokens, private keys, and local credentials
from ever leaking into version-controlled skill files.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class RedactionRule:
    name: str
    pattern: re.Pattern[str]
    replacement: str


REDACTION_RULES: tuple[RedactionRule, ...] = (
    RedactionRule(
        "private_key_block",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]+?-----END [A-Z0-9 ]*PRIVATE KEY-----"
        ),
        "[REDACTED_PRIVATE_KEY]",
    ),
    RedactionRule(
        "openai_or_anthropic_key",
        re.compile(r"\bsk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{16,}\b"),
        "[REDACTED_API_KEY]",
    ),
    RedactionRule(
        "github_token",
        re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{16,}\b"),
        "[REDACTED_GITHUB_TOKEN]",
    ),
    RedactionRule(
        "aws_access_key",
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        "[REDACTED_AWS_KEY]",
    ),
    RedactionRule(
        "bearer_token",
        re.compile(r"(?i)(Bearer\s+)(?!\[REDACTED_[A-Z_]+\])[A-Za-z0-9._\-]{20,}"),
        r"\1[REDACTED_BEARER_TOKEN]",
    ),
    RedactionRule(
        "db_connection_uri",
        re.compile(r"\b((?:postgres|postgresql|mysql|mongodb|redis)://[^:\s/]+:)(?!\[REDACTED_[A-Z_]+\])[^@\s]+(@)"),
        r"\1[REDACTED_PASSWORD]\2",
    ),
    RedactionRule(
        "env_secret_assignment",
        re.compile(
            r"(?im)^(\s*(?:export\s+)?[A-Z0-9_]*(?:API_KEY|SECRET|TOKEN|PASSWORD|PASSWD)\s*=\s*)(?!\[REDACTED_[A-Z_]+\])([^\s'\"#]{8,}|'[^']{8,}'|\"[^\"]{8,}\")"
        ),
        r"\1[REDACTED_SECRET]",
    ),
    RedactionRule(
        "email_address",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    RedactionRule(
        "home_user_path_windows",
        re.compile(r"(?i)C:\\Users\\(?!<USER>\\)[^\\\s\"']+\\"),
        r"C:\\Users\\<USER>\\",
    ),
    RedactionRule(
        "home_user_path_posix",
        re.compile(r"/(?:Users|home)/(?!<USER>/)[^/\s\"']+/"),
        "/home/<USER>/",
    ),
)


def redact_text(text: str) -> tuple[str, int]:
    """Return `(sanitized_text, redaction_count)`."""
    if not text:
        return text, 0
    total = 0
    out = text
    for rule in REDACTION_RULES:
        out, count = rule.pattern.subn(rule.replacement, out)
        total += count
    return out, total
