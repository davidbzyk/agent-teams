"""nudge.py: a one-letter nudge over a named pipe in the run's locks/ folder, and the writers that send it."""

from __future__ import annotations

import contextlib
import io
import json
import os
import signal
import stat
import sys
import threading
import time
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
for folder in ("scripts", "hooks"):
    sys.path.insert(0, str(PLUGIN / folder))
import board
import nudge
import store
import team_stop
from test_board_rules import b, run  # noqa: F401  (run is a fixture)

ORCH = ("--seat", "orchestrator")


@contextlib.contextmanager
def within(seconds: float):
    """Fail the test, not hang it, when a call that must never wait does."""

    def late(*_: object) -> None:
        raise AssertionError(f"still waiting after {seconds}s")

    before = signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


@pytest.fixture
def minder_end(run):
    """The read end a minder would hold; calling it gives what it was nudged with since last asked."""
    rfd, wfd = nudge.open_fifo(run, "minder")
    yield lambda: nudge.wait(rfd, 0)
    nudge.close_fifo(rfd, wfd)


# ---------------------------------------------------------------------------------------- the primitive


def test_a_nudge_with_no_one_listening_does_nothing_and_never_waits(run):
    with within(0.1):
        nudge.nudge(run, "minder", b"b")  # no locks/ folder
        assert not (run / "locks").exists()  # a nudge makes nothing
        (run / "locks").mkdir()
        nudge.nudge(run, "minder", b"b")  # no pipe
        assert list((run / "locks").iterdir()) == []
        os.mkfifo(nudge.fifo_path(run, "minder"))
        nudge.nudge(run, "minder", b"b")  # a pipe nobody reads


def test_a_nudge_writes_nothing_into_a_plain_file_at_the_pipes_name(run):
    (run / "locks").mkdir()
    nudge.fifo_path(run, "minder").write_text("left by something else")
    nudge.nudge(run, "minder", b"b")
    assert nudge.fifo_path(run, "minder").read_text() == "left by something else"


def test_a_nudge_does_not_wait_on_a_full_pipe(run):
    rfd, wfd = nudge.open_fifo(run, "minder")
    try:
        with contextlib.suppress(BlockingIOError):
            while True:
                os.write(wfd, b"x" * 4096)  # until the pipe is full
        with within(0.1):
            nudge.nudge(run, "minder", b"b")
    finally:
        nudge.close_fifo(rfd, wfd)


def test_one_wait_takes_a_whole_burst_of_nudges_at_once(run):
    rfd, wfd = nudge.open_fifo(run, "minder")
    try:
        for i in range(100):
            nudge.nudge(run, "minder", (b"b", b"t")[i % 2])
        start = time.monotonic()
        assert nudge.wait(rfd, 5.0) == {"b", "t"}
        assert time.monotonic() - start < 0.1
        assert nudge.wait(rfd, 0) == set()
    finally:
        nudge.close_fifo(rfd, wfd)


def test_drain_stops_at_end_of_file():
    rfd, wfd = os.pipe()
    os.write(wfd, b"bt")
    os.close(wfd)  # a read now ends with b"" instead of waiting
    try:
        with within(0.5):
            assert nudge.drain(rfd) == {"b", "t"}
    finally:
        os.close(rfd)


def test_a_wait_returns_as_soon_as_a_writer_nudges(run):
    rfd, wfd = nudge.open_fifo(run, "minder")
    try:
        threading.Timer(0.05, nudge.nudge, (run, "minder", b"t")).start()
        start = time.monotonic()
        assert nudge.wait(rfd, 5.0) == {"t"}
        assert 0.04 <= time.monotonic() - start < 1.0
    finally:
        nudge.close_fifo(rfd, wfd)


def test_a_wait_times_out_and_a_file_at_the_pipes_name_is_replaced(run):
    (run / "locks").mkdir()
    path = nudge.fifo_path(run, "minder")
    path.write_text("left behind by something else")
    rfd, wfd = nudge.open_fifo(run, "minder")
    try:
        assert stat.S_ISFIFO(path.stat().st_mode)
        start = time.monotonic()
        assert nudge.wait(rfd, 0.05) == set()
        assert time.monotonic() - start >= 0.04
        nudge.nudge(run, "minder", b"b")  # its writer is gone again at once: that is no end of file
        assert nudge.wait(rfd, 0.05) == {"b"}
        start = time.monotonic()
        assert nudge.wait(rfd, 0.05) == set()
        assert time.monotonic() - start >= 0.04
    finally:
        nudge.close_fifo(rfd, wfd)
    rfd, wfd = nudge.open_fifo(run, "minder")  # a watcher that starts again finds its pipe there
    try:
        nudge.nudge(run, "minder", b"t")
        assert nudge.wait(rfd, 0.05) == {"t"}
    finally:
        nudge.close_fifo(rfd, wfd)


def test_a_folder_at_the_pipes_name_is_an_error_for_the_watcher(run):
    nudge.fifo_path(run, "minder").mkdir(parents=True)
    with pytest.raises(OSError):
        nudge.open_fifo(run, "minder")


# ------------------------------------------------------------------------------------------ the writers


def test_a_board_change_nudges_the_minder_only_for_what_it_acts_on(run, minder_end):
    assert b(run, "add", "work", "--class", "build", *ORCH) == 0
    assert minder_end() == set()
    assert b(run, "take", "T1", "--seat", "agent2") == 0
    assert b(run, "note", "T1", "still going", "--seat", "agent2") == 0
    assert minder_end() == set()
    wrong = {"kind": "untested-claim", "what": "It ran no tests.", "quote": "All tests pass.", "fix": "Run them."}
    mistake = board.event("checker", "mistake", board.NO_TICKET, for_seat="agent2", text="x", **wrong)
    board.change(run, lambda _: [mistake])
    assert minder_end() == {"b"}
    hold = board.event("agent2", "hold", board.NO_TICKET, rule="running", for_seat="agent2", about="T1", text="up")
    board.change(run, lambda _: [hold])
    assert minder_end() == {"b"}
    board.change(run, lambda _: [board.event("minder", "told", board.NO_TICKET, n=1, for_seat="agent2", text="told")])
    assert minder_end() == set()  # the minder's own record does not wake it


@pytest.mark.parametrize("writes_views", [True, False])  # a Postgres run draws its page from the store
def test_a_board_change_nudges_after_it_lets_go_of_the_board_lock(run, monkeypatch, writes_views):
    class Kept(store.FileStore):
        pass

    Kept.writes_views = writes_views
    monkeypatch.setattr(board.store, "store_for", lambda run: Kept(run))
    monkeypatch.setenv("BOARD_LOCK_WAIT", "0.2")
    free = []

    def probe(where: Path, events: list[dict]) -> None:
        with board.locked(where):  # a BoardError, while the change still holds the lock
            free.append([e["op"] for e in events])

    monkeypatch.setattr(nudge, "nudge_events", probe)
    assert b(run, "add", "work", "--class", "build", *ORCH) == 0
    assert free == [["add"]]


def stop(run, monkeypatch, capsys, *argv: str) -> str:
    monkeypatch.setenv("TEAM_RUN", str(run))
    monkeypatch.setenv("TEAM_SEAT", "agent2")
    monkeypatch.setattr(sys, "argv", ["team_stop.py", *argv])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"session_id": "s1", "cwd": str(run)})))
    capsys.readouterr()
    assert team_stop.main() == 0
    return capsys.readouterr().out


def test_a_seat_ending_its_turn_nudges_the_minder_kept_going_or_not(run, minder_end, monkeypatch, capsys):
    monkeypatch.setattr(team_stop, "check", lambda run, seat, call: None)
    todo = {"now": None}
    monkeypatch.setattr(team_stop, "unfinished", lambda r, seat: todo["now"])
    assert stop(run, monkeypatch, capsys) == ""
    assert minder_end() == {"t"}
    todo["now"] = "PR 7 (T1) has 2 open review threads"
    assert "open review threads" in stop(run, monkeypatch, capsys)  # kept going: nudged all the same
    assert minder_end() == {"t"}


def test_a_failed_turn_nudges_the_minder(run, minder_end, monkeypatch, capsys):
    monkeypatch.setattr(team_stop.minder, "send", lambda *a, **k: True)
    stop(run, monkeypatch, capsys, "--failure")
    assert minder_end() == {"t"}


def test_a_stop_hook_outside_a_seat_nudges_nothing(run, minder_end, monkeypatch, capsys):
    monkeypatch.setenv("TEAM_RUN", str(run))
    monkeypatch.delenv("TEAM_SEAT", raising=False)
    monkeypatch.setattr(sys, "argv", ["team_stop.py"])
    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))
    assert team_stop.main() == 0
    assert minder_end() == set()
