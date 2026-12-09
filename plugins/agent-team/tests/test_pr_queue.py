"""pr_queue's rows: a new one whenever a PR's head, state or open threads change, none when nothing did."""

from __future__ import annotations

import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
for folder in ("scripts", "hooks"):
    sys.path.insert(0, str(PLUGIN / folder))

import pr_queue


def rows(monkeypatch, tmp_path, reads):
    """The rows written by one record() per read, each read the PR's open thread ids at one head."""
    log: list[dict] = []
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setattr(pr_queue, "ours", lambda run: (log, log))
    monkeypatch.setattr(pr_queue.minder, "trunk", lambda *a: None)
    monkeypatch.setattr(pr_queue.minder, "insider", lambda pr: True)
    monkeypatch.setattr(
        pr_queue, "clear", lambda pr: ("threads" if pr["open"] else "clean", "left")
    )
    monkeypatch.setattr(pr_queue.board, "change", lambda run, fn: log.extend(fn(None)))
    for open_ids in reads:
        pr_queue.record(
            tmp_path, {}, [{"number": 7, "headRefOid": "abc", "open": open_ids}]
        )
    return [
        (e["state"], e.get("open", [])) for e in log
    ]  # an empty field is not written


def test_a_thread_reopened_at_one_head_is_a_new_row(monkeypatch, tmp_path):
    got = rows(monkeypatch, tmp_path, [["t1"], [], ["t1"]])
    assert got == [("threads", ["t1"]), ("clean", []), ("threads", ["t1"])]


def test_a_new_thread_at_one_head_is_a_new_row(monkeypatch, tmp_path):
    assert rows(monkeypatch, tmp_path, [["t1"], ["t1", "t2"]]) == [
        ("threads", ["t1"]),
        ("threads", ["t1", "t2"]),
    ]


def test_a_read_that_changes_nothing_writes_no_row(monkeypatch, tmp_path):
    assert rows(monkeypatch, tmp_path, [["t1"], ["t1"]]) == [("threads", ["t1"])]
