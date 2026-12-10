"""transcript: what a seat was told and ran, read from Claude Code session lines of the shape it saves."""

from __future__ import annotations

import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import transcript

# a teammate's cmux agent message, as cmux's hook hands it to Claude Code
CMUX_MESSAGE = (
    "[cmux agent message] from orchestrator\nMessage id: 00000001-aaaa\n"
    "This message was delivered by cmux from another agent or person.\n---\ntake T3"
)


def entries(tmp_path: Path, rows: list[dict]) -> list[tuple[str, str]]:
    path = tmp_path / "session.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return [e for new, _ in transcript.lines(path) for e in new]


def attachment(kind: str, **body) -> dict:
    return {"type": "attachment", "attachment": {"type": kind, **body}}


def tool_use(call_id: str, command: str) -> dict:
    content = [{"type": "tool_use", "id": call_id, "name": "Bash", "input": {"command": command}}]
    return {"type": "assistant", "message": {"role": "assistant", "content": content}}


def test_a_users_own_prompt_hook_is_not_told_but_messages_are(tmp_path):
    got = entries(tmp_path, [
        attachment("queued_command", prompt="[from orchestrator] approved"),
        attachment("hook_additional_context", content=["FORMAT CONTRACT: max 15 prose lines"]),
        attachment("hook_additional_context", content=[CMUX_MESSAGE]),
    ])  # fmt: skip
    assert got == [("told", "[from orchestrator] approved"), ("told", CMUX_MESSAGE)]


def test_a_tool_call_saved_twice_is_one_entry(tmp_path):
    got = entries(tmp_path, [tool_use("toolu_1", "pytest"), tool_use("toolu_1", "pytest"), tool_use("toolu_2", "pytest")])
    assert got == [("ran", "Bash {\"command\": \"pytest\"}")] * 2
