"""team wake: a seat is told when a GitHub run the PR queue does not read (a release, a deploy) ends."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import board
import team
import wake
from test_board_rules import run  # noqa: F401  (run is a fixture)


@pytest.fixture
def gh(tmp_path, monkeypatch):
    """A fake gh that answers `run view` with the next line of answers.txt (a line `refuse` fails)."""
    answers, said = tmp_path / "answers.txt", tmp_path / "said"
    fake = tmp_path / "bin" / "gh"
    fake.parent.mkdir()
    fake.write_text(
        f'#!/bin/sh\necho "$@" >>"{tmp_path}/gh.log"\nn=$(cat "{said}" 2>/dev/null || echo 0); n=$((n+1)); echo $n >"{said}"\n'
        f'line=$(sed -n "${{n}}p" "{answers}")\n[ "$line" = refuse ] && {{ echo "HTTP 403" >&2; exit 1; }}\necho "$line"\n'
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:/usr/bin:/bin")
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(wake, "send", lambda run, seat, text: sent.append((seat, text)) or True)
    return answers, sent


def view(status: str, conclusion: str = "") -> str:
    return json.dumps({"status": status, "conclusion": conclusion, "workflowName": "Deploy", "url": "https://x/runs/42"})


def test_the_seat_is_told_once_the_run_ends_and_not_before(run, gh):
    answers, sent = gh
    answers.write_text("\n".join([view("in_progress"), "refuse", "", view("completed", "failure")]) + "\n")
    naps: list[float] = []
    assert wake.watch(run, "42", "orchestrator", None, naps.append) == 0
    assert len(naps) == 3  # running, refused and empty were each asked again a minute later
    assert len(sent) == 1 and sent[0][0] == "orchestrator"
    assert "42" in sent[0][1] and "Deploy" in sent[0][1] and "failure" in sent[0][1]


def test_a_watch_stops_without_a_word_once_the_team_has_ended(run, gh):
    answers, sent = gh
    answers.write_text(view("in_progress") + "\n")
    board.ended_marker(run).touch()
    assert wake.watch(run, "42", "orchestrator", None, lambda s: None) == 0
    assert sent == []


def test_only_a_run_number_is_watched(run, gh):
    with pytest.raises(team.TeamError):
        wake.cmd_wake(run, "42; rm -rf ~", None, False, None)


def test_wake_returns_at_once_and_leaves_the_watch_running_on_its_own(run, gh, monkeypatch):
    monkeypatch.setenv("TEAM_SEAT", "agent3")
    started: list[tuple[list[str], dict]] = []
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **kw: started.append((argv, kw)))
    assert wake.cmd_wake(run, "42", "owner/repo", False, None) == 0
    argv, kw = started[0]
    assert kw["start_new_session"] is True  # closing the seat's tab does not end it
    assert argv[argv.index("--to") + 1] == "agent3" and "--watch" in argv
    assert argv[argv.index("--repo") + 1] == "owner/repo"
