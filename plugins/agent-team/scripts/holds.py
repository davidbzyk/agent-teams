"""holds: the rules a seat is held by until it fixes what it broke.

A hold is an event in the run's record, and so is the release that ends it. `skills`, `stop` and
`repeat` hold everything a seat could ship: the plugin's hook (hooks/team_guard.py) refuses its edits,
commits, pushes and PRs. The others refuse one board command until it would pass. A held seat can
always read, send messages and use the board.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import roles
from shell_commands import simple_commands

READERS = {"cat", "bat", "nl", "less", "more", "sed"}  # commands that print a file
# rule -> what the board says of a seat it holds
RULES = {
    "skills": "has not read its skills",
    "stop": "stopped",
    "repeat": "made a mistake it was told about",
    "own-pr": "its own PR needs work",
    "no-run": "no real run recorded",
    "running": "left a server running",
}


def open_holds(events: Iterable[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    """seat -> rule -> the hold event, for every hold in one run's events that no release ended."""
    held: dict[str, dict[str, dict[str, Any]]] = {}
    for e in events:
        rules = held.setdefault(str(e.get("for_seat")), {})
        if e["op"] == "hold":
            rules[str(e.get("rule"))] = e
        elif e["op"] == "release" and e.get("rule"):
            rules.pop(str(e["rule"]), None)
        elif e["op"] == "release":  # a person's or the orchestrator's: every hold
            rules.clear()
    return {seat: rules for seat, rules in held.items() if rules}


def unread(
    events: Iterable[dict[str, Any]], seat: str, session: str, wanted: list[str]
) -> list[str]:
    """The skills in `wanted` that `seat` has not opened in this session."""
    got = {
        e.get("skill")
        for e in events
        if e["op"] == "read" and e.get("by") == seat and e.get("session") == session
    }
    return [s for s in wanted if s not in got]


def opened(tool: str, given: dict[str, Any]) -> list[str]:
    """The skills a tool call opens: by name, or by the path of a file it reads. A command that only
    names the path (`ls`, `test -f`) opens nothing."""
    name = str(given.get("skill") or "").split(":")[-1] if tool == "Skill" else ""
    files = [str(given.get("file_path") or "")] if tool == "Read" else []
    if tool == "Bash":
        commands = simple_commands(str(given.get("command") or ""))
        files = [f for w, _ in commands if Path(w[0]).name in READERS for f in w[1:]]
    return [
        s
        for s in roles.every()
        if Path(s).name == name or any(Path(f).parts[-2:] == (Path(s).name, "SKILL.md") for f in files)
    ]


def output(argv: list[str]) -> str:
    """What a command prints; nothing when it cannot run."""
    try:
        return subprocess.run(argv, capture_output=True, text=True, check=False).stdout
    except OSError:
        return ""


def left_running(worktree: str, seat: str, run: Path) -> list[str]:
    """The servers `seat` left up in `worktree`, as "pid name": processes that listen on a port, work
    in that folder, and have the seat's TEAM_SEAT and TEAM_RUN. So a person's own server there never
    counts, nor do the tool servers a seat's CLI talks to over a pipe, nor the CLI itself."""
    above, pid = set(), str(os.getpid())
    while pid.isdigit() and pid not in above:
        above.add(pid)
        pid = output(["ps", "-o", "ppid=", "-p", pid]).strip()
    user = str(os.getuid())
    listening = output(["lsof", "-w", "-n", "-P", "-a", "-iTCP", "-sTCP:LISTEN", "-u", user, "-t"]).split()
    pids = [p for p in listening if p not in above]
    if not pids:
        return []
    root = Path(worktree).resolve()
    out = []
    pid = name = ""
    for line in output(["lsof", "-w", "-a", "-d", "cwd", "-p", ",".join(pids), "-Fpcn"]).splitlines():
        kind, value = line[:1], line[1:]
        if kind == "p":
            pid = value
        elif kind == "c":
            name = value
        elif kind == "n" and Path(value).is_relative_to(root) and started_by(pid, seat, run):
            out.append(f"{pid} {name}")
    return out


def started_by(pid: str, seat: str, run: Path) -> bool:
    """Whether process `pid` has `seat` and `run` in its environment."""
    env = output(["ps", "eww", "-o", "command=", "-p", pid])
    found = {k: v for k, v in re.findall(r"(?<!\S)(TEAM_SEAT|TEAM_RUN)=(.*?)(?=\s+\w+=|\s*$)", env)}
    return found.get("TEAM_SEAT") == seat and Path(found.get("TEAM_RUN", "")).resolve() == run.resolve()
