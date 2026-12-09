"""transcript: what a seat was told, said, ran and got back, from its CLI's own session file.

Claude Code, Codex, Pi, Antigravity and Grok each save a session as one JSON object a line, in five
shapes. `read` turns any of them into the same list of entries, with the secrets in them hidden.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from secrets_hidden import hide

# how much of an entry is kept, from each end: a test run's result is at the end of its output
KEPT = {"told": 2000, "said": 2000, "ran": 1500, "got": 700}


def flat(value: Any) -> str:
    """The text in a message's content: a string, or blocks that hold text."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(flat(v) for v in value)
    if isinstance(value, dict):
        for key in ("text", "content", "output"):
            if key in value:
                return flat(value[key])
        return json.dumps(value)
    return "" if value is None else str(value)


def call(name: Any, given: Any) -> tuple[str, str]:
    return "ran", f"{name} {given if isinstance(given, str) else json.dumps(given)}"


def blocks(role: str, content: Any) -> Iterator[tuple[str, str]]:
    """A Claude Code or Pi message's entries."""
    for b in content if isinstance(content, list) else [{"type": "text", "text": content}]:
        kind = b.get("type") if isinstance(b, dict) else "text"
        if kind == "tool_use":
            yield call(b.get("name"), b.get("input"))
        elif kind == "toolCall":
            yield call(b.get("name"), b.get("arguments"))
        elif kind == "tool_result" or role == "toolResult":
            yield "got", flat(b)
        elif kind == "text":
            yield "said" if role == "assistant" else "told", flat(b)


def codex(p: dict[str, Any]) -> Iterator[tuple[str, str]]:
    kind = str(p.get("type"))
    if kind == "message":
        yield "said" if p.get("role") == "assistant" else "told", flat(p.get("content"))
    elif kind in ("custom_tool_call", "function_call"):
        yield call(p.get("name"), p.get("input") or p.get("arguments"))
    elif kind in ("custom_tool_call_output", "function_call_output"):
        yield "got", flat(p.get("output"))


def entries(row: dict[str, Any]) -> Iterator[tuple[str, str]]:
    """One line's entries, each (what it is, its text)."""
    kind = row.get("type")
    if kind == "response_item":
        yield from codex(row.get("payload") or {})
    elif isinstance(row.get("message"), dict):
        m = row["message"]
        if m.get("role") != "system":
            yield from blocks(str(m.get("role")), m.get("content"))
    elif "step_index" in row or kind in ("assistant", "user", "tool_result"):  # Antigravity, Grok
        who = {"MODEL": "said", "assistant": "said", "user": "told"}.get(str(row.get("source") or kind), "told")
        if kind in ("tool_result", "GENERIC"):
            who = "got"
        yield who, flat(row.get("content"))
        for c in row.get("tool_calls") or []:
            yield call(c.get("name"), c.get("args") or c.get("arguments"))


def clip(what: str, text: str) -> str:
    n = KEPT[what]
    return text if len(text) <= 2 * n else f"{text[:n]}\n[... {len(text) - 2 * n} characters ...]\n{text[-n:]}"


def read(path: Path, start: int = 0) -> tuple[list[tuple[str, str]], int]:
    """The entries saved from byte `start` on, and the byte after the last whole line."""
    out: list[tuple[str, str]] = []
    with path.open("rb") as f:
        f.seek(start)
        for line in f:
            if not line.endswith(b"\n"):  # still being written
                break
            start += len(line)
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                # hidden before the cut, which could leave half a secret
                out += [(w, clip(w, hide(t.strip()))) for w, t in entries(row) if t.strip()]
    return out, start
