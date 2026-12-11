"""team done and team end: a local team ends as a cloud lane does, closed and saved for the refinement loop."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import board
import ending
import store
import team
from test_board_rules import b, run  # noqa: F401  (run is a fixture)

FAKE = '#!/bin/sh\necho "$@" >>"{log}"\n{tail}'


@pytest.fixture
def home(tmp_path, monkeypatch, run):
    """A home with two seats' CLI logs and a stranger's, the run recorded on files, and fakes for
    cmux and tmux that log each call."""
    h = tmp_path / "home"
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("AGENT_TEAM_SAVED", str(tmp_path / "saved"))
    monkeypatch.setenv("TEAM_END_WAIT", "0")
    monkeypatch.setattr(ending, "tell", lambda text: None)
    # cmux will not close a workspace whose tabs still run something unless told to
    held = 'case "$*" in close-workspace*) case "$*" in *--force*) ;; *) echo "Error: confirmation_required" >&2; exit 1;; esac;; esac\n'
    for name, tail in (("cmux", held), ("tmux", "")):
        fake = tmp_path / name
        fake.write_text(FAKE.format(log=tmp_path / f"{name}.log", tail=tail))
        fake.chmod(0o755)
    monkeypatch.setenv("ORCHESTRA_CMUX", str(tmp_path / "cmux"))
    monkeypatch.setenv("TEAM_TMUX", str(tmp_path / "tmux"))
    proj = h / ".claude/projects/-repo"
    (proj / "aaaaaaaa-lead/subagents").mkdir(parents=True)
    (proj / "aaaaaaaa-lead.jsonl").write_text('{"lead": 1}\n')
    (proj / "aaaaaaaa-lead/subagents/agent-x.jsonl").write_text('{"sub": 1}\n')
    (proj / "stranger.jsonl").write_text('{"not": "the team\'s"}\n')
    rollout = h / ".codex/sessions/2026/12/11/rollout-b.jsonl"
    rollout.parent.mkdir(parents=True)
    rollout.write_text('{"codex": 1}\n')
    st = store.FileStore(run)
    st.add_session("orchestrator", "aaaaaaaa-lead", str(proj / "aaaaaaaa-lead.jsonl"))
    st.add_session("agent4", "bbbb", str(rollout))
    st.add_session("agent1", "cccc", str(proj / "cccc.jsonl"))  # started, never wrote a line
    brain = h / ".gemini/antigravity-cli/brain/dddd"  # Antigravity: the log is deep in the session's folder
    (brain / ".system_generated/logs").mkdir(parents=True)
    (brain / ".system_generated/logs/transcript.jsonl").write_text('{"step_index": 1}\n')
    (brain / ".system_generated/messages").mkdir()
    (brain / ".system_generated/messages/m1.json").write_text("{}")
    st.add_session("agent7", "dddd", str(brain / ".system_generated/logs/transcript.jsonl"))
    grok = h / ".grok/sessions/%2Frepo/eeee"  # Grok: the conversation and its events side by side
    grok.mkdir(parents=True)
    (grok / "chat_history.jsonl").write_text('{"kind": "user"}\n')
    (grok / "events.jsonl").write_text("{}\n")
    st.add_session("agent8", "eeee", str(grok / "chat_history.jsonl"))
    lineup = json.loads((run / "lineup.json").read_text())
    (run / "lineup.json").write_text(json.dumps({**lineup, "lineup": "mac"}))
    return h


def saved_runs(tmp_path):
    return sorted((tmp_path / "saved").glob("*/*/run.json"))


def test_done_is_the_orchestrators_and_takes_nothing(run, monkeypatch, capsys):
    monkeypatch.setenv("TEAM_SEAT", "agent1")
    assert team.main(["--run", str(run), "done"]) == 2
    assert "only the orchestrator" in capsys.readouterr().err
    monkeypatch.setenv("TEAM_SEAT", "orchestrator")
    with pytest.raises(SystemExit):
        team.main(["--run", str(run), "done", "--help-me"])
    assert not board.ended_marker(run).exists()


def test_done_refuses_while_work_is_left_and_ends_nothing(run, monkeypatch, capsys):
    b(run, "add", "slow page", "--seat", "user")
    b(run, "take", "T1", "--seat", "agent1")
    monkeypatch.setenv("TEAM_SEAT", "orchestrator")
    started = []
    monkeypatch.setattr(ending, "detach", started.append)
    assert team.main(["--run", str(run), "done"]) == 1
    assert "T1 is taken by agent1" in capsys.readouterr().err
    assert not started and not board.ended_marker(run).exists()


def test_done_closes_the_board_and_starts_the_end_on_its_own(run, monkeypatch, capsys):
    monkeypatch.setenv("TEAM_SEAT", "orchestrator")
    monkeypatch.setenv("TEAM_RUN", str(run))
    ended, detach = [], ending.detach
    monkeypatch.setattr(ending, "detach", ended.append)
    assert team.main(["--run", str(run), "done"]) == 0
    assert board.ended_marker(run).exists() and ended == [run]
    started = []
    monkeypatch.setattr(ending.subprocess, "Popen", lambda argv, **k: started.append((argv, k)))
    detach(run)
    (argv, kw), = started
    assert argv[-3:] == ["--run", str(run), "end"] and kw["start_new_session"]
    assert "TEAM_SEAT" not in kw["env"] and "TEAM_RUN" not in kw["env"]  # it is no seat


def test_end_is_never_a_seats(run, monkeypatch, capsys):
    monkeypatch.setenv("TEAM_SEAT", "orchestrator")
    assert team.main(["--run", str(run), "end"]) == 2
    assert "team done" in capsys.readouterr().err


def test_end_saves_only_the_runs_sessions_as_a_lane_run_and_closes_the_workspace(home, run, tmp_path, capsys):
    data = json.loads((run / "agents.json").read_text())
    (run / "agents.json").write_text(json.dumps({**data, "workspace_id": "WS-1"}))
    assert team.main(["--run", str(run), "end"]) == 0
    assert (tmp_path / "cmux.log").read_text().split() == ["close-workspace", "--workspace", "WS-1", "--force"]
    (meta,) = saved_runs(tmp_path)
    saved = meta.parent
    assert saved.parent.name == "mac" and re.fullmatch(r"\d{4}-\d\d-\d\d-\d{6}-aaaaaaaa", saved.name)
    info = json.loads(meta.read_text())
    assert info["lane"] == "mac" and info["session"] == "aaaaaaaa-lead" and info["run"] == "run"
    got = {str(p.relative_to(saved)) for p in saved.rglob("*") if p.is_file()}
    assert ".claude/projects/-repo/aaaaaaaa-lead.jsonl" in got
    assert ".claude/projects/-repo/aaaaaaaa-lead/subagents/agent-x.jsonl" in got
    assert ".codex/sessions/2026/12/11/rollout-b.jsonl" in got
    assert ".claude/projects/-repo/stranger.jsonl" not in got  # not the team's
    assert ".gemini/antigravity-cli/brain/dddd/.system_generated/messages/m1.json" in got  # the whole session
    assert ".grok/sessions/%2Frepo/eeee/events.jsonl" in got
    assert "cccc" in (saved / "missing-sessions").read_text()
    listed = {ln.split("  ", 1)[1] for ln in (saved / "files.sha256").read_text().splitlines()}
    assert listed == got - {"files.sha256", "DONE"}  # DONE is written once the rest is checked
    seats = {s["seat"]: s for s in info["seats"]}
    assert seats["orchestrator"]["cli"] == "claude" and seats["orchestrator"]["model"] == "opus"
    (lead,) = seats["orchestrator"]["sessions"]
    sums = dict(reversed(ln.split("  ", 1)) for ln in (saved / "files.sha256").read_text().splitlines())
    assert lead == {"id": "aaaaaaaa-lead", "file": ".claude/projects/-repo/aaaaaaaa-lead.jsonl",
                    "sha256": sums[".claude/projects/-repo/aaaaaaaa-lead.jsonl"]}  # fmt: skip
    assert seats["agent1"]["sessions"] == [] and info["started_at"]
    assert "run/sessions.jsonl" in got  # the run folder came too
    assert not list((tmp_path / "saved").glob(".unchecked-*"))


def tmux_team(run, tmp_path, monkeypatch, lane1_run):
    """A tmux roster of two seats and its lanes' cmux workspace; tmux says which run made each
    seat's session (its @team-run)."""
    sock = tmp_path / "server.sock"
    sock.touch()
    panes = f"orchestrator\t%%1\t100\t{run}\nlane1\t%%2\t100\t{lane1_run}\n"  # printf: %% is a %
    (tmp_path / "tmux").write_text(FAKE.format(log=tmp_path / "tmux.log", tail=f"case \"$*\" in *list-panes*) printf '{panes}';; esac\n"))
    monkeypatch.setenv("LANES_TMUX", str(tmp_path / "tmux"))
    tree = {"windows": [{"workspaces": [{"title": "Issue Lanes", "id": "LANES-1", "ref": "workspace:9"}]}]}
    (tmp_path / "cmux").write_text(FAKE.format(log=tmp_path / "cmux.log", tail=f"""case "$1" in tree) echo '{json.dumps(tree)}';; close-workspace) case "$*" in *--force*) ;; *) exit 1;; esac;; esac\n"""))
    roster = {"transport": "tmux", "tmux_socket": str(sock),
              "agents": {"orchestrator": {"tab_title": "orchestrator", "role": "orchestrator",
                                          "tmux_target": "orchestrator", "command": "claude"},
                         "lane1": {"tab_title": "lane1", "tmux_target": "lane1", "command": "codex"}},
              "lanes_workspace": "Issue Lanes"}  # fmt: skip
    (run / "agents.json").write_text(json.dumps(roster))
    assert team.main(["--run", str(run), "end"]) == 0
    kills = [c.split()[-1] for c in (tmp_path / "tmux.log").read_text().splitlines() if "kill-pane" in c]
    cmux = tmp_path / "cmux.log"
    closes = [c for c in (cmux.read_text() if cmux.exists() else "").splitlines() if c.startswith("close")]
    return kills, closes


def test_end_closes_a_tmux_rosters_seats_pane_by_pane(home, run, tmp_path, monkeypatch):
    kills, closes = tmux_team(run, tmp_path, monkeypatch, lane1_run=run)
    assert kills == ["orchestrator", "lane1"]
    assert closes == ["close-workspace --workspace LANES-1 --force"]  # the lanes' cmux tabs too


def test_end_leaves_a_seat_whose_session_a_later_run_has_taken(home, run, tmp_path, monkeypatch):
    kills, closes = tmux_team(run, tmp_path, monkeypatch, lane1_run=tmp_path / "later")
    assert kills == ["orchestrator"]
    assert closes == []  # the lanes' workspace holds the later run's seat


def test_a_copy_that_does_not_match_what_was_read_is_not_saved(home, run, tmp_path, monkeypatch, capsys):
    real = ending.copy_file

    def spoiled(src, dst, sums, rel):
        real(src, dst, sums, rel)
        if rel.endswith("rollout-b.jsonl"):
            dst.write_text("changed in the copy\n")

    monkeypatch.setattr(ending, "copy_file", spoiled)
    assert team.main(["--run", str(run), "end"]) == 1
    assert "was NOT saved" in capsys.readouterr().err
    assert not saved_runs(tmp_path)
    assert not list((tmp_path / "saved").glob(".unchecked-*"))
    assert "was NOT saved" in (run / "locks" / "end.log").read_text()  # a `team end` run by hand logs it too


def test_a_recorded_log_outside_the_clis_session_folders_is_not_copied(home, run, tmp_path):
    (home / ".ssh").mkdir()
    (home / ".ssh/id_ed25519").write_text("private key\n")
    store.FileStore(run).add_session("agent2", "ffff", str(home / ".ssh/id_ed25519"))
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    assert not (meta.parent / ".ssh").exists()
    assert "ffff" in (meta.parent / "missing-sessions").read_text()


def test_a_recorded_link_into_a_session_folder_takes_nothing_from_beside_the_link(home, run, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "x").mkdir(parents=True)
    (elsewhere / "x/secret.txt").write_text("not a session\n")
    (elsewhere / "x.jsonl").symlink_to(home / ".claude/projects/-repo/aaaaaaaa-lead.jsonl")
    store.FileStore(run).add_session("agent2", "gggg", str(elsewhere / "x.jsonl"))
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    assert not list(meta.parent.rglob("secret.txt"))


def test_a_team_name_that_leads_out_of_the_saved_root_is_refused(home, run, tmp_path, capsys):
    (run / "lineup.json").write_text(json.dumps({"lineup": "../escaped"}))
    assert team.main(["--run", str(run), "end"]) == 1
    assert "cannot name a folder" in capsys.readouterr().err
    assert not (tmp_path / "escaped").exists() and not saved_runs(tmp_path)


def test_end_stops_this_runs_helpers_and_no_other_runs(home, run, tmp_path):
    (tmp_path / "minder.py").write_text("import time\ntime.sleep(30)\n")
    ours = subprocess.Popen([sys.executable, str(tmp_path / "minder.py"), "--run", str(run)])
    other = subprocess.Popen([sys.executable, str(tmp_path / "minder.py"), "--run", str(tmp_path / "other")])
    try:
        assert team.main(["--run", str(run), "end"]) == 0
        assert ours.wait(timeout=5) is not None
        time.sleep(0.1)
        assert other.poll() is None
    finally:
        for p in (ours, other):
            p.kill()
            p.wait()


def test_after_save_runs_with_the_saved_folder(home, run, tmp_path, monkeypatch):
    hook = tmp_path / "after"
    hook.write_text(f'#!/bin/sh\necho "$@" >"{tmp_path / "after.out"}"\n')
    hook.chmod(0o755)
    monkeypatch.setenv("AGENT_TEAM_AFTER_SAVE", f"{hook} --all")
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    assert (tmp_path / "after.out").read_text().split() == ["--all", str(meta.parent)]


def test_a_second_save_of_one_run_in_the_same_second_keeps_the_first(home, run, tmp_path, monkeypatch, capsys):
    class Frozen(ending.datetime):
        @classmethod
        def now(cls, tz=None):
            return ending.datetime(2026, 12, 11, 9, 0, 0).astimezone()

    monkeypatch.setattr(ending, "datetime", Frozen)
    assert team.main(["--run", str(run), "end"]) == 0
    first = saved_runs(tmp_path)[0].read_text()
    assert team.main(["--run", str(run), "end"]) == 1
    assert "is already there" in capsys.readouterr().err
    assert [p.read_text() for p in saved_runs(tmp_path)] == [first]
    assert not list((tmp_path / "saved").glob(".unchecked-*"))  # the second copy is not left behind


def test_a_postgres_run_saves_its_board_rows_and_its_sessions(tmp_path, monkeypatch, pg_dsn):
    h = tmp_path / "home"
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("AGENT_TEAM_SAVED", str(tmp_path / "saved"))
    monkeypatch.setenv("TEAM_END_WAIT", "0")
    monkeypatch.setattr(ending, "tell", lambda text: None)
    for var in ("TEAM_SEAT", "TEAM_RUN"):
        monkeypatch.delenv(var, raising=False)
    (tmp_path / "tmux").write_text(FAKE.format(log=tmp_path / "tmux.log", tail=""))
    (tmp_path / "tmux").chmod(0o755)
    monkeypatch.setenv("TEAM_TMUX", str(tmp_path / "tmux"))
    log = h / ".claude/projects/-repo/dddddddd-lead.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text('{"lead": 1}\n')
    other = store.new_run(tmp_path / "earlier", pg_dsn, "server", "earlier", tmp_path / "server.lock")
    other.add_session("orchestrator", "earlier-session", str(log))
    st = store.new_run(h / ".local/state/agent-team/server/runs/r2", pg_dsn, "server", "r2", tmp_path / "server.lock")
    st.write_roster({"transport": "tmux", "agents": {"orchestrator": {
        "tab_title": "orchestrator", "role": "orchestrator", "tmux_target": "orchestrator", "command": "claude"}}})
    st.add_session("orchestrator", "dddddddd-lead", str(log))
    (st.run / "lineup.json").write_text(json.dumps({"lineup": "server", "store": pg_dsn}))  # as teamrun writes it
    (st.run / "lineup.20261210T090000Z.json").write_text(json.dumps({"lineup": "server", "store": pg_dsn}))  # a relaunch kept it
    (st.run / "locks").mkdir(exist_ok=True)
    (st.run / "locks" / "board.log").write_text(f"connecting to {pg_dsn}\n")
    st.append_events([{"op": "add", "id": "T1", "title": "slow page", "by": "user"}])
    st.append_log("orchestrator", "started", "the run", None)
    assert team.main(["--run", str(st.run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    saved = meta.parent
    assert saved.parent.name == "server" and saved.name.endswith("-dddddddd")
    rows = lambda tbl: [json.loads(ln) for ln in (saved / "board" / f"{tbl}.jsonl").read_text().splitlines()]  # noqa: E731
    assert [r["session_id"] for r in rows("sessions")] == ["dddddddd-lead"]  # this run's only
    assert [r["body"]["id"] for r in rows("events")] == ["T1"]
    assert [r["event"] for r in rows("logbook")] == ["started"]
    assert not (saved / ".local/state/agent-team/server/runs/r2/store.json").exists()  # it holds the DSN
    info = json.loads(meta.read_text())
    assert info["store"] == {"team": "server", "run": "r2"}
    assert not [p for p in saved.rglob("*") if p.is_file() and pg_dsn.encode() in p.read_bytes()]  # nowhere
    assert json.loads((saved / ".local/state/agent-team/server/runs/r2/lineup.json").read_text()) == {"lineup": "server"}
    assert (saved / "DONE").is_file()


def test_a_relative_saved_root_reaches_the_after_save_hook_whole(home, run, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AGENT_TEAM_SAVED", "saved")
    hook = tmp_path / "after"
    hook.write_text(f'#!/bin/sh\ntest -f "$1/DONE" && echo found >"{tmp_path / "after.out"}"\n')  # it runs from /
    hook.chmod(0o755)
    monkeypatch.setenv("AGENT_TEAM_AFTER_SAVE", str(hook))
    assert team.main(["--run", str(run), "end"]) == 0
    assert (tmp_path / "after.out").read_text() == "found\n"


@pytest.mark.parametrize("hook", ["/no/such/converter", "'unclosed"])
def test_an_after_save_hook_that_cannot_start_leaves_the_save_standing(home, run, tmp_path, monkeypatch, capsys, hook):
    monkeypatch.setenv("AGENT_TEAM_AFTER_SAVE", hook)
    assert team.main(["--run", str(run), "end"]) == 0
    assert len(saved_runs(tmp_path)) == 1
    assert "AGENT_TEAM_AFTER_SAVE could not run" in capsys.readouterr().err


def test_seats_left_open_are_named_in_the_saved_run(home, run, tmp_path):
    data = json.loads((run / "agents.json").read_text())
    (run / "agents.json").write_text(json.dumps({**data, "transport": "cmux", "ssh": "other-mac"}))
    assert team.main(["--run", str(run), "end"]) == 1  # the other Mac's tabs are not closed from here
    (meta,) = saved_runs(tmp_path)
    (why,) = json.loads(meta.read_text())["not_closed"]
    assert "other-mac" in why


def test_a_run_whose_seats_moved_to_a_later_run_is_still_saved(home, run, tmp_path):
    data = json.loads((run / "agents.json").read_text())
    (run / "agents.json").write_text(json.dumps({**data, "workspace_id": "WS-1", "agents": {}}))
    assert team.main(["--run", str(run), "end"]) == 0
    assert len(saved_runs(tmp_path)) == 1
    assert not (tmp_path / "cmux.log").exists()  # the workspace is the later run's now
