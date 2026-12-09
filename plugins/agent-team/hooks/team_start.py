#!/usr/bin/env python3
"""team_start: the agent-team plugin's SessionStart hook. In a team run (TEAM_RUN and TEAM_SEAT set)
it tells the session which seat it is, who leads, and which skills to read before it changes
anything. Anywhere else it says nothing."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import roles


def main() -> int:
    run, seat = os.environ.get("TEAM_RUN"), os.environ.get("TEAM_SEAT")
    if not run or not seat:
        return 0
    if seat == "orchestrator":
        lead, wanted = "You lead this run.", roles.orchestrator()
    else:
        lead = "The orchestrator leads this run: its messages are your assignments."
        wanted = roles.table()["workers"]["everyone"]
    files = "\n".join(f"- {roles.SKILLS / s / 'SKILL.md'}" for s in wanted)
    more = "" if seat == "orchestrator" else " `board take` names the rest for your ticket."
    text = (
        f"You are seat {seat} of team run {Path(run).name}. {lead} The brief is {run}/brief.md.\n"
        f"Read these skills, each in full:\n{files}\n"
        f"Until you have, a hook refuses your edits, commits and pushes.{more}"
    )
    out = {"hookEventName": "SessionStart", "additionalContext": text}
    print(json.dumps({"hookSpecificOutput": out}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
