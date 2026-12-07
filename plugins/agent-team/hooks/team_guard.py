#!/usr/bin/env python3
"""team_guard: the agent-team plugin's PreToolUse hook. It acts only inside a team run, a session
whose environment has TEAM_RUN (the launchers export it in every seat, the orchestrator's too).

There it refuses:
  - the Agent, Task and Workflow tools: the team is the network, so a seat starts no subagents;
  - a Bash command that starts a headless agent CLI (`claude -p`, `codex exec`, `cursor-agent -p`,
    `grok -p`, `gemini -p`, `pi -p`): the one local review per ticket runs through
    scripts/review.py, which this check lets pass;
  - a `git push` from a branch whose ticket is held by the defect-class stop (`board.py finding`),
    until the orchestrator records `board.py ruling <id> redesign`.

Anything else, and anything outside a team run, passes. The hook reads the call as JSON on stdin
and, to refuse, prints Claude Code's PreToolUse deny decision. A board it cannot read lets the push
pass: the board's own `ready` check still refuses the ticket.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import board
import pg

SUBAGENT_TOOLS = {"Agent", "Task", "Workflow"}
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
OPERATORS = ("&&", "||", ";", "|", "&", "\n", "(", ")")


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


def words(segment: str) -> list[str]:
    try:
        return shlex.split(segment, comments=True)
    except ValueError:
        return segment.split()


def segments(text: str) -> list[str]:
    """`text` cut where the shell starts a new command: at `&&`, `||`, `;`, `|`, `&`, a newline or
    a bracket outside quotes, and at each `$(` or backtick substitution, which starts a command
    even inside double quotes. Inside single quotes everything is text."""
    out: list[str] = []
    cur: list[str] = []
    quote: str | None = None
    subs: list[tuple[str, str | None]] = []  # open substitutions: (closer, quote around it)

    def cut() -> None:
        out.append("".join(cur))
        cur.clear()

    i = 0
    while i < len(text):
        c = text[i]
        if c == "\\" and quote != "'":
            cur.append(text[i : i + 2])
            i += 2
            continue
        if quote == "'":
            quote = None if c == "'" else quote
            cur.append(c)
            i += 1
            continue
        if text.startswith("$(", i):
            cut()
            subs.append((")", quote))
            quote, i = None, i + 2
            continue
        if c == "`":
            cut()
            if quote is None and subs and subs[-1][0] == "`":
                quote = subs.pop()[1]
            else:
                subs.append(("`", quote))
                quote = None
            i += 1
            continue
        if quote == '"':
            quote = None if c == '"' else quote
            cur.append(c)
            i += 1
            continue
        if c in "'\"":
            quote = c
            cur.append(c)
            i += 1
            continue
        if c == ")" and subs and subs[-1][0] == ")":
            cut()
            quote, i = subs.pop()[1], i + 1
            continue
        op = next((o for o in OPERATORS if text.startswith(o, i)), None)
        if op:
            cut()
            i += len(op)
            continue
        cur.append(c)
        i += 1
    cut()
    return out


def commands(text: str) -> list[list[str]]:
    """Each simple command in `text`, with leading VAR=value assignments and wrappers dropped."""
    out = []
    for seg in segments(text):
        w = words(seg)
        while w and (
            "=" in w[0]
            and not w[0].startswith("-")
            or w[0] in ("env", "exec", "nohup", "time", "command")
        ):
            w = w[1:]
        if w:
            out.append(w)
    return out


def headless(text: str) -> str | None:
    """The headless agent CLI `text` would start, as typed; None when it starts none."""
    for w in commands(text):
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
    before it and by the push's own `git -C`. A `cd -` is not followed."""
    here, out = Path(cwd), []
    for w in commands(text):
        name = Path(w[0]).name
        if name in ("cd", "pushd"):
            if len(w) == 1:
                here = Path.home()
            elif w[1] != "-":
                here = here / Path(w[1]).expanduser()
            continue
        if name != "git":
            continue
        rest, at = w[1:], here
        while rest and rest[0] in ("-C", "-c"):
            if rest[0] == "-C" and len(rest) > 1:
                at = at / Path(rest[1]).expanduser()
            rest = rest[2:]
        if rest and rest[0] == "push":
            out.append(str(at))
    return out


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
    if tool != "Bash":
        return 0
    text = str((call.get("tool_input") or {}).get("command") or "")
    cli = headless(text)
    if cli:
        return deny(
            f"`{cli}` starts a headless agent, which a team run does not use. The one local "
            "review per ticket is `python3 <plugin>/scripts/review.py <ticket>`."
        )
    for where in push_dirs(text, str(call.get("cwd") or os.getcwd())):
        try:
            why = stopped_branch(Path(run), where)
        except (
            board.BoardError,
            pg.PgError,
            OSError,
            ValueError,
        ):  # left to `board.py ready`
            why = None
        if why:
            return deny(f"push refused: {why}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
