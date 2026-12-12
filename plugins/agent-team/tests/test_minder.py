"""minder.py: a message that must land, the quiet-seat alert, and the hold prompt at a third repeat."""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import board
import minder
import team
from test_board_rules import run  # noqa: F401  (run is a fixture)


def exits(monkeypatch, *codes: int) -> list[list[str]]:
    """team send stands in: each call exits with the next code."""
    calls: list[list[str]] = []
    left = iter(codes)

    def fake(argv, **kw):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, next(left), "", "")

    monkeypatch.setattr(minder.subprocess, "run", fake)
    return calls


def test_a_send_that_must_land_counts_only_a_landed_one(run, monkeypatch):
    exits(monkeypatch, team.UNSEEN, 0, team.UNSEEN)
    assert minder.send(run, "orchestrator", "x", landed=True) is False
    assert minder.send(run, "orchestrator", "x", landed=True) is True
    assert minder.send(run, "orchestrator", "x") is True  # the default is unchanged


def ago(minutes: int) -> str:
    return (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat(timespec="seconds")


def board_with(run, *events) -> None:
    board.change(run, lambda _: list(events))


def taken(run, seat="agent1", minutes=31) -> None:
    add = board.event("orchestrator", "add", "T1", title="a ticket")
    take = board.event(seat, "take", "T1") | {"ts": ago(minutes)}
    board_with(run, add, take)


@pytest.fixture
def screen(monkeypatch):
    """The seat's pane: its state is set by the test, its screen ends on a dialog."""
    state = {"now": "idle"}

    class Term:
        def capture(self, target, lines):
            return "work\nThis session belongs to another account\n\n"

    monkeypatch.setattr(team, "terminal", lambda roster: Term())
    monkeypatch.setattr(team, "pane_state", lambda term, agent: state["now"])
    return state


@pytest.fixture
def sent(monkeypatch):
    out: list[tuple[str, str, bool]] = []
    went = {"ok": True}
    monkeypatch.setattr(
        minder, "send", lambda run, seat, text, by="minder", landed=False: out.append((seat, text, landed)) or went["ok"]
    )
    return out, went


def quiets(run) -> list[dict]:
    return [e for e in board.read_events(run)[0] if e["op"] == "quiet"]


def test_a_quiet_idle_seat_holding_a_ticket_is_reported_once(run, screen, sent):
    out, _ = sent
    taken(run)
    minder.quiet(run)
    assert len(out) == 1 and out[0][0] == "orchestrator" and out[0][2] is True
    assert "agent1 holds T1" in out[0][1] and "another account" in out[0][1]
    assert len(quiets(run)) == 1
    minder.quiet(run)  # nothing new written: nothing sent again
    assert len(out) == 1


@pytest.mark.parametrize("why", ["busy", "no ticket", "recent"])
def test_a_busy_free_or_recent_seat_is_not_reported(run, screen, sent, why):
    out, _ = sent
    if why == "busy":
        screen["now"] = "busy"
        taken(run)
    elif why == "recent":
        taken(run, minutes=5)
    else:
        board_with(run, board.event("agent1", "note", board.NO_TICKET, text="hi") | {"ts": ago(31)})
    minder.quiet(run)
    assert out == [] and quiets(run) == []


def test_a_report_that_did_not_land_is_tried_again(run, screen, sent):
    out, went = sent
    taken(run)
    went["ok"] = False
    minder.quiet(run)
    assert len(out) == 1 and quiets(run) == []
    went["ok"] = True
    minder.quiet(run)
    assert len(out) == 2 and len(quiets(run)) == 1


def leads(run, monkeypatch, times: int) -> str:
    m = {
        "n": 4, "for_seat": "agent1", "times": times, "kind": "wrong-fact", "what": "said X.",
        "quote": "X", "proof": "", "fix": "Check X.", "told": True, "lead": False, "answer": None, "about": None,
    }  # fmt: skip
    monkeypatch.setattr(board, "mistakes", lambda run, events: [m])
    monkeypatch.setattr(minder, "record", lambda *a, **k: None)
    out: list[tuple[str, str]] = []
    monkeypatch.setattr(minder, "send", lambda run, seat, text, by="minder", landed=False: out.append((seat, text)) or True)
    minder.tell(run)
    return " ".join(text for seat, text in out if seat == "orchestrator")


def test_a_third_repeat_asks_the_orchestrator_to_hold_the_seat(run, monkeypatch):
    assert "Third time or more" in leads(run, monkeypatch, 3)
    assert "board hold agent1" in leads(run, monkeypatch, 3)


def test_a_second_repeat_does_not(run, monkeypatch):
    assert "Third time or more" not in leads(run, monkeypatch, 2)


def test_a_seat_given_its_ticket_by_reassign_is_reported(run, screen, sent):
    out, _ = sent
    add = board.event("orchestrator", "add", "T1", title="a ticket")
    given = board.event("orchestrator", "reassign", "T1", to="agent1") | {"ts": ago(31)}
    board_with(run, add, given)
    minder.quiet(run)
    assert len(out) == 1 and "agent1 holds T1" in out[0][1]


def test_a_ticket_an_earlier_run_left_is_not_reported(run, screen, sent, monkeypatch):
    out, _ = sent
    add = board.event("orchestrator", "add", "T1", title="a ticket") | {"run_id": "before"}
    take = board.event("agent1", "take", "T1") | {"ts": ago(31), "run_id": "before"}
    board_with(run, add, take)
    monkeypatch.setattr(minder.store.FileStore, "run_id", "now")
    minder.quiet(run)
    assert out == []


def test_a_failed_turns_notice_that_did_not_land_is_sent_until_it_does(run, sent):
    out, went = sent
    board_with(run, board.event("minder", "stopped", board.NO_TICKET, for_seat="agent1", text="agent1 stopped"))
    went["ok"] = False
    minder.stopped(run)
    assert [t for _, t, _ in out] == ["agent1 stopped"]
    went["ok"] = True
    minder.stopped(run)
    minder.stopped(run)  # told: not sent again
    assert len(out) == 2 and [e["op"] for e in board.read_events(run)[0]][-1] == "stop-told"
