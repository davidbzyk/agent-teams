#!/usr/bin/env python3
"""team_start: the agent-team plugin's SessionStart hook. In a team run (TEAM_RUN and TEAM_SEAT set)
it tells the session which seat it is, who leads, which skills to read before it changes anything,
and, after a compaction, which ticket it was on. Anywhere else it says nothing."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import calls
import board
import pg
import roles


def ticket(run: Path, seat: str) -> str:
    """The seat's ticket, in a sentence: a session that was compacted forgets it."""
    try:
        tickets = board.tickets_now(run)
    except (board.BoardError, pg.PgError, OSError, ValueError):  # the board cannot be read
        return ""
    taken = [t for t in tickets.values() if t["state"] == "taken" and t["seat"] == seat]
    t = taken[0] if taken else board.in_review(tickets).get(seat)
    return f"\nYour ticket is {t['id']}: {t['title']}." if t else ""


def main() -> int:
    call = calls.read()
    run, seat = os.environ.get("TEAM_RUN"), os.environ.get("TEAM_SEAT")
    if call is None or not run or not seat:
        return 0
    if seat == "orchestrator":
        lead, wanted = "You lead this run.", roles.orchestrator()
    else:
        lead = "The orchestrator leads this run: its messages are your assignments."
        wanted = roles.table()["workers"]["everyone"]
    files = "\n".join(f"- {roles.SKILLS / s / 'SKILL.md'}" for s in wanted)
    more = "" if seat == "orchestrator" else " `board take` names the rest for your ticket."
    return calls.tell(
        call,
        f"You are seat {seat} of team run {Path(run).name}. {lead} The brief is {run}/brief.md; on how "
        "the team works, it wins over the repo's own rules and your CLI's.\n"
        f"Read these skills, each in full:\n{files}\n"
        f"Until you have, a hook refuses your edits, commits and pushes.{more}\n"
        "When you push or end a turn, a second AI checks what you said against what you ran. A "
        "mistake goes on the board and your report card; the same one again stops you.\n"
        "Nobody watches a PR: push, end your turn, and a message comes when yours needs you."
        + ticket(Path(run), seat),
    )


if __name__ == "__main__":
    sys.exit(main())
