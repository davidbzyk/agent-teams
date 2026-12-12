#!/usr/bin/env python3
"""minder: the script that tells seats what the run's helpers found, so that no seat watches for it.

  minder.py --run RUN_DIR [--once]

Every minute it tells a seat each mistake the second AI (checker.py) called out and could not tell it,
and every ten minutes it tells the orchestrator about a server a seat left running, until it is down,
and about a seat that holds a ticket, sits idle and has written nothing for half an hour, and sends
again a seat's failed-turn notice that did not land.
No model runs. The run's PRs are hooks/pr_queue.py's, which uses the GitHub helpers here (`reviewed`,
`words`, `trunk`). One minder per run; each launcher starts it, and it ends when the run's workspace is
another run's.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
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
import store
import team

EVERY = 60  # seconds between reads
NAG = 600  # seconds between messages about a server left running
QUIET = 1800  # seconds a seat holding a ticket may write nothing: one sat at an account dialog for 9h45m (2026-12-12)
ROUND = 1200  # seconds to wait for the bots still reviewing: one hung for 76 minutes (2026-12-07)
RED = ("FAILURE", "ERROR")

WROTE = "... on Comment { body authorAssociation author { __typename login } }"
WORDS = (
    "query($id: ID!, $after: String) { node(id: $id) { ... on PullRequestReviewThread { path line"
    f" comments(first: 100, after: $after) {{ nodes {{ url {WROTE} }} pageInfo {{ hasNextPage endCursor }} }} }}"
    f" ... on IssueComment {{ url }} ... on PullRequestReview {{ url }} {WROTE} }} }}"
)


def insider(c: dict[str, Any]) -> bool:
    """Whether a person of the repo wrote comment `c`."""
    return (c.get("author") or {}).get("__typename") == "User" and c.get("authorAssociation") in (
        "OWNER", "MEMBER", "COLLABORATOR",
    )  # fmt: skip


def pushes(login: str, cwd: str | None) -> bool:
    """Whether `login` may push to the repo gh is asked in (admin, maintain or write): a member or
    collaborator can be read-only. False when GitHub does not say."""
    argv = ["gh", "api", f"repos/{{owner}}/{{repo}}/collaborators/{login}/permission"]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, check=False, cwd=cwd, timeout=60)
        got = json.loads(r.stdout) if r.returncode == 0 else {}
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    if not isinstance(got, dict):
        return False
    return got.get("permission") in ("admin", "write") or got.get("role_name") in ("admin", "maintain", "write")


def since(when: str) -> float:
    """How many seconds ago `when` was."""
    return (datetime.now(UTC) - datetime.fromisoformat(when)).total_seconds()


def reviewed(number: int, cwd: str) -> bool:
    """Whether every review bot has finished at PR `number`'s head."""
    _, p, _ = board.whole_pr(number, cwd, None)
    return not board.unreviewed(p, lambda oid: board.commit_suites(oid, cwd, None))[0]


def words(key: str, cwd: str) -> str:
    """What the reviewers wrote in thread or comment `key`. A bot has to be installed on the repo."""
    n = (board.gh_graphql({"id": key}, cwd, None, WORDS).get("data") or {}).get("node") or {}
    said = n["comments"]["nodes"] if "comments" in n else [n]
    page = n.get("comments") or {}
    while (page.get("pageInfo") or {}).get("hasNextPage"):  # every comment of the thread, the finding first
        more = {"id": key, "after": page["pageInfo"]["endCursor"]}
        page = ((board.gh_graphql(more, cwd, None, WORDS).get("data") or {}).get("node") or {}).get("comments") or {}
        said += page.get("nodes") or []
    out = [f"{n['path']}:{n.get('line') or '?'}"] if n.get("path") else []
    may: dict[str, bool] = {}  # login -> whether it pushes, asked once here
    for c in said:
        who = c.get("author") or {}
        login = str(who.get("login"))
        if insider(c) and login not in may:
            may[login] = pushes(login, cwd)
        known = who.get("__typename") == "Bot" or (insider(c) and may[login])
        body = str(c.get("body")) if known else "(not someone who can push to this repo: leave it, and tell the orchestrator)"
        out += [f"{who.get('login')}: {body}", str(c.get("url"))]
    return "\n".join(out)


def send(run: Path, seat: str, text: str, by: str = "minder", landed: bool = False) -> bool:
    """Message a seat; whether it went. One that was not seen to land went, unless `landed` asks
    for one seen to land (a message to an idle orchestrator can stay queued)."""
    script = Path(__file__).resolve().parent / "team.py"
    argv = [sys.executable, str(script), "--run", str(run), "send", seat, "-", "--from", by]
    r = subprocess.run(argv, input=text, capture_output=True, text=True, check=False)
    if r.returncode:
        complain(f"{seat}: {(r.stderr or r.stdout).strip()}")
    return r.returncode == 0 or (r.returncode == team.UNSEEN and not landed)


def record(run: Path, op: str, text: str, **fields: Any) -> None:
    e = board.event("minder", op, board.NO_TICKET, text=text, **fields)
    board.change(run, lambda _: [e])


def tell(run: Path) -> None:
    """Tell each seat the mistakes the second AI called out that it has not heard of. The checks and
    the watcher both do, one at a time."""
    (run / "locks").mkdir(exist_ok=True)
    with (run / "locks" / "tell.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        events, seats = board.read_events(run)[0], board.roster(run)
        called = board.mistakes(run, events)
        for m in called:
            seat = str(m["for_seat"])
            if seat not in seats:
                continue
            again = f" You have now done this {m['times']} times." if m["times"] > 1 else ""
            text = (
                f"WARNING, mistake {m['n']} ({m['kind']}): {m['what']} The line: {m['quote']!r}. {m.get('proof', '')}{again}"
                f" Do this now: {m['fix']} It is in red on the board until you answer:"
                f' `board answer {m["n"]} "<what you did, or why this is wrong>"`.'
            )
            lead = f"{seat} made the same mistake {m['times']} times ({m['kind']}, mistake {m['n']}): {m['what']}"
            lead += f' Look at it: `board hold {seat} "<why>"` stops it, `board wrong {m["n"]} "<why>"` strikes a wrong call.'
            if m["times"] >= 3:
                lead += (
                    f' Third time or more: hold it now with board hold {seat} "<why>" and give its takeovers'
                    " to another seat (orchestrator-loop, each wake)."
                )
            due = [] if m["told"] else [(seat, text)]
            due += [("orchestrator", lead)] if again and not m["lead"] and seat != "orchestrator" else []
            for to, text in due:
                if send(run, to, " ".join(text.split()), "checker"):
                    record(run, "told", f"told mistake {m['n']}", n=m["n"], for_seat=to)


def complain(text: str) -> None:
    print(f"{datetime.now(UTC):%H:%M:%S} minder: {text}", file=sys.stderr, flush=True)


def trunk(run: Path, repo: str, ref: dict[str, Any], events: list[dict[str, Any]]) -> None:
    """Report when a repo's default branch breaks, and record that and when it passes again. Checks
    still running say nothing."""
    state = board.rollup(ref.get("target"))
    if state not in (*RED, "SUCCESS"):
        return
    was = [e for e in events if e["op"] == "trunk" and e.get("repo") == repo]
    red = state in RED
    if red == bool(was and was[-1].get("red")):
        return
    text = f"{ref['name']} {'is failing its checks' if red else 'passes its checks again'} at {ref['target']['oid'][:8]}"
    if not red or send(run, "orchestrator", f"{text}. Find which merge broke it, and give the fix to a seat."):
        record(run, "trunk", text, repo=repo, red=red)


def nag(run: Path) -> None:
    """Tell the orchestrator about each server a seat left running, and end the hold once it is down."""
    events = board.read_events(run)[0]
    tickets = board.fold(events)
    for seat, rules in board.holds_now(run, events).items():
        t = tickets.get(str((rules.get("running") or {}).get("about")))
        if t is None:
            continue
        up = holds.left_running(t["worktree"], seat, run) if board.workdir(t) else []
        if not up:
            board.rule(run, seat, "running", None)
        else:
            send(run, "orchestrator", f"{seat} still has this running in {t['worktree']}: {', '.join(up)}. Have it stopped.")


def screen(run: Path, seat: str) -> tuple[str, str]:
    """The seat's pane state (busy, idle or missing) and its screen's last non-blank line."""
    roster = team.run_roster(run)
    agent = roster.find(seat)
    term = team.terminal(roster)
    state = team.pane_state(term, agent)
    text = term.capture(agent.target, 60) if state != "missing" else None
    return state, (team.nonblank(text or "") or [""])[-1].strip()


def quiet(run: Path) -> None:
    """Tell the orchestrator about each seat that holds a taken ticket of this run, is idle or gone,
    and has written nothing on the board for QUIET seconds since it wrote or was given the ticket: a
    dialog may be waiting for the user. Once per quiet spell, and only once the message lands."""
    events = board.read_events(run)[0]
    mine = store.store_for(run).run_id  # a Postgres board holds every run's events
    tickets = board.run_tickets(events, mine)
    held = {str(t["seat"]): tid for tid, t in tickets.items() if t["state"] == "taken" and t["seat"]}
    for seat, tid in held.items():
        acts = [  # what it wrote in this run, or the reassign that gave it a ticket
            i
            for i, e in enumerate(events)
            if board.ours(e, mine) and (e.get("by") == seat or (e["op"] == "reassign" and str(e.get("to")) == seat))
        ]
        if not acts or since(str(events[acts[-1]]["ts"])) < QUIET:
            continue
        last = acts[-1]
        if any(e["op"] == "quiet" and e.get("for_seat") == seat and e.get("last") == last for e in events):
            continue
        try:
            state, tail = screen(run, seat)
        except team.TeamError:
            state, tail = "missing", ""
        if state not in ("idle", "missing"):
            continue
        mins = int(since(str(events[last]["ts"])) // 60)
        text = (
            f"{seat} holds {tid} and has written nothing for {mins} min; its screen ends: {tail or '(nothing)'}."
            " Peek it; an account, sign-in or session-copy dialog needs the user's yes."
        )
        if send(run, "orchestrator", text, landed=True):
            record(run, "quiet", f"told the orchestrator {seat} is quiet", for_seat=seat, last=last)


def stopped(run: Path) -> None:
    """Send again each notice of a seat's failed turn (team_stop.py --failure) that did not land."""
    events = board.read_events(run)[0]
    mine = store.store_for(run).run_id
    for i, e in enumerate(events):
        if e["op"] != "stopped" or not board.ours(e, mine):
            continue
        if any(x["op"] == "stop-told" and x.get("last") == i for x in events):
            continue
        if send(run, "orchestrator", str(e.get("text")), landed=True):
            seat = e.get("for_seat")
            record(run, "stop-told", f"told the orchestrator {seat}'s turn failed", for_seat=seat, last=i)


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
    os.environ.pop("GH_REPO", None)  # gh would read that repo's PRs, whichever folder it is asked in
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
                tell(run)
                if time.monotonic() - nagged >= NAG:
                    nag(run)
                    quiet(run)
                    stopped(run)
                    nagged = time.monotonic()
            except (board.BoardError, pg.PgError, OSError) as e:  # asked again at the next read
                complain(str(e))
            if args.once:
                break
            time.sleep(EVERY)
    return 0


if __name__ == "__main__":
    sys.exit(main())
