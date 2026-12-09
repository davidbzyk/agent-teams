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
    monkeypatch.setattr(pr_queue, "ticket", lambda run, tickets, n: {"id": "T"} if n == 7 else None)
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend(fn(None)))
    for head, state, open_ids, *number in reads:
        pr = {"number": number[0] if number else 7, "headRefOid": head, "state": state, "open": open_ids}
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


def test_a_pr_on_none_of_the_runs_tickets_writes_no_row(monkeypatch, tmp_path):
    """Teams that share a repo each read every PR in it: a run watches only its own tickets' PRs."""
    reads = [("a", "clean", [], 8), ("b", "threads", ["t1"])]
    assert rows(monkeypatch, tmp_path, reads) == [("b", "threads", ["t1"])]


def match(monkeypatch, tickets, repos):
    """The ticket ticket() picks for PR 7 of o/r, with each folder's repo as given and the run in /home."""
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue.board, "roster_file", lambda run: {"dir": "/home"})
    monkeypatch.setattr(
        pr_queue.board,
        "workdir",
        lambda t: t["worktree"] if t["worktree"] in repos else None,
    )
    monkeypatch.setattr(pr_queue, "slug", lambda cwd: repos.get(cwd))
    t = pr_queue.ticket(Path("run"), tickets, 7)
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
            monkeypatch, [{"id": "A", "pr": 7, "worktree": "/gone"}], {"/home": "o/r"}
        )
        is None
    )


def test_a_ticket_with_no_worktree_is_matched_through_the_run_folder(monkeypatch):
    assert (
        match(monkeypatch, [{"id": "A", "pr": 7, "worktree": None}], {"/home": "o/r"})
        == "A"
    )
