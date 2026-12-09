#!/usr/bin/env python3
"""team_guard: the agent-team plugin's PreToolUse hook. It acts only inside a team run, a session
whose environment has TEAM_RUN (the launchers export it in every seat, the orchestrator's too).

There it refuses:
  - the Agent, Task and Workflow tools: the team is the network, so a seat starts no subagents;
  - a Bash command that starts a headless agent CLI (`claude -p`, `codex exec`, `cursor-agent -p`,
    `grok -p`, `gemini -p`, `pi -p`): the one local review per ticket runs through
    scripts/review.py, which this check lets pass. It reads the command line (shell_commands.py),
    so a script file that starts one is not seen;
  - a `git push` from a branch whose ticket is held by the defect-class stop (`board.py finding`),
    until the orchestrator records `board.py ruling <id> redesign`;
  - everything a held seat could ship (scripts/holds.py): an edit, a commit, a push, a PR opened or
    merged, a ticket assigned. A seat is held until it has opened the skills for its ticket in this
    session, which this hook sees it do, and while the orchestrator or the person has it stopped.

Anything else, and anything outside a team run, passes. The hook reads the call as JSON on stdin
and, to refuse, prints the PreToolUse deny decision that Claude Code and Codex both take (Codex seats
get the hook on their launch line, from orchestra.py). A board it cannot read lets the call pass: the
board's own commands still refuse the ticket.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import board
import holds
import pg
from shell_commands import Scope, simple_commands

SUBAGENT_TOOLS = {"Agent", "Task", "Workflow"}
EDIT_TOOLS = {"Edit", "MultiEdit", "Write", "NotebookEdit", "apply_patch"}
UNREADABLE = (board.BoardError, pg.PgError, OSError, ValueError)  # the board cannot be read
PRINT_FLAGS = {"-p", "--print"}
# CLI -> the arguments that make it headless
HEADLESS = {
    "claude": PRINT_FLAGS,
    "cursor-agent": PRINT_FLAGS,
    "grok": PRINT_FLAGS,
    "gemini": PRINT_FLAGS,
    "pi": PRINT_FLAGS,
    "codex": {"exec", "e"},
}


def deny(reason: str) -> int:
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
        )
    )
    return 0


def headless(text: str) -> str | None:
    """The headless agent CLI `text` would start, as typed; None when it starts none."""
    for w, _ in simple_commands(text):
        name = Path(w[0]).name
        flags = HEADLESS.get(name)
        if flags is None:
            continue
        args = w[1:]
        if name == "codex":
            hit = bool(args) and args[0] in flags
        else:
            hit = any(a in flags or a.startswith("--print=") for a in args)
        if hit:
            return " ".join(w[:2])
    return None


def push_dirs(text: str, cwd: str) -> list[str]:
    """The directory each `git push` in `text` runs in: `cwd`, moved by every `cd` or `pushd`
    before it in the same shell (a subshell's `cd` ends with it) and by the push's own `git -C`. A
    `cd -` is not followed."""
    here: dict[Scope, Path] = {(): Path(cwd)}
    out = []
    for w, scope in simple_commands(text):
        for n in range(1, len(scope) + 1):  # a subshell starts where the shell around it is
            here.setdefault(scope[:n], here[scope[: n - 1]])
        name = Path(w[0]).name
        if name in ("cd", "pushd"):
            if len(w) == 1:
                here[scope] = Path.home()
            elif w[1] != "-":
                here[scope] = here[scope] / Path(w[1]).expanduser()
            continue
        if name != "git":
            continue
        rest, at = w[1:], here[scope]
        while rest and rest[0] in ("-C", "-c"):
            if rest[0] == "-C" and len(rest) > 1:
                at = at / Path(rest[1]).expanduser()
            rest = rest[2:]
        if rest and rest[0] == "push":
            out.append(str(at))
    return out


def ships(text: str) -> bool:
    """Whether a command line commits, pushes, opens or merges a PR, or assigns a ticket."""
    for w, _ in simple_commands(text):
        name, rest = Path(w[0]).name, w[1:]
        while name == "git" and rest and rest[0] in ("-C", "-c"):
            rest = rest[2:]
        if name == "git" and rest[:1] in (["commit"], ["push"]):
            return True
        if name == "gh" and rest[:2] in (["pr", "create"], ["pr", "merge"]):
            return True
        if name in ("team", "team.py") and "assign" in rest:
            return True
    return False


def saw(run: Path, seat: str, session: str, skills: list[str]) -> None:
    """Record the skills `seat` just opened, once a session each."""
    with board.locked(run):
        new = holds.unread(board.read_events(run)[0], seat, session, skills)
        rows = [
            board.event(seat, "read", board.NO_TICKET, skill=s, session=session, text=f"read {s}")
            for s in new
        ]
        if rows:
            board.store.store_for(run).append_events(rows)


def held(run: Path, seat: str, session: str) -> str | None:
    """Why `seat` may ship nothing now; None when it may."""
    events = board.read_events(run)[0]
    left = holds.unread(events, seat, session, board.wanted_skills(board.fold(events), seat))
    files = ", ".join(f"{s}/SKILL.md" for s in left)
    broke = None
    if left:
        broke = f"read these in full (your read tool, or cat), under {board.roles.SKILLS}, then carry on: {files}"
    try:
        board.rule(run, seat, "skills", broke, events=events)
    except board.Refused as e:
        return str(e)
    stop = board.holds_now(run, events).get(seat, {}).get("stop")
    if stop is None:
        return None
    who = board.human.name() if seat == "orchestrator" else "the orchestrator"
    return f"{stop.get('text')} (stopped by {stop['by']}; {who} ends it with `board release {seat}`)"


def stopped_branch(run: Path, cwd: str) -> str | None:
    """The board's refusal when the branch checked out in `cwd` belongs to a stopped ticket."""
    r = subprocess.run(
        ["git", "-C", cwd, "symbolic-ref", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    branch = r.stdout.strip()
    if r.returncode != 0 or not branch:
        return None
    for t in board.tickets_now(run).values():
        if t["branch"] == branch and t["stop"]:
            return board.stopped(t)
    return None


def main() -> int:
    run = os.environ.get("TEAM_RUN")
    if not run:
        return 0
    try:
        call = json.load(sys.stdin)
    except ValueError:
        return 0
    tool = call.get("tool_name")
    if tool in SUBAGENT_TOOLS:
        return deny(
            f"{tool} is off in a team run: the team is the network. Hand the work to a seat "
            "through the orchestrator, or do it in this session."
        )
    given = call.get("tool_input")
    given = given if isinstance(given, dict) else {}
    text = str(given.get("command") or "") if tool == "Bash" else ""
    seat, session = os.environ.get("TEAM_SEAT"), str(call.get("session_id") or "")
    os.environ.setdefault("BOARD_LOCK_WAIT", "10")  # inside the hook's own time limit
    if seat:
        try:
            skills = holds.opened(tool, given) if tool in ("Read", "Skill", "Bash") else []
            if skills:
                saw(Path(run), seat, session, skills)
            why = None
            if tool in EDIT_TOOLS or ships(text):
                why = held(Path(run), seat, session)
        except UNREADABLE:
            why = None
        if why:
            return deny(f"you are held: {why}")
    if tool != "Bash":
        return 0
    cli = headless(text)
    if cli:
        return deny(
            f"`{cli}` starts a headless agent, which a team run does not use. The one local "
            "review per ticket is `python3 <plugin>/scripts/review.py <ticket>`."
        )
    for where in push_dirs(text, str(call.get("cwd") or os.getcwd())):
        try:
            why = stopped_branch(Path(run), where)
        except UNREADABLE:  # left to `board.py ready`
            why = None
        if why:
            return deny(f"push refused: {why}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
