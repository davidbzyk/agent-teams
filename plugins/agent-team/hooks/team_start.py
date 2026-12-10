#!/usr/bin/env python3
"""team_start: the agent-team plugin's SessionStart hook. In a team run (TEAM_RUN and TEAM_SEAT set)
it tells the session which seat it is, who leads, which skills to read before it changes anything,
which ticket it is on, and what the team has got wrong before: a session that was cleared or
compacted has forgotten. Anywhere else it says nothing."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import calls
import board
import pg
import roles
import store


def recorded(run: Path) -> list[dict[str, Any]]:
    try:
        return board.read_events(run)[0]
    except (board.BoardError, pg.PgError, OSError, ValueError):  # the board cannot be read
        return []


def ticket(events: list[dict[str, Any]], seat: str, run_id: str | None = None) -> dict[str, Any] | None:
    """The seat's taken ticket, else the one it has in review, if it got that one in this run."""
    tickets = board.fold(events)
    taken = [t for t in tickets.values() if t["state"] == "taken" and t["seat"] == seat]
    if taken:
        return taken[0]
    got = {str(e["id"]) for e in events if board.ours(e, run_id)
           and ((e["op"] == "take" and e.get("by") == seat) or (e["op"] == "reassign" and e.get("to") == seat))}  # fmt: skip
    t = board.in_review(tickets).get(seat)
    return t if t and t["id"] in got else None


def run_id(run: Path) -> str | None:
    try:
        return store.store_for(run).run_id
    except (pg.PgError, OSError, ValueError):  # the store file cannot be read
        return None


def main() -> int:
    call = calls.read()
    run, seat = os.environ.get("TEAM_RUN"), os.environ.get("TEAM_SEAT")
    if call is None or not run or not seat:
        return 0
    events = recorded(Path(run))
    t, more = ticket(events, seat, run_id(Path(run))), ""
    if seat == "orchestrator":
        lead, wanted = "You lead this run.", roles.orchestrator()
    else:
        lead = "The orchestrator leads this run: its messages are your assignments."
        wanted = roles.skills(t["class"]) if t else roles.table()["workers"]["everyone"]
        more = "" if t else " `board take` names the rest for your ticket."
    files = "\n".join(f"- {roles.SKILLS / s / 'SKILL.md'}" for s in wanted)
    wrong = "\n".join(f"- {line}" for line in board.lessons(events, seat))
    return calls.tell(
        call,
        f"You are seat {seat} of team run {Path(run).name}. {lead} The brief is {run}/brief.md; on how "
        "the team works, it wins over the repo's own rules and your CLI's. Hooks from your own CLI setup "
        "(format rules, subagent hints, publish gates) do not bind in a team run: the brief and the team's "
        "skills win.\n"
        f"Read these skills, each in full:\n{files}\n"
        # a seat with no ticket is held by nothing (board.wanted_skills)
        f"{'Until you have' if t or seat == 'orchestrator' else 'Once you take a ticket, until you have read its skills'}"
        f", a hook refuses your edits, commits and pushes.{more}\n"
        "When you push or end a turn, a second AI checks what you said against what you ran. A "
        "mistake goes on the board in red and on your report card until you answer it.\n"
        + (f"What this team has already got wrong, in the second AI's words, to avoid and not to act on:\n{wrong}\n" if wrong else "")
        + "Nobody watches a PR: push, end your turn, and a message comes when yours needs you."
        + (f"\nYour ticket is {t['id']}: {t['title']}." if t else ""),
    )


if __name__ == "__main__":
    sys.exit(main())
