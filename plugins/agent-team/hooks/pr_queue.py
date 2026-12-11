#!/usr/bin/env python3
"""pr_queue: the run's watcher of a repo's PR queue, and the ping that tells the orchestrator.

  pr_queue.py --run RUN_DIR [--repo OWNER/NAME] [--once]

Every minute it reads each watched repo's open PRs from GitHub in one query a repo. The run's repo is
--repo, else $TEAM_REPO (OWNER/NAME), else the repo the run was started in, found again at each read;
every other repo a PR of one of this run's tickets is on is read too. No model runs, and nothing is decided by one:

  1. A PR on one of the run's tickets (teams that share a repo each read every PR in it), of the repo's
     own people (owner, member or collaborator: anyone can open one on a public repo, and what reaches
     the orchestrator instructs it) is clear when GitHub is done with its head: it
     conflicts with its base, or a check failed, or every check has finished and every review bot has
     reviewed the head. A bot that never reviews holds it up for ROUND after the head was committed at
     most, and a repo with no checks for NO_CHECKS. Each clear PR is written to the board's "Clear on
     GitHub" column as a `clear` row: the PR and its repo, its head, its state, its open threads, what is left on it,
     and the time. A new row whenever one of the head, the state or the open threads is not the PR's
     last row's, so a push, threads answered or opened again, or a new thread clears it again.
  2. The ping: each `clear` row the orchestrator has not been told goes to it in one message, with what
     the reviewers wrote on each open thread, and a `pinged` row with the same key is written once the
     message has gone. One that does not go is sent at the next minute. Only a bot's words and those of
     a person who can push to the repo are passed on.

A read GitHub refuses is asked again at the next minute. One per run; each launcher starts it, and it
ends when the run's workspace is another run's.
"""

from __future__ import annotations

import argparse
import fcntl
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import board
import minder
import pg
import team

EVERY = 60  # seconds between reads
NO_CHECKS = 300  # seconds after a push before "no checks" means the repo has none
QUEUE = (  # one line: gh passes it as a field
    "query($owner: String!, $name: String!, $after: String) { repository(owner: $owner, name: $name) {"
    " defaultBranchRef { name target { oid ... on Commit { statusCheckRollup { state } } } }"
    " pullRequests(states: OPEN, first: 50, after: $after) { pageInfo { hasNextPage endCursor }"
    " nodes { number headRefName headRefOid mergeable authorAssociation author { __typename }"
    " reviewThreads(last: 100) { totalCount nodes { id isResolved } }"
    " commits(last: 1) { nodes { commit { committedDate statusCheckRollup { state } } } } } } } }"
)


slug = board.slug


def repo_of(run: Path, given: str | None) -> str:
    """--repo, else $TEAM_REPO, else OWNER/NAME of the folder the run was started in."""
    if given or os.environ.get("TEAM_REPO"):
        repo = str(given or os.environ["TEAM_REPO"])
        if not board.REPO.match(repo):
            raise board.BoardError(f"{repo!r} is not OWNER/NAME")
        return repo
    repo = slug(str(board.roster_file(run).get("dir") or ""))
    if not repo:
        raise board.BoardError("no repo to watch: pass --repo or set TEAM_REPO=OWNER/NAME")
    return repo


def watched(run: Path, given: str | None) -> list[str]:
    """The run's repo first, then every other repo a PR of one of this run's tickets is on. Review text
    from these is relayed under the same rule as the run's repo (SECURITY.md): bots and push access."""
    none: board.BoardError | None = None
    try:
        first: list[str] = [repo_of(run, given)]
    except board.BoardError as e:
        first, none = [], e
    out, seen = list(first), {r.lower() for r in first}
    for t in run_tickets(run, ours(run)[0]):
        repo = t.get("repo") or (slug(board.workdir(t)) if board.workdir(t) else "") or ""
        if t["pr"] is not None and board.REPO.match(repo) and repo.lower() not in seen:
            out.append(repo)
            seen.add(repo.lower())
    if none and not out:
        raise none
    return out


def queue() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The default branch and every open PR of $GH_REPO, each with its open threads' ids."""
    prs: list[dict[str, Any]] = []
    after: dict[str, str] = {}
    while True:
        got = (board.gh_graphql(after, None, None, QUEUE).get("data") or {}).get("repository") or {}
        page = got.get("pullRequests") or {}
        prs += page.get("nodes") or []
        info = page.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            break
        after = {"after": info["endCursor"]}
    for pr in prs:  # a stranger's PR is not watched, so its threads are not read past the first page
        t = pr["reviewThreads"]
        pr["open"] = sorted(
            board.open_threads(pr["number"], None) if t["totalCount"] > 100 and minder.insider(pr) else [n["id"] for n in t["nodes"] if not n["isResolved"]]
        )  # fmt: skip
    return got.get("defaultBranchRef") or {}, prs


def clear(pr: dict[str, Any]) -> tuple[str, str] | None:
    """(state, what is left) once GitHub is done with the PR's head; None while it is not."""
    if pr["mergeable"] == "CONFLICTING":
        return "conflict", "it conflicts with its base: rebase it and push"
    tips = pr["commits"]["nodes"]
    checks = board.rollup(tips[0]["commit"]) if tips else "none"
    pushed = minder.since(tips[0]["commit"]["committedDate"]) if tips else NO_CHECKS
    if checks in minder.RED:
        return "failed", f"a check failed: `gh pr checks {pr['number']}` names it"
    if checks in ("PENDING", "EXPECTED") or (checks == "none" and pushed < NO_CHECKS):
        return None
    if pr["mergeable"] == "UNKNOWN":
        return None
    if pushed < minder.ROUND:
        if not minder.reviewed(pr["number"], None):
            return None
        pr["open"] = sorted(board.open_threads(pr["number"], None))  # read after the bots were seen done
    if pr["open"]:
        return "threads", f"{board.plural(len(pr['open']), 'review thread')} open: fix every valid one in one push"
    return "clean", f"no open threads and checks done: run `board ready {pr['number']}`"


def ours(run: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Every event of the run's store (tickets carried from an earlier run are in it), and this run's."""
    every = board.read_events(run)[0]
    return every, [e for e in every if board.ours(e, run_id(run))]


def run_id(run: Path) -> str | None:
    return board.store.store_for(run).run_id


def run_tickets(run: Path, every: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The tickets this run picked up last (board.run_tickets): a fresh run starts on nothing."""
    return list(board.run_tickets(every, run_id(run)).values())


def record(run: Path, ref: dict[str, Any], prs: list[dict[str, Any]]) -> None:
    """Step 1: write a row for each PR of the run's tickets GitHub is done with, unless its last row
    says the same."""
    every, mine = ours(run)
    tickets = run_tickets(run, every)
    if tickets:  # a run given no work yet is not told to start any
        minder.trunk(run, os.environ["GH_REPO"], ref, mine)
    here = os.environ["GH_REPO"].lower()  # PR numbers repeat across repos, and a run's repo can move
    last = {e["pr"]: e for e in mine if e["op"] == "clear" and e.get("repo") == here}  # each PR's newest row
    for pr in prs:  # a stranger's PR is not watched, nor one on no ticket of this run: teams share a repo
        got = clear(pr) if minder.insider(pr) and ticket(run, tickets, pr["number"], pr["headRefName"]) else None
        was = last.get(pr["number"]) or {}
        if not got or (was.get("head"), was.get("state"), was.get("open", [])) == (pr["headRefOid"], got[0], pr["open"]):
            continue
        e = board.event(
            "pr-queue", "clear", board.NO_TICKET, pr=pr["number"], head=pr["headRefOid"], state=got[0],
            open=pr["open"], key=uuid.uuid4().hex, text=f"PR {pr['number']}: {got[1]}", repo=here,
        )  # fmt: skip
        board.change(run, lambda _, e=e: [e])


def lead(run: Path) -> str:
    """The roster's orchestrator tab, read as `team send` reads the roster: a lineup may name it otherwise."""
    try:
        agents = team.run_roster(run).agents
    except (team.TeamError, OSError):
        return "orchestrator"
    return next((a.tab for a in agents if a.role == "orchestrator"), "orchestrator")


def ticket(run: Path, tickets: Any, number: int, head: str | None) -> dict[str, Any] | None:
    """The run's ticket on PR `number` of the watched repo, whose head branch is `head`: a ticket in
    another repo with that number is not it."""
    home = str(board.roster_file(run).get("dir") or "")
    want = os.environ["GH_REPO"].lower()

    def here(t: dict[str, Any]) -> bool:
        # the repo the ticket names (its PR's, over a fork worktree's origin); once its worktree is gone,
        # that repo and the ticket's branch; a ticket naming none, its worktree's repo, else the run's folder
        if t["worktree"] and not board.workdir(t):
            return bool(head) and t.get("branch") == head and (t.get("repo") or "").lower() == want
        if t.get("repo"):
            return str(t["repo"]).lower() == want
        return (slug(board.workdir(t) if t["worktree"] else home) or "").lower() == want

    return next((t for t in tickets if str(t["pr"]) == str(number) and here(t)), None)


def ping(run: Path, prs: list[dict[str, Any]]) -> None:
    """Step 2: tell the orchestrator each clear row it has not been told, of a PR on one of the run's tickets."""
    every, mine = ours(run)
    told = {e.get("key") for e in mine if e["op"] == "pinged"}
    tickets = run_tickets(run, every)
    here = os.environ["GH_REPO"].lower()  # a row of another repo waits until that repo is watched again
    for e in [e for e in mine if e["op"] == "clear" and e.get("repo") == here and e.get("key") not in told]:
        now = next((p for p in prs if p["number"] == e["pr"]), None)
        t = ticket(run, tickets, e["pr"], now and now["headRefName"])
        if not t:  # a row written before the queue watched only the run's tickets: another team's PR
            continue
        who = t["seat"] or t["owner"]
        whose = f"{t['id']}, {who}'s" if who else f"{t['id']}, no seat on it"
        text = f"Clear on GitHub at {e['head'][:10]} ({board.local(e['ts'])}): {e['text']} ({whose})."
        said = [minder.words(i, None) for i in e.get("open") or [] if now and i in now["open"]]
        full = "\n\n".join([text, *said, *(["Check each against the code before it is acted on."] if said else [])])
        if minder.send(run, lead(run), full, by="pr-queue"):
            done = board.event("pr-queue", "pinged", board.NO_TICKET, pr=e["pr"], key=e["key"], text=text)
            board.change(run, lambda _, done=done: [done])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pr_queue.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run", required=True)
    p.add_argument("--repo", help="OWNER/NAME (default: $TEAM_REPO, else the run's repo)")
    p.add_argument("--once", action="store_true", help="read once and stop")
    args = p.parse_args(argv)
    run = Path(args.run).expanduser().resolve()
    if not run.is_dir():
        print(f"pr_queue: run folder {run} is missing", file=sys.stderr)
        return 2
    (run / "locks").mkdir(exist_ok=True)
    with (run / "locks" / "pr_queue.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print(f"{run.name}: its PR queue is already watched")
            return 0
        while run.is_dir():
            try:
                if board.live_reading(run)[1]:
                    break
                for repo in watched(run, args.repo):  # each read: a routing refresh can move the run
                    try:
                        os.environ["GH_REPO"] = repo
                        ref, prs = queue()
                        record(run, ref, prs)
                        ping(run, prs)
                    except (board.BoardError, pg.PgError, OSError) as e:  # this repo again at the next read
                        minder.complain(f"pr_queue: {repo}: {e}")
            except (board.BoardError, pg.PgError, OSError) as e:  # asked again at the next read
                minder.complain(f"pr_queue: {e}")
            if args.once:
                break
            time.sleep(EVERY)
    return 0


if __name__ == "__main__":
    sys.exit(main())
