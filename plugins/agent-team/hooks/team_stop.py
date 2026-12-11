#!/usr/bin/env python3
"""team_stop: the agent-team plugin's hook for a seat about to end its turn.

It starts the second AI on what the seat just did (scripts/checker.py), which the seat does not wait
for. And it keeps the seat going, once a turn, while the open PR of the ticket it holds now needs work
(the one it has taken, else one it put in review; unless a push of its own runs there, whose pre-push
hook is still on it), a server it started for
a ticket in review still runs, or it has not answered a mistake. A held seat may always stop.
"""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path

import calls
import board
import holds
import pg
import team_start
from team_after import check
from team_guard import git

# seconds the PR reads may take: a gh read waits up to 60, and every CLI gives this hook 30 in all
LIMIT = 20


class Late(Exception):
    """GitHub was too slow to answer inside the hook's time."""


def late(*_: object) -> None:
    raise Late


def pushing(worktree: str, seat: str, run: Path) -> bool:
    """Whether a `git push` that `seat` started (its TEAM_SEAT and TEAM_RUN) runs in `worktree` now."""
    procs = (line.split(None, 1) for line in holds.output(["ps", "ax", "-o", "pid=,command="]).splitlines())
    pids = [p[0] for p in procs if len(p) == 2 and Path(p[1].split()[0]).name == "git" and git(p[1].split())[0][:1] == ["push"]]
    if not pids:
        return False
    pid, root = "", Path(worktree).resolve()
    for line in holds.output(["lsof", "-w", "-a", "-d", "cwd", "-p", ",".join(pids), "-Fpn"]).splitlines():
        if line[:1] == "p":
            pid = line[1:]
        elif line[:1] == "n" and Path(line[1:]).is_relative_to(root) and holds.started_by(pid, seat, run):
            return True
    return False


def unfinished(run: Path, seat: str) -> str | None:
    """What `seat` still has to do before it stops; None when it may."""
    events = board.read_events(run)[0]
    if seat in board.holds_now(run, events):
        return None
    todo = [
        f'mistake {m["n"]} has no answer ({m["what"]} {m["fix"]} Then `board answer {m["n"]} "<what you did>"`)'
        for m in board.mistakes(run, events)
        if m["for_seat"] == seat and m["told"] and not m["answer"]
    ]
    mine = [
        t
        for t in board.run_tickets(events, team_start.run_id(run)).values()  # not one another run picked up
        if (t["seat"] or t["owner"]) == seat and t["state"] in ("taken", "review")
    ]
    taken = any(t["state"] == "taken" for t in mine)  # once it holds a new ticket, an earlier PR is not its
    for t in mine:
        held = t["state"] == "taken" or not taken
        mid_push = board.workdir(t) and pushing(t["worktree"], seat, run)  # its pre-push hook is on it
        if held and t["pr"] and board.unmerged(t) and not mid_push and (needs := board.pr_checked(run, t)):
            todo.append(f"PR {t['pr']} ({t['id']}) has {needs}")
        up = holds.left_running(t["worktree"], seat, run) if t["state"] == "review" and board.workdir(t) else []
        if up:
            todo.append(f"still running in {t['worktree']}: {', '.join(up)}")
    return "; ".join(todo) or None


def main() -> int:
    call = calls.read()
    run, seat = os.environ.get("TEAM_RUN"), os.environ.get("TEAM_SEAT")
    if call is None or not run or not seat:
        return 0
    os.environ.setdefault("BOARD_LOCK_WAIT", "10")  # inside the hook's own time limit
    check(Path(run), seat, call)
    if call.again or seat == "orchestrator":
        return 0
    signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, LIMIT)
    try:
        todo = unfinished(Path(run), seat)
    except (board.BoardError, pg.PgError, OSError, ValueError, Late):  # the board or GitHub cannot be read
        return 0
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    if not todo:
        return 0
    return calls.keep_going(call, f"Not finished: {todo}. Do it now. If you are waiting for an answer, say whose, and stop.")


if __name__ == "__main__":
    sys.exit(main())
