"""pr_queue's rows: a new one whenever a PR's head, state or open threads change, none when nothing did."""

from __future__ import annotations

import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
for folder in ("scripts", "hooks"):
    sys.path.insert(0, str(PLUGIN / folder))

import pr_queue


def rows(monkeypatch, tmp_path, reads):
    """The rows written by one record() per read: (head, state, open thread ids) as GitHub showed them,
    for PR 7 unless a read names another number. Only PR 7 is on one of the run's tickets."""
    log: list[dict] = []
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, log))
    monkeypatch.setattr(pr_queue.minder, "trunk", lambda *a: None)
    monkeypatch.setattr(pr_queue.minder, "insider", lambda pr: True)
    monkeypatch.setattr(pr_queue, "clear", lambda pr: (pr["state"], "left"))
    monkeypatch.setattr(pr_queue, "ticket", lambda run, tickets, n, branch: {"id": "T"} if n == 7 else None)
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend(fn(None)))
    for head, state, open_ids, *number in reads:
        n = number[0] if number else 7
        pr = {"number": n, "headRefName": f"b{n}", "headRefOid": head, "state": state, "open": open_ids}
        pr_queue.record(tmp_path, {}, [pr])
    return [
        (e["head"], e["state"], e.get("open", [])) for e in log
    ]  # an empty field is not written


def test_a_thread_reopened_at_one_head_is_a_new_row(monkeypatch, tmp_path):
    reads = [("a", "threads", ["t1"]), ("a", "clean", []), ("a", "threads", ["t1"])]
    assert rows(monkeypatch, tmp_path, reads) == reads


def test_a_new_thread_at_one_head_is_a_new_row(monkeypatch, tmp_path):
    reads = [("a", "threads", ["t1"]), ("a", "threads", ["t1", "t2"])]
    assert rows(monkeypatch, tmp_path, reads) == reads


def test_a_push_is_a_new_row(monkeypatch, tmp_path):
    reads = [("a", "threads", ["t1"]), ("b", "threads", ["t1"])]
    assert rows(monkeypatch, tmp_path, reads) == reads


def test_a_state_change_with_the_same_threads_is_a_new_row(monkeypatch, tmp_path):
    reads = [("a", "threads", ["t1"]), ("a", "failed", ["t1"])]
    assert rows(monkeypatch, tmp_path, reads) == reads


def test_a_read_that_changes_nothing_writes_no_row(monkeypatch, tmp_path):
    assert rows(monkeypatch, tmp_path, [("a", "threads", ["t1"])] * 2) == [
        ("a", "threads", ["t1"])
    ]


def test_a_ticket_is_the_run_s_that_picked_it_up_last():
    """Teams share a board and trade tickets: an earlier run's ticket with an open PR is history to a
    fresh run, a note a seat writes on it does not pick it up, a take does, and once another run
    takes it the first one lets it go."""
    ev = pr_queue.board.event
    log = [
        ev("orchestrator", "add", "STA-1", title="old work", prio=0) | {"run_id": "r1"},
        ev("agent10", "take", "STA-1") | {"run_id": "r1"},
        ev("agent10", "pr", "STA-1", pr=3815) | {"run_id": "r1"},
        ev("agent10", "note", "STA-1", text="looking at the thread") | {"run_id": "r2"},
    ]

    def has(run: str) -> list[str]:
        return list(pr_queue.board.run_tickets(log, run))

    assert has("r2") == [] and has("r1") == ["STA-1"]
    log.append(ev("agent4", "take", "STA-1") | {"run_id": "r2"})
    assert has("r2") == ["STA-1"] and has("r1") == []
    log.append(ev("agent3", "take", "STA-1") | {"run_id": "r3"})
    assert has("r2") == [] and has("r3") == ["STA-1"]


def test_a_run_given_no_ticket_is_not_told_its_trunk_is_red(monkeypatch, tmp_path):
    """A fresh launch does nothing until it is given work: no red-trunk alert either."""
    told: list[str] = []
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "run_id", lambda run: "r2")
    monkeypatch.setattr(pr_queue.minder, "trunk", lambda run, repo, ref, mine: told.append(repo))
    ev = pr_queue.board.event
    log = [ev("orchestrator", "add", "STA-1", title="old", prio=0) | {"run_id": "r1"},
           ev("agent10", "take", "STA-1") | {"run_id": "r1"}]  # fmt: skip
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, []))
    pr_queue.record(tmp_path, {}, [])
    assert told == []
    take = ev("agent4", "take", "STA-1") | {"run_id": "r2"}
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log + [take], [take]))
    pr_queue.record(tmp_path, {}, [])
    assert told == ["o/r"]


def test_a_pr_on_none_of_the_runs_tickets_writes_no_row(monkeypatch, tmp_path):
    """Teams that share a repo each read every PR in it: a run watches only its own tickets' PRs."""
    reads = [("a", "clean", [], 8), ("b", "threads", ["t1"])]
    assert rows(monkeypatch, tmp_path, reads) == [("b", "threads", ["t1"])]


def test_an_unpinged_row_for_a_pr_on_no_ticket_is_not_sent(monkeypatch, tmp_path):
    """A row written before the watcher only watched its own tickets, and not yet sent, stays unsent."""
    row = {"op": "clear", "pr": 8, "head": "a" * 40, "ts": "2026-12-09T15:56:36+00:00", "open": [], "key": "k8", "text": "PR 8: left", "repo": "o/r"}
    sent: list[str] = []
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "ours", lambda run: ([row], [row]))
    monkeypatch.setattr(pr_queue.board, "fold", lambda events: {})
    monkeypatch.setattr(pr_queue, "ticket", lambda run, tickets, n, branch: None)
    monkeypatch.setattr(pr_queue, "lead", lambda run: "orchestrator")
    monkeypatch.setattr(pr_queue.minder, "send", lambda run, to, text, by: sent.append(text) or True)
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: None)
    pr_queue.ping(tmp_path, [{"number": 8, "headRefName": "b8", "open": []}])
    assert sent == []


def match(monkeypatch, tickets, repos, head=None):
    """The ticket ticket() picks for PR 7 of o/r, whose head branch is `head`, with each folder's repo
    as given and the run in /home."""
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue.board, "roster_file", lambda run: {"dir": "/home"})
    monkeypatch.setattr(
        pr_queue.board,
        "workdir",
        lambda t: t["worktree"] if t["worktree"] in repos else None,
    )
    monkeypatch.setattr(pr_queue, "slug", lambda cwd: repos.get(cwd))
    t = pr_queue.ticket(Path("run"), tickets, 7, head)
    return t and t["id"]


def test_a_ticket_in_another_repo_with_the_same_pr_number_is_not_it(monkeypatch):
    tickets = [
        {"id": "A", "pr": 7, "worktree": "/a"},
        {"id": "B", "pr": 7, "worktree": "/b"},
    ]
    assert match(monkeypatch, tickets, {"/a": "o/other", "/b": "o/r"}) == "B"
    assert match(monkeypatch, tickets[:1], {"/a": "o/other"}) is None


def test_a_ticket_whose_worktree_is_gone_is_not_matched_through_the_run_folder(
    monkeypatch,
):
    assert (
        match(
            monkeypatch,
            [{"id": "A", "pr": 7, "worktree": "/gone", "branch": "a"}],
            {"/home": "o/r"},
        )
        is None
    )


def test_a_ticket_whose_worktree_is_gone_is_matched_by_its_repo_and_branch(monkeypatch):
    """A seat that cleaned up its worktree while its PR is in review still has the PR watched, and a
    PR of another repo with the same number and branch is not it."""
    gone = {"id": "A", "pr": 7, "worktree": "/gone", "branch": "a", "repo": "o/r"}
    assert match(monkeypatch, [gone], {"/home": "o/r"}, head="a") == "A"
    assert match(monkeypatch, [gone], {"/home": "o/r"}, head="b") is None
    assert match(monkeypatch, [{**gone, "repo": "o/other"}], {"/home": "o/r"}, head="a") is None
    # a ticket recorded before its repo was: which repo its PR is in cannot be told
    assert match(monkeypatch, [{**gone, "repo": None}], {"/home": "o/r"}, head="a") is None


def test_a_ticket_with_no_worktree_is_matched_through_the_run_folder(monkeypatch):
    assert (
        match(monkeypatch, [{"id": "A", "pr": 7, "worktree": None}], {"/home": "o/r"})
        == "A"
    )


def test_the_watched_repo_is_read_again_at_each_read(monkeypatch, tmp_path):
    dirs, seen, said = ["", "/a", "/b"], [], []  # the run's folder at each read, as a routing refresh moves it
    monkeypatch.delenv("TEAM_REPO", raising=False)
    monkeypatch.setenv("GH_REPO", "o/before")
    monkeypatch.setattr(pr_queue, "EVERY", 0)
    monkeypatch.setattr(pr_queue.board, "live_reading", lambda run: (None, not dirs))
    monkeypatch.setattr(pr_queue.board, "roster_file", lambda run: {"dir": dirs.pop(0)})
    monkeypatch.setattr(pr_queue, "slug", lambda cwd: {"/a": "o/a", "/b": "o/b"}.get(cwd))
    monkeypatch.setattr(pr_queue, "queue", lambda: seen.append(pr_queue.os.environ["GH_REPO"]) or ({}, []))
    monkeypatch.setattr(pr_queue, "record", lambda *a: None)
    monkeypatch.setattr(pr_queue, "ping", lambda *a: None)
    monkeypatch.setattr(pr_queue.minder, "complain", said.append)
    assert pr_queue.main(["--run", str(tmp_path)]) == 0
    assert seen == ["o/a", "o/b"] and len(said) == 1 and "no repo to watch" in said[0]


def test_a_row_of_another_repo_neither_hides_nor_stands_for_this_ones(monkeypatch, tmp_path):
    """A run's watcher can move to another repo; PR numbers repeat across repos."""
    old = {"op": "clear", "pr": 7, "head": "a", "state": "threads", "open": ["t1"], "key": "k1", "text": "PR 7: left",
           "ts": "2026-12-09T15:56:36+00:00", "repo": "other/x"}  # fmt: skip
    log, sent = [old], []
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, log))
    monkeypatch.setattr(pr_queue.minder, "trunk", lambda *a: None)
    monkeypatch.setattr(pr_queue.minder, "insider", lambda pr: True)
    monkeypatch.setattr(pr_queue, "clear", lambda pr: (pr["state"], "left"))
    monkeypatch.setattr(pr_queue, "ticket", lambda run, tickets, n, branch: {"id": "T", "seat": "agent1", "owner": None})
    monkeypatch.setattr(pr_queue.board, "fold", lambda events: {})
    monkeypatch.setattr(pr_queue, "lead", lambda run: "orchestrator")
    monkeypatch.setattr(pr_queue.minder, "send", lambda run, to, text, by: sent.append(text) or True)
    monkeypatch.setattr(pr_queue.minder, "words", lambda thread, repo: f"what {thread} says")
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend(fn(None)))
    pr_queue.ping(tmp_path, [{"number": 7, "headRefName": "b7", "open": ["t1"]}])
    assert sent == []  # other/x's row is not news about o/r's PR 7
    pr = {"number": 7, "headRefName": "b7", "headRefOid": "a", "state": "threads", "open": ["t1"]}
    pr_queue.record(tmp_path, {}, [pr])  # the same head, state and threads, in this repo
    assert [e.get("repo") for e in log if e["op"] == "clear"] == ["other/x", "o/r"]
    pr_queue.ping(tmp_path, [pr])
    assert len(sent) == 1 and sent[0].startswith("Clear on GitHub at a")


def test_every_repo_a_run_ticket_has_a_pr_on_is_watched(monkeypatch, tmp_path):
    """A run's tickets can open PRs on more than its own repo; each such repo is read too."""
    events = [{"op": "add", "id": i, "ts": "", "by": "o"} for i in ("A", "B", "C", "D", "E")]
    folded = {
        "A": {"id": "A", "pr": 3, "worktree": None, "repo": "o/lib"},
        "B": {"id": "B", "pr": 4, "worktree": "/b", "repo": None},
        "C": {"id": "C", "pr": None, "worktree": None, "repo": "o/idle"},  # no PR: nothing to watch
        "D": {"id": "D", "pr": 5, "worktree": None, "repo": "O/LIB"},  # already watched
        "E": {"id": "E", "pr": 6, "worktree": "/b", "repo": "o/up"},  # a fork worktree, its PR upstream
    }
    monkeypatch.delenv("TEAM_REPO", raising=False)
    monkeypatch.setattr(pr_queue, "ours", lambda run: (events, events))
    monkeypatch.setattr(pr_queue.board, "fold", lambda e: folded)
    monkeypatch.setattr(pr_queue.board, "roster_file", lambda run: {"dir": "/home"})
    monkeypatch.setattr(pr_queue.board, "workdir", lambda t: t["worktree"])
    monkeypatch.setattr(pr_queue, "slug", lambda cwd: {"/home": "o/app", "/b": "o/tools"}.get(cwd))
    assert pr_queue.watched(tmp_path, None) == ["o/app", "o/lib", "o/tools", "o/up"]


def test_a_ticket_that_names_its_repo_is_matched_there_not_through_the_run_folder(monkeypatch):
    named = {"id": "A", "pr": 7, "worktree": None, "repo": "o/r"}
    assert match(monkeypatch, [named], {"/home": "o/app"}) == "A"
    assert match(monkeypatch, [{**named, "repo": "o/other"}], {"/home": "o/r"}) is None


def test_a_fork_worktree_ticket_is_matched_in_the_repo_it_names(monkeypatch):
    fork = {"id": "A", "pr": 7, "worktree": "/wt", "repo": "o/r", "branch": "fix"}
    assert match(monkeypatch, [fork], {"/wt": "me/fork"}) == "A"
    assert match(monkeypatch, [{**fork, "repo": "me/fork"}], {"/wt": "o/r"}) is None
