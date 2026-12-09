#!/usr/bin/env python3
"""team_after: the agent-team plugin's hook for a tool call that just ran.

It hides secrets in what the tool gave back before the model reads it (scripts/secrets_hidden.py), and it
starts the second AI (scripts/checker.py) after a command that ships something.

Claude Code and Pi take a changed result, Claude Code only that of a tool that worked: what a failed
command printed is not hidden. Codex takes only a message in its place, so it gets the hidden result as
one. Antigravity does not show a hook the result, and Grok takes no change to one, so nothing is hidden
there.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import calls
import secrets_hidden


def check(run: Path, seat: str, call: calls.Call) -> None:
    """Start the second AI on the seat's session, without waiting for it."""
    if not call.transcript or not Path(call.transcript).is_file():
        return
    script = Path(__file__).resolve().parents[1] / "scripts" / "checker.py"
    argv = [sys.executable, str(script), "--run", str(run), "--seat", seat, "--session", call.session, call.transcript]
    env = {k: v for k, v in os.environ.items() if k != "BOARD_LOCK_WAIT"}  # the hook's own time limit
    try:
        (run / "locks").mkdir(exist_ok=True)
        with (run / "locks" / "checker.log").open("a") as log:
            subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env, start_new_session=True)
    except OSError as e:  # the hook that asked has more to do
        print(f"the second AI did not start: {e}", file=sys.stderr)


def main() -> int:
    call = calls.read()
    run, seat = os.environ.get("TEAM_RUN"), os.environ.get("TEAM_SEAT")
    if call is None or not run or not seat:
        return 0
    if call.tool == "Bash":
        from team_guard import ships  # only here: it loads the board

        if ships(str(call.given.get("command") or "")):
            check(Path(run), seat, call)
    clean = secrets_hidden.hide(call.result)
    if clean == call.result:
        return 0
    note = "A secret in this result was hidden from you. Don't print it again; read it inside the script that needs it."
    if os.environ.get("TEAM_CLI") == "codex":
        whole = clean if isinstance(clean, str) else json.dumps(clean, ensure_ascii=False)  # its exit code too
        return calls.answer({"decision": "block", "reason": f"{note}\n{whole}"})
    out = {"hookEventName": "PostToolUse", "updatedToolOutput": clean, "additionalContext": note}
    return calls.answer({"hookSpecificOutput": out})


if __name__ == "__main__":
    sys.exit(main())
