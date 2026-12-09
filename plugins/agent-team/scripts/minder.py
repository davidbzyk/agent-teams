#!/usr/bin/env python3
"""minder: the script that watches a run's PRs, so that no seat does.

  minder.py --run RUN_DIR [--once]

Every minute it reads all the run's open PRs from GitHub in one query, about 4 of the 5,000 points an
hour GitHub gives an account. No model runs. It messages the seat whose PR it is, once for each:

  - a review round: every new thread in one message, with what the reviewers wrote, once every review
    bot has finished at the head (or twenty minutes after the first thread, if one never does);
  - a person's comment;
  - checks that failed, or a conflict with its base, at the PR's head;
  - a clean PR that nobody has recorded a real run of.

So a seat that has pushed ends its turn, and the message wakes it. The orchestrator hears when a PR
passes `board ready`, gets the news of one whose seat is gone, hears when the default branch breaks,
and hears every ten minutes about a server a seat left running, until it is down.

What was told is a `pr` event in the run's record, written once the message has gone: a seat that
could not take it is tried again a minute later. A read GitHub refuses is asked again too.
One minder per run; each launcher starts it, and it ends when the run's workspace is another run's.
"""

from __future__ import annotations

import argparse
import fcntl
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board
import holds
import pg

EVERY = 60  # seconds between reads
NAG = 600  # seconds between messages about a server left running
ROUND = 1200  # seconds a new thread waits for the bots still reviewing: one hung for 76 minutes (2026-12-07)
SHOWN = 1500  # characters of a thread or comment in the message
RED = ("FAILURE", "ERROR")
THREAD = "review threads are open: fix every valid one in one push"
OPEN_PRS = (  # one line: gh passes it as a field. A list inside a list here costs 100 points, not 4
    "query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) {"
    " defaultBranchRef { name target { ... on Commit { oid statusCheckRollup { state } } } }"
    " pullRequests(states: OPEN, first: 100) { nodes { number headRefOid mergeable"
    " reviewThreads(last: 100) { totalCount nodes { id isResolved } }"
    " comments(last: 20) { nodes { id viewerDidAuthor author { __typename } } }"
    " commits(last: 1) { nodes { commit { statusCheckRollup { state } } } } } } } }"
)
OPENED = (
    "query($id: ID!) { node(id: $id) { ... on PullRequestReviewThread {"
    " comments(first: 1) { nodes { createdAt } } } } }"
)
WROTE = "... on Comment { body author { login } }"
WORDS = (
    "query($id: ID!) { node(id: $id) { ... on PullRequestReviewThread { path line"
    f" comments(last: 3) {{ nodes {{ url {WROTE} }} }} }} ... on IssueComment {{ url }} {WROTE} }} }}"
)


def news(pr: dict[str, Any], told: set[str]) -> dict[str, str]:
    """What the seat of open PR `pr` has not been told: key -> sentence. A thread's or a comment's key
    is its GitHub id; the rest are about the PR's head, so a push makes them news again."""
    head = pr["headRefOid"]
    tips = pr["commits"]["nodes"]
    now = {t["id"]: THREAD for t in pr["reviewThreads"]["nodes"] if not t["isResolved"]}
    for c in pr["comments"]["nodes"]:
        if not c["viewerDidAuthor"] and (c["author"] or {}).get("__typename") == "User":
            now[c["id"]] = "a person commented"
    if tips and board.rollup(tips[0]["commit"]) in RED:
        now[f"checks {head}"] = "its checks failed"
    if pr["mergeable"] == "CONFLICTING":
        now[f"conflict {head}"] = "it conflicts with its base"
    return {k: text for k, text in now.items() if k not in told}


def quiet(pr: dict[str, Any]) -> bool:
    """Whether nothing is left on the PR but, perhaps, a review still running."""
    tips = pr["commits"]["nodes"]
    return (
        pr["mergeable"] == "MERGEABLE"
        and all(t["isResolved"] for t in pr["reviewThreads"]["nodes"])
        and bool(tips)
        and board.rollup(tips[0]["commit"]) in ("SUCCESS", "none")
    )


def reviewed(number: int, cwd: str) -> bool:
    """Whether every review bot has finished at PR `number`'s head."""
    _, p, _ = board.whole_pr(number, cwd, None)
    return not board.unreviewed(p, lambda oid: board.commit_suites(oid, cwd, None))[0]


def age(key: str, cwd: str) -> float:
    """How many seconds ago thread `key` was opened."""
    n = (board.gh_graphql({"id": key}, cwd, None, OPENED).get("data") or {}).get("node") or {}
    said = (n.get("comments") or {}).get("nodes")
    return (datetime.now(UTC) - datetime.fromisoformat(said[0]["createdAt"])).total_seconds() if said else 0


def in_round(new: dict[str, str], pr: dict[str, Any], cwd: str) -> dict[str, str]:
    """`new` without its threads while a bot is still reviewing: a seat gets a round in one message."""
    threads = [k for k, text in new.items() if text == THREAD]  # the oldest first
    if not threads or age(threads[0], cwd) >= ROUND or reviewed(pr["number"], cwd):
        return new
    return {k: text for k, text in new.items() if text != THREAD}


def words(key: str, cwd: str) -> str:
    """What the reviewers wrote in thread or comment `key`."""
    n = (board.gh_graphql({"id": key}, cwd, None, WORDS).get("data") or {}).get("node") or {}
    said = n["comments"]["nodes"] if "comments" in n else [n]
    at = f"{n['path']}:{n.get('line') or '?'}\n" if n.get("path") else ""
    return at + "\n".join(
        f"{(c.get('author') or {}).get('login')}: {str(c.get('body'))[:SHOWN]}\n{c.get('url')}" for c in said
    )


def send(run: Path, seat: str, text: str, by: str = "minder") -> bool:
    """Message a seat; whether it went."""
    script = Path(__file__).resolve().parent / "team.py"
    argv = [sys.executable, str(script), "--run", str(run), "send", seat, "-", "--from", by]
    r = subprocess.run(argv, input=text, capture_output=True, text=True, check=False)
    if r.returncode:
        print(f"minder: {seat}: {(r.stderr or r.stdout).strip()}", file=sys.stderr, flush=True)
    return r.returncode == 0


def passes(run: Path, number: int, cwd: str) -> bool:
    """Whether `board ready` passes for PR `number`."""
    script = Path(__file__).resolve().parent / "board.py"
    argv = [sys.executable, str(script), "--run", str(run), "ready", str(number)]
    return subprocess.run(argv, capture_output=True, cwd=cwd, check=False).returncode == 0


def record(run: Path, op: str, text: str, **fields: Any) -> None:
    e = board.event("minder", op, board.NO_TICKET, text=text, **fields)
    board.change(run, lambda _: [e])


def repos(run: Path, tickets: list[dict[str, Any]]) -> dict[str, tuple[str, list[dict[str, Any]]]]:
    """The repo the run was started in, and each repo a ticket's PR is in: its remote -> a folder in
    it, and its tickets whose PR is not merged. A ticket whose worktree is gone is in the first."""
    home = str(board.roster_file(run).get("dir") or "")
    of: dict[str, list[dict[str, Any]]] = {home: []} if home else {}  # folder -> its tickets
    for t in tickets:
        if t["pr"] and (cwd := board.workdir(t) or home):
            of.setdefault(cwd, []).append(t)
    out: dict[str, tuple[str, list[dict[str, Any]]]] = {}
    for cwd, mine in of.items():
        if remote := board.git(cwd, "remote", "get-url", "origin"):
            out.setdefault(remote, (cwd, []))[1].extend(t for t in mine if board.unmerged(t))
    return out


def look(run: Path) -> None:
    """Read every open PR of the run once, and tell the seats what is new."""
    events = board.read_events(run)[0]
    seats = board.roster(run)
    tabs, _ = board.live_reading(run)
    if tabs is not None and not set(tabs) & set(seats):  # nobody is there to tell
        return
    told = {str(k) for e in events if e["op"] == "pr" for k in e.get("keys") or []}
    for remote, (cwd, mine) in repos(run, list(board.fold(events).values())).items():
        repo = (board.gh_graphql({}, cwd, None, OPEN_PRS).get("data") or {}).get("repository") or {}
        open_ = {str(p["number"]): p for p in (repo.get("pullRequests") or {}).get("nodes") or []}
        trunk(run, remote, repo.get("defaultBranchRef") or {}, events)
        for t in mine:
            pr = open_.get(str(t["pr"]))
            if pr is None:
                continue
            if pr["reviewThreads"]["totalCount"] > 100:
                ids = board.open_threads(pr["number"], cwd)
                pr["reviewThreads"]["nodes"] = [{"id": i, "isResolved": False} for i in ids]
            new = in_round(news(pr, told), pr, cwd)
            ready, norun = f"ready {pr['headRefOid']}", f"norun {pr['headRefOid']}"
            if not new and quiet(pr):
                if not t["ran"] and t["class"] not in board.NOT_RUN:
                    if norun not in told:
                        how = f"`board ran {t['id']} <command>`"
                        new = {norun: f"it is clean, and no real run of it is recorded: run what it changed with {how}"}
                elif ready not in told and passes(run, pr["number"], cwd):
                    new = {ready: "it passes `board ready`"}
            if not new:
                continue
            owner = t["seat"] or t["owner"]
            there = owner in seats and (tabs is None or owner in tabs)
            to = owner if there and ready not in new else "orchestrator"
            whose = "" if to == owner else f" ({owner}'s)"
            text = f"PR {t['pr']} ({t['id']}){whose}: {'; '.join(dict.fromkeys(new.values()))}."
            written = [words(k, cwd) for k in new if " " not in k]
            full = "\n\n".join([text, *written, *(["Check each against the code before you act on it."] if written else [])])
            if send(run, to, full):
                record(run, "pr", text, keys=list(new), about=t["id"], for_seat=to)


def trunk(run: Path, remote: str, ref: dict[str, Any], events: list[dict[str, Any]]) -> None:
    """Record and report when a repo's default branch breaks, and when it passes again. Checks still
    running say nothing."""
    state = board.rollup(ref.get("target"))
    if state not in (*RED, "SUCCESS"):
        return
    was = [e for e in events if e["op"] == "trunk" and e.get("repo") == remote]
    red = state in RED
    if red == bool(was and was[-1].get("red")):
        return
    text = f"{ref['name']} {'is failing its checks' if red else 'passes its checks again'} at {ref['target']['oid'][:8]}"
    if not red or send(run, "orchestrator", f"{text}. Find which merge broke it, and give the fix to a seat."):
        record(run, "trunk", text, repo=remote, red=red)


def nag(run: Path) -> None:
    """Tell the orchestrator about each server a seat left running, and end the hold once it is down."""
    events = board.read_events(run)[0]
    tickets = board.fold(events)
    for seat, rules in board.holds_now(run, events).items():
        t = tickets.get(str((rules.get("running") or {}).get("about")))
        if t is None or not board.workdir(t):
            continue
        up = holds.left_running(t["worktree"], seat, run)
        if not up:
            board.rule(run, seat, "running", None)
        else:
            send(run, "orchestrator", f"{seat} still has this running in {t['worktree']}: {', '.join(up)}. Have it stopped.")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="minder.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--run", required=True)
    p.add_argument("--once", action="store_true", help="read once and stop")
    args = p.parse_args(argv)
    run = Path(args.run).expanduser().resolve()
    if not run.is_dir():
        print(f"minder: run folder {run} is missing", file=sys.stderr)
        return 2
    (run / "locks").mkdir(exist_ok=True)
    with (run / "locks" / "minder.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print(f"{run.name}: already minded")
            return 0
        nagged = time.monotonic()
        while run.is_dir():
            try:
                if board.live_reading(run)[1]:
                    break
                look(run)
                if time.monotonic() - nagged >= NAG:
                    nag(run)
                    nagged = time.monotonic()
            except (board.BoardError, pg.PgError, OSError) as e:  # asked again at the next read
                print(f"{datetime.now(UTC):%H:%M:%S} minder: {e}", file=sys.stderr, flush=True)
            if args.once:
                break
            time.sleep(EVERY)
    return 0


if __name__ == "__main__":
    sys.exit(main())
