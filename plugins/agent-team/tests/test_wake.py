"""team wake: a seat is told when a GitHub run the PR queue does not read (a release, a deploy) ends."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import board
import ending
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


def view(status: str, conclusion: str = "", jobs: list | None = None) -> str:
    got = {"status": status, "conclusion": conclusion, "workflowName": "Deploy", "url": "https://x/runs/42"}
    return json.dumps(got | ({"jobs": jobs} if jobs else {}))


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
        wake.cmd_wake(run, "42; rm -rf ~", None)


def started_watch(run, monkeypatch, seat="agent3"):
    """The argv and options `team wake` starts its watch with."""
    started: list[tuple[list[str], dict]] = []
    with monkeypatch.context() as m:
        m.setenv("TEAM_SEAT", seat)
        m.setattr(subprocess, "Popen", lambda argv, **kw: started.append((argv, kw)))
        assert team.main(["--run", str(run), "wake", "42", "--repo", "owner/repo"]) == 0
    return started[0]


def test_wake_returns_at_once_and_leaves_the_watch_running_on_its_own(run, gh, monkeypatch):
    answers, sent = gh
    answers.write_text(view("completed", "success") + "\n")
    argv, kw = started_watch(run, monkeypatch)
    assert kw["start_new_session"] is True  # closing the seat's tab does not end it
    assert wake.main(argv[2:]) == 0  # what was started, run here: it tells the seat that asked
    assert [seat for seat, _ in sent] == ["agent3"]
    assert "--repo owner/repo" in (gh[0].parent / "gh.log").read_text()


def test_a_message_that_did_not_go_is_sent_again(run, gh, monkeypatch):
    answers, _ = gh
    answers.write_text((view("completed", "success") + "\n") * 3)
    went = iter([False, True])
    tried: list[str] = []
    monkeypatch.setattr(wake, "send", lambda run, seat, text: tried.append(seat) or next(went))
    naps: list[float] = []
    assert wake.watch(run, "42", "orchestrator", None, naps.append) == 0
    assert tried == ["orchestrator", "orchestrator"] and len(naps) == 1


def test_a_message_still_queued_is_sent_again(run, gh, monkeypatch):
    answers, _ = gh
    answers.write_text((view("completed", "success") + "\n") * 3)
    codes = iter([team.UNSEEN, 0])
    tried: list[list[str]] = []

    def fake(argv, **kw):
        tried.append(argv)
        return subprocess.CompletedProcess(argv, next(codes), "", "")

    monkeypatch.setattr(wake, "send", lambda run, seat, text: wake.minder.send(run, seat, text, wake.SENDER, landed=True))
    monkeypatch.setattr(wake.minder.subprocess, "run", fake)
    monkeypatch.setattr(wake, "read", lambda number, repo: json.loads(view("completed", "success")))
    assert wake.watch(run, "42", "orchestrator", None, lambda s: None) == 0
    assert len(tried) == 2


def test_the_message_names_each_jobs_conclusion(run, gh):
    answers, sent = gh
    jobs = [{"name": "apply", "conclusion": "success"}, {"name": "gateway", "conclusion": "failure"}]
    answers.write_text(view("completed", "failure", jobs) + "\n")
    assert wake.watch(run, "42", "orchestrator", None, lambda s: None) == 0
    assert "apply: success" in sent[0][1] and "gateway: failure" in sent[0][1]


def test_team_end_stops_a_watch_this_run_started(run, gh, monkeypatch, tmp_path):
    argv, _ = started_watch(run, monkeypatch)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")  # the real ps
    stand_in = tmp_path / Path(argv[1]).name  # the watch's own file name, asleep
    stand_in.write_text("import time\ntime.sleep(30)\n")
    watch = subprocess.Popen([sys.executable, str(stand_in), *argv[2:]])
    try:
        assert watch.pid in ending.helpers(run.resolve())
    finally:
        watch.kill()
        watch.wait()
