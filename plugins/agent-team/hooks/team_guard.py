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
  - `gh pr merge` of a PR that did not pass `board ready` at the commit the command merges;
  - everything a held seat could ship (scripts/holds.py): an edit, a commit, a push, a PR opened or
    merged, a ticket assigned. A seat is held until it has opened the skills for its ticket in this
    session, which this hook sees it do, while the orchestrator or the person has it stopped, and
    after the same mistake twice (scripts/checker.py).

Anything else, and anything outside a team run, passes. Every CLI a seat runs calls this hook;
calls.py reads the call and answers it. A board it cannot read lets the call pass: the board's own
commands still refuse the ticket.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import calls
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


# git's options, before its verb, that take a value
GIT_VALUES = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--attr-source")
# `gh pr merge`'s options that take a value
MERGE_VALUES = ("-b", "--body", "-F", "--body-file", "-t", "--subject", "-A", "--author-email")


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


def git(words: list[str]) -> tuple[list[str], list[str]]:
    """A git command line's words from its verb on, and the folders its `-C` options name."""
    rest, dirs = words[1:], []
    while rest and rest[0].startswith("-"):
        if rest[0] == "-C":
            dirs += rest[1:2]
        rest = rest[2:] if rest[0] in GIT_VALUES else rest[1:]
    return rest, dirs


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
        rest, dirs = git(w)
        at = here[scope]
        for d in dirs:
            at = at / Path(d).expanduser()
        if rest[:1] == ["push"]:
            out.append(str(at))
    return out


def no_repo(words: list[str]) -> list[str]:
    """A gh command's words without the repo it names, which may stand before its verb."""
    out, rest = [], list(words)
    while rest:
        word = rest.pop(0)
        if word in ("-R", "--repo"):
            rest = rest[1:]
        elif not word.startswith(("-R", "--repo=")):
            out.append(word)
    return out


def ships(text: str) -> bool:
    """Whether a command line commits, pushes, opens or merges a PR, or assigns a ticket."""
    for w, _ in simple_commands(text):
        name, rest = Path(w[0]).name, w[1:]
        if name == "git" and git(w)[0][:1] in (["commit"], ["push"]):
            return True
        if name == "gh" and no_repo(rest)[:2] in (["pr", "create"], ["pr", "merge"]):
            return True
        if any(Path(x).name in ("team", "team.py") for x in w[:2]) and "assign" in rest:  # or python3 team.py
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
    rules = board.holds_now(run, events).get(seat, {})
    stop = rules.get("stop") or rules.get("repeat")
    if stop is None:
        return None
    by = f"stopped by {stop['by']}" if "stop" in rules else "a mistake you were told about before"
    who = board.human.name() if seat == "orchestrator" else "the orchestrator"
    return f"{stop.get('text')} ({by}; {who} ends it with `board release {seat}`)"


def merges(text: str) -> list[tuple[str, str]]:
    """The PR number and the commit of each `gh pr merge` in `text`, "" for one it does not name."""
    out = []
    for w, _ in simple_commands(text):
        words = no_repo(w[1:])
        if Path(w[0]).name != "gh" or words[:2] != ["pr", "merge"]:
            continue
        pr, head, rest = "", "", words[2:]
        while rest:
            word = rest.pop(0)
            if word == "--match-head-commit":
                head = rest.pop(0) if rest else ""
            elif word.startswith("--match-head-commit="):
                head = word.partition("=")[2]
            elif word in MERGE_VALUES:
                rest = rest[1:]
            elif not word.startswith("-"):
                pr = word.rstrip("/").rpartition("/")[2]
        out.append((pr, head))
    return out


def not_ready(run: Path, text: str) -> str | None:
    """Why a merge in `text` is refused; None when there is none, or it passed."""
    for pr, head in merges(text):
        if not pr.isdigit() or not board.was_ready(board.read_events(run)[0], pr, head):
            n = pr if pr.isdigit() else "<n>"
            return (
                f"merge refused: PR {n} has not passed `board ready` at {head or 'a commit you name'}. Run `board ready "
                f"{n}`, then `gh pr merge {n} --squash --match-head-commit <the head it prints>`"
            )
    return None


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
    call = calls.read()
    if call is None:
        return 0
    run, tool, session = os.environ["TEAM_RUN"], call.tool, call.session
    if tool in SUBAGENT_TOOLS:
        return calls.deny(
            call,
            f"{tool} is off in a team run: the team is the network. Hand the work to a seat "
            "through the orchestrator, or do it in this session.",
        )
    text = str(call.given.get("command") or "") if tool == "Bash" else ""
    seat = os.environ.get("TEAM_SEAT")
    os.environ.setdefault("BOARD_LOCK_WAIT", "10")  # inside the hook's own time limit
    if seat:
        try:
            skills = holds.opened(tool, call.given) if tool in ("Read", "Skill", "Bash") else []
            if skills:
                saw(Path(run), seat, session, skills)
            why = None
            if tool in EDIT_TOOLS or ships(text):
                why = held(Path(run), seat, session)
        except UNREADABLE:
            why = None
        if why:
            return calls.deny(call, f"you are held: {why}")
    if tool != "Bash":
        return 0
    cli = headless(text)
    if cli:
        return calls.deny(
            call,
            f"`{cli}` starts a headless agent, which a team run does not use. The one local "
            "review per ticket is `python3 <plugin>/scripts/review.py <ticket>`.",
        )
    why = None
    try:
        why = not_ready(Path(run), text)
        for where in push_dirs(text, call.cwd):
            held_by = stopped_branch(Path(run), where)
            why = why or (f"push refused: {held_by}" if held_by else None)
    except UNREADABLE:  # what it refused before that still is
        pass
    return calls.deny(call, why) if why else 0


if __name__ == "__main__":
    sys.exit(main())
