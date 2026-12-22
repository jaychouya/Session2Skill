"""Stage 1: Multi-host session log parsers & local session auto-discovery.

Supports:
1. Claude Code JSONL transcripts (~/.claude/projects/*/*.jsonl)
2. Generic / OpenAI / Antigravity JSONL transcripts
3. Exported Markdown transcripts (## User / ## Assistant)
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable

from session2skill.models import SessionTrace, ToolEvent, Turn

ERROR_MARKERS = (
    "error:",
    "exception",
    "traceback",
    "failed",
    "exit code 1",
    "exited with code 1",
    "command failed",
    "eperm",
    "enoent",
    "permission denied",
    "syntaxerror",
    "typeerror",
    "modulenotfounderror",
    "connection refused",
    "connection reset",
    "401 ",
    "403 ",
    "500 ",
)


def looks_like_error(text: str) -> bool:
    lower = (text or "").lower()
    return any(marker in lower for marker in ERROR_MARKERS)


def _extract_claude_content(content: object) -> tuple[str, list[ToolEvent]]:
    """Extract plain text and tool_use / tool_result blocks from Claude Code message content."""
    if isinstance(content, str):
        return content.strip(), []
    if not isinstance(content, list):
        return "", []

    text_parts: list[str] = []
    tools: list[ToolEvent] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        btype = block.get("type", "")
        if btype == "text":
            txt = str(block.get("text", "")).strip()
            if txt:
                text_parts.append(txt)
        elif btype == "tool_use":
            name = str(block.get("name", "tool"))
            inp = block.get("input") or {}
            cmd = ""
            if isinstance(inp, dict):
                cmd = str(inp.get("command") or inp.get("cmd") or inp.get("path") or inp.get("file_path") or "")
            tools.append(ToolEvent(name=name, command=cmd))
        elif btype == "tool_result":
            raw_out = block.get("content", "")
            if isinstance(raw_out, list):
                out_text = "\n".join(str(x.get("text", "")) for x in raw_out if isinstance(x, dict))
            else:
                out_text = str(raw_out)
            is_err = bool(block.get("is_error")) or looks_like_error(out_text)
            tools.append(ToolEvent(name="tool_result", output=out_text.strip(), is_error=is_err))
    return "\n".join(text_parts).strip(), tools


def parse_jsonl_session(path: Path) -> SessionTrace:
    """Parse Claude Code or generic JSONL transcript into a normalized SessionTrace."""
    turns: list[Turn] = []
    source_format = "generic_jsonl"
    project_hint = ""

    raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for line in raw_lines:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue

        if not project_hint and obj.get("cwd"):
            project_hint = str(obj["cwd"])

        # Claude Code JSONL shape: {"type": "user"|"assistant", "message": {"role": ..., "content": ...}}
        if "message" in obj and isinstance(obj["message"], dict):
            source_format = "claude_code"
            msg = obj["message"]
            role = str(msg.get("role") or obj.get("type") or "user").lower()
            if role not in ("user", "assistant", "tool"):
                continue
            text, tools = _extract_claude_content(msg.get("content"))
            if text or tools:
                turns.append(Turn(role=role, text=text, tools=tools, timestamp=str(obj.get("timestamp", ""))))
            continue

        # Generic chat JSONL shape: {"role": "user"|"assistant"|"tool", "content": "...", "tool": ...}
        role = str(obj.get("role") or obj.get("sender") or "").lower()
        if role not in ("user", "assistant", "tool", "system"):
            continue
        if role == "system":
            continue
        text, tools = _extract_claude_content(obj.get("content") if "content" in obj else obj.get("text", ""))
        if obj.get("tool") or obj.get("command"):
            out = str(obj.get("output", ""))
            tools.append(
                ToolEvent(
                    name=str(obj.get("tool", "shell")),
                    command=str(obj.get("command", "")),
                    output=out,
                    is_error=bool(obj.get("is_error")) or looks_like_error(out),
                )
            )
        if text or tools:
            turns.append(Turn(role=role, text=text, tools=tools, timestamp=str(obj.get("timestamp", ""))))

    return SessionTrace(
        session_id=path.stem,
        source_path=str(path),
        source_format=source_format,
        turns=turns,
        project_hint=project_hint,
    )


_MD_ROLE_RE = re.compile(r"(?im)^(?:#{1,3}\s*|\*\*)(user|human|assistant|ai|claude|cursor)(?:\*\*)?\s*:?\s*$")


def parse_markdown_session(path: Path) -> SessionTrace:
    """Parse exported Markdown chat transcript into a SessionTrace."""
    content = path.read_text(encoding="utf-8", errors="replace")
    turns: list[Turn] = []
    matches = list(_MD_ROLE_RE.finditer(content))
    if not matches:
        if content.strip():
            turns.append(Turn(role="user", text=content.strip()))
    else:
        for idx, m in enumerate(matches):
            raw_role = m.group(1).lower()
            role = "user" if raw_role in ("user", "human") else "assistant"
            start = m.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(content)
            body = content[start:end].strip()
            if body:
                turns.append(Turn(role=role, text=body))

    return SessionTrace(
        session_id=path.stem,
        source_path=str(path),
        source_format="markdown",
        turns=turns,
    )


def parse_session_file(path: str | Path) -> SessionTrace:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Session file not found: {p}")
    if p.suffix.lower() in (".md", ".markdown", ".txt"):
        return parse_markdown_session(p)
    return parse_jsonl_session(p)


def default_session_roots() -> list[Path]:
    """Return standard local session directories across Claude Code & common AI IDEs."""
    home = Path.home()
    candidates = [
        home / ".claude" / "projects",
        home / ".codex" / "sessions",
        home / ".gemini" / "antigravity" / "brain",
    ]
    return [c for c in candidates if c.exists()]


def discover_session_files(paths: Iterable[str | Path] | None = None, limit: int = 50) -> list[Path]:
    """Find candidate session files sorted by most recently modified."""
    roots = [Path(p) for p in paths] if paths else default_session_roots()
    found: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        if root.is_file():
            found.append(root)
            continue
        for ext in ("*.jsonl", "*.md"):
            for item in root.rglob(ext):
                if item.name.lower() in ("readme.md", "readme_cn.md", "skill.md", "claude.md", "agents.md"):
                    continue
                if ".git" in item.parts or "node_modules" in item.parts:
                    continue
                found.append(item)

    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return found[:limit]
