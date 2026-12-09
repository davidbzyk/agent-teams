"""pr_queue's rows: a new one whenever a PR's head, state or open threads change, none when nothing did."""

from __future__ import annotations

import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
for folder in ("scripts", "hooks"):
    sys.path.insert(0, str(PLUGIN / folder))

import pr_queue


def rows(monkeypatch, tmp_path, reads):
    """The rows written by one record() per read: (head, state, open thread ids) as GitHub showed them."""
    log: list[dict] = []
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, log))
    monkeypatch.setattr(pr_queue.minder, "trunk", lambda *a: None)
    monkeypatch.setattr(pr_queue.minder, "insider", lambda pr: True)
    monkeypatch.setattr(pr_queue, "clear", lambda pr: (pr["state"], "left"))
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend(fn(None)))
    for head, state, open_ids in reads:
        pr = {"number": 7, "headRefOid": head, "state": state, "open": open_ids}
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
