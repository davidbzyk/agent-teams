"""team done and team end: a local team ends as a cloud lane does, closed and saved for the refinement loop."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import board
import ending
import store
import team
from test_board_rules import b, run  # noqa: F401  (run is a fixture)

FAKE = '#!/bin/sh\necho "$@" >>"{log}"\n{tail}'
# the workspace is pinned (by hand, in cmux): close-workspace is refused until it is unpinned
PINNED = (
    'case "$*" in "workspace-action --action unpin"*) touch "{unpinned}";; close-workspace*) [ -e "{unpinned}" ] || '
    '{{ echo "Error: protected: Pinned workspaces can\'t be closed while pinned. Unpin the workspace first." >&2; exit 1; }};; esac\n'
)


@pytest.fixture
def home(tmp_path, monkeypatch, run):
    """A home with two seats' CLI logs and a stranger's, the run recorded on files, and fakes for
    cmux and tmux that log each call."""
    h = tmp_path / "home"
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("AGENT_TEAM_SAVED", str(tmp_path / "saved"))
    monkeypatch.setenv("TEAM_END_WAIT", "0")
    monkeypatch.setattr(ending, "tell", lambda text: None)
    # cmux will not close a workspace whose tabs still run something unless told to, nor a pinned one
    held = PINNED.format(unpinned=tmp_path / "unpinned") + 'case "$*" in close-workspace*) case "$*" in *--force*) ;; *) echo "Error: confirmation_required" >&2; exit 1;; esac;; esac\n'
    for name, tail in (("cmux", held), ("tmux", "")):
        fake = tmp_path / name
        fake.write_text(FAKE.format(log=tmp_path / f"{name}.log", tail=tail))
        fake.chmod(0o755)
    monkeypatch.setenv("ORCHESTRA_CMUX", str(tmp_path / "cmux"))
    monkeypatch.setenv("TEAM_TMUX", str(tmp_path / "tmux"))
    monkeypatch.setenv("LANES_TMUX", str(tmp_path / "tmux"))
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
    assert (tmp_path / "cmux.log").read_text().splitlines() == [
        "workspace-action --action unpin --workspace WS-1",  # a pinned workspace cannot be closed
        "close-workspace --workspace WS-1 --force",
    ]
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


def test_a_saved_run_is_one_the_plugins_se_toml_reads_whole(home, run, tmp_path):
    """trace-to-skill finds a team's saved runs by se.toml's [runs] alone: its layout, its done file and
    its log folders name what team end writes, or no run of it is read."""
    runs = tomllib.loads((Path(__file__).resolve().parents[1] / "se.toml").read_text())["runs"]
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    saved = meta.parent
    assert runs["layout"] == "{lane}/{run}" and saved.parent.parent == tmp_path / "saved"
    assert (saved / runs["done"]).is_file()
    logs = [saved / folder for folder in runs["logs"]]
    clis = [p for p in saved.rglob("*") if p.is_file() and p.relative_to(saved).parts[0] in (".claude", ".codex", ".gemini", ".grok", ".pi")]
    assert len(clis) > 4 and [p for p in clis if not any(p.is_relative_to(f) for f in logs)] == []
    # every session folder a save can copy into, not only those this run's seats wrote to
    assert [p for p in ending.LOGS if not any(p.is_relative_to(f) for f in map(Path, runs["logs"]))] == []


def tmux_team(run, tmp_path, monkeypatch, lane1_run, targets=("orchestrator", "lane1"), panes_fail=False, no_server=False):
    """A tmux roster of two seats and its lanes' cmux workspace; tmux says which run made each
    seat's session (its @team-run), or fails to answer. What tmux and cmux were told to close."""
    sock = tmp_path / "server.sock"
    sock.touch()
    panes = f"orchestrator\t%%1\t100\t{run}\nlane1\t%%2\t100\t{lane1_run}\n"  # printf: %% is a %
    listing = "exit 1" if panes_fail else f"printf '{panes}'"
    dead = f'echo "no server running on {sock}" >&2; exit 1'  # its server is gone, the socket file left behind
    tail = dead if no_server else f"case \"$*\" in *list-panes*) {listing};; esac"
    (tmp_path / "tmux").write_text(FAKE.format(log=tmp_path / "tmux.log", tail=tail + "\n"))
    tree = {"windows": [{"workspaces": [{"title": "Issue Lanes", "id": "LANES-1", "ref": "workspace:9"}]}]}
    (tmp_path / "cmux").write_text(FAKE.format(log=tmp_path / "cmux.log", tail=PINNED.format(unpinned=tmp_path / "unpinned") + f"""case "$1" in tree) echo '{json.dumps(tree)}';; close-workspace) case "$*" in *--force*) ;; *) exit 1;; esac;; esac\n"""))
    seat = {"orchestrator": {"role": "orchestrator", "command": "claude"}, "lane1": {"command": "codex"}}
    roster = {"transport": "tmux", "tmux_socket": str(sock),
              "agents": {tab: {"tab_title": tab, "tmux_session": tab, "tmux_target": target, **seat[tab]}
                         for tab, target in zip(seat, targets)},
              "lanes_workspace": "Issue Lanes"}  # fmt: skip
    (run / "agents.json").write_text(json.dumps(roster))
    code = team.main(["--run", str(run), "end"])
    kills = [c.split(" ", 2)[2] for c in (tmp_path / "tmux.log").read_text().splitlines() if " kill" in c]  # past -S <socket>
    cmux = tmp_path / "cmux.log"
    closes = [c for c in (cmux.read_text() if cmux.exists() else "").splitlines() if c.startswith("close")]
    return code, kills, closes


def test_end_closes_a_tmux_rosters_seats_session_by_session(home, run, tmp_path, monkeypatch):
    code, kills, closes = tmux_team(run, tmp_path, monkeypatch, lane1_run=run)
    assert code == 0
    assert kills == ["kill-session -t =orchestrator", "kill-session -t =lane1"]  # = : never lane10 for lane1
    assert closes == ["close-workspace --workspace LANES-1 --force"]  # the lanes' cmux tabs too


def test_a_server_seat_is_closed_with_every_window_it_opened(home, run, tmp_path, monkeypatch):
    # the server records a seat's pane; the seat may have opened more windows in its session, and the
    # recorded pane (%9) may have exited while they run on
    code, kills, _ = tmux_team(run, tmp_path, monkeypatch, lane1_run=run, targets=("%9", "%2"))
    assert code == 0
    assert kills == ["kill-session -t =orchestrator", "kill-session -t =lane1"]  # the sessions found, whole


def test_a_prefixed_seat_is_found_by_its_own_session_beside_another_teams(home, run, tmp_path, monkeypatch):
    # alert triage beside issue lanes on one tmux server: triage's tabs keep their plain names, and
    # its sessions carry its prefix; issue lanes' own orchestrator session is plain "orchestrator"
    sock = tmp_path / "server.sock"
    sock.touch()
    panes = f"orchestrator\t%%1\t100\t{tmp_path / 'lanes'}\ntriage-orchestrator\t%%2\t200\t{run}\n"
    (tmp_path / "tmux").write_text(FAKE.format(log=tmp_path / "tmux.log", tail=f"case \"$*\" in *list-panes*) printf '{panes}';; esac\n"))
    roster = {"transport": "tmux", "tmux_socket": str(sock),
              "agents": {"orchestrator": {"tab_title": "orchestrator", "role": "orchestrator", "command": "claude",
                                          "tmux_target": "triage-orchestrator", "tmux_session_created": "200"}}}  # fmt: skip
    (run / "agents.json").write_text(json.dumps(roster))
    assert team.main(["--run", str(run), "end"]) == 0
    kills = [c.split(" ", 2)[2] for c in (tmp_path / "tmux.log").read_text().splitlines() if " kill" in c]
    assert kills == ["kill-session -t =triage-orchestrator"]  # never issue lanes' orchestrator


def test_end_leaves_a_seat_whose_session_a_later_run_has_taken(home, run, tmp_path, monkeypatch):
    code, kills, closes = tmux_team(run, tmp_path, monkeypatch, lane1_run=tmp_path / "later")
    assert kills == ["kill-session -t =orchestrator"]
    assert closes == []  # the lanes' workspace holds the later run's seat


@pytest.mark.parametrize("record", [{"transport": "tmux", "tmux_socket": "default", "agents": {}}, {}])
def test_a_run_with_an_empty_seat_record_closes_the_sessions_it_started(home, run, tmp_path, record):
    # the server launcher marks each session with its run (@team-run), even when the seats record
    # was never written: those are this run's, and another run's session stays
    sessions = f"et-orchestrator\t{run}\net-agent1\t{run}\nb-orchestrator\t{tmp_path / 'other'}\nplain\t\n"
    (tmp_path / "tmux").write_text(FAKE.format(log=tmp_path / "tmux.log", tail=f"case \"$*\" in *list-sessions*) printf '{sessions}';; esac\n"))
    (run / "agents.json").write_text(json.dumps(record))
    assert team.main(["--run", str(run), "end"]) == 0
    kills = [c for c in (tmp_path / "tmux.log").read_text().splitlines() if "kill-session" in c]
    assert kills == ["-L default kill-session -t =et-orchestrator", "-L default kill-session -t =et-agent1"]


def test_a_cmux_run_whose_seats_moved_on_never_asks_tmux(home, run, tmp_path):
    (run / "agents.json").write_text(json.dumps({"transport": "cmux", "agents": {}}))
    assert team.main(["--run", str(run), "end"]) == 0
    assert not (tmp_path / "tmux.log").exists()  # a Mac on cmux alone may have no tmux


def test_an_empty_seat_record_on_a_machine_without_tmux_leaves_nothing_open(home, run, tmp_path, monkeypatch):
    monkeypatch.setenv("TEAM_TMUX", str(tmp_path / "no-tmux"))
    (run / "agents.json").write_text(json.dumps({}))
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    assert json.loads(meta.read_text())["not_closed"] == []  # no tmux, so no session of it runs


def test_seats_of_a_tmux_with_no_server_are_closed_and_so_is_their_workspace(home, run, tmp_path, monkeypatch):
    code, kills, closes = tmux_team(run, tmp_path, monkeypatch, lane1_run=run, no_server=True)
    assert code == 0 and kills == []  # nothing runs there
    assert closes == ["close-workspace --workspace LANES-1 --force"]


def test_seats_tmux_cannot_list_are_named_as_maybe_open_and_their_workspace_stays(home, run, tmp_path, monkeypatch):
    code, kills, closes = tmux_team(run, tmp_path, monkeypatch, lane1_run=run, panes_fail=True)
    assert code == 1 and kills == [] and closes == []  # whose seats run there is unknown
    (meta,) = saved_runs(tmp_path)
    left = json.loads(meta.read_text())["not_closed"]
    assert [ln.split(":")[0] for ln in left] == ["tmux seat orchestrator", "tmux seat lane1"]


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


def test_a_grok_session_its_hooks_named_no_file_for_is_found_in_groks_host(home, run, tmp_path):
    # grok 2.0's unified host names no file to its hooks: the conversation is under projects/, its
    # tool results in the session's own database
    talk = home / ".grok/agent-host/projects/Users-me-repo/agent-transcripts/ffff"
    (talk / "compaction").mkdir(parents=True)
    (talk / "ffff.jsonl").write_text('{"role": "user"}\n')
    (talk / "compaction/segment_000.md").write_text("earlier\n")
    (home / ".grok/agent-host/sessions/ffff").mkdir(parents=True)
    (home / ".grok/agent-host/sessions/ffff/session.sqlite").write_bytes(b"SQLite format 3\x00")
    (home / ".grok/agent-host/sessions/gggg").mkdir()  # another session's
    store.FileStore(run).add_session("agent1", "ffff", "")
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    got = {str(p.relative_to(meta.parent)) for p in meta.parent.rglob("*") if p.is_file()}
    assert {".grok/agent-host/projects/Users-me-repo/agent-transcripts/ffff/ffff.jsonl",
            ".grok/agent-host/projects/Users-me-repo/agent-transcripts/ffff/compaction/segment_000.md",
            ".grok/agent-host/sessions/ffff/session.sqlite"} <= got  # fmt: skip
    assert not any("gggg" in g for g in got)
    assert "ffff" not in (meta.parent / "missing-sessions").read_text()
    (one,) = [s for s in json.loads(meta.read_text())["seats"] if s["seat"] == "agent1"]
    assert [(x["id"], x["file"]) for x in one["sessions"]] == [
        ("ffff", ".grok/agent-host/projects/Users-me-repo/agent-transcripts/ffff/ffff.jsonl")]


def grok_session(home: Path, session: str) -> None:
    talk = home / f".grok/agent-host/projects/Users-me-repo/agent-transcripts/{session}"
    talk.mkdir(parents=True)
    (talk / f"{session}.jsonl").write_text('{"role": "user"}\n')
    (home / f".grok/agent-host/sessions/{session}").mkdir(parents=True)
    (home / f".grok/agent-host/sessions/{session}/session.sqlite").write_bytes(b"SQLite format 3\x00")


def test_a_grok_session_in_a_seats_own_home_is_saved_where_groks_sessions_go(home, run, tmp_path):
    # a seat sent to the proxy keeps Grok's home beside the run (bin/proxied), never saved as it is
    grok_session(run.parent / ".homes" / run.name / "agent1", "ffff")
    store.FileStore(run).add_session("agent1", "ffff", "")
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    got = {str(p.relative_to(meta.parent)) for p in meta.parent.rglob("*") if p.is_file()}
    assert {".grok/agent-host/projects/Users-me-repo/agent-transcripts/ffff/ffff.jsonl",
            ".grok/agent-host/sessions/ffff/session.sqlite"} <= got  # fmt: skip
    assert not any("scratch" in g for g in got)
    assert "ffff" not in (meta.parent / "missing-sessions").read_text()


def test_a_grok_transcript_named_in_a_seats_own_home_is_saved_where_groks_sessions_go(home, run, tmp_path):
    talk = run.parent / ".homes" / run.name / "agent1" / ".grok/sessions/Users-me-repo/ffff"
    talk.mkdir(parents=True)
    (talk / "chat_history.jsonl").write_text('{"kind": "user"}\n')
    store.FileStore(run).add_session("agent1", "ffff", str(talk / "chat_history.jsonl"))
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    assert (meta.parent / ".grok/sessions/Users-me-repo/ffff/chat_history.jsonl").is_file()
    assert "ffff" not in (meta.parent / "missing-sessions").read_text()


def test_a_link_inside_a_seat_home_takes_nothing_from_where_it_leads(home, run, tmp_path):
    seat = run.parent / ".homes" / run.name / "agent1"
    grok_session(seat, "ffff")
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "ffff").mkdir(parents=True)
    (elsewhere / "ffff/not-a-session.txt").write_text("from outside the seat's home\n")
    shutil.rmtree(seat / ".grok/agent-host/sessions")
    (seat / ".grok/agent-host/sessions").symlink_to(elsewhere)
    store.FileStore(run).add_session("agent1", "ffff", "")
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    assert (meta.parent / ".grok/agent-host/projects/Users-me-repo/agent-transcripts/ffff/ffff.jsonl").is_file()
    assert not list(meta.parent.rglob("not-a-session.txt"))


def test_a_linked_seat_home_takes_nothing_from_where_it_leads(home, run, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    grok_session(elsewhere, "ffff")
    (run.parent / ".homes" / run.name / "agent1").parent.mkdir(parents=True)
    (run.parent / ".homes" / run.name / "agent1").symlink_to(elsewhere)
    store.FileStore(run).add_session("agent1", "ffff", "")
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    assert not list(meta.parent.rglob("ffff.jsonl"))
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
    monkeypatch.setenv("LANES_TMUX", str(tmp_path / "tmux"))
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
    ending.cmd_issue(st.run, "https://linear.app/x/issue/X-1", f"Pick up here: the board read {pg_dsn} slowly\n")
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
    assert info["issue"]["text"] == "Pick up here: the board read <store address> slowly\n"  # run.json too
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


@pytest.mark.parametrize("other", ["later", "later-ended", "older"])
def test_a_workspace_is_left_only_to_a_later_run_that_has_not_ended(home, run, tmp_path, other):
    data = json.loads((run / "agents.json").read_text())
    (run / "agents.json").write_text(json.dumps({**data, "workspace_id": "WS-1"}))
    os.utime(run / "agents.json", (1000, 1000))  # this run took the workspace at 1000
    beside = tmp_path / "beside"
    beside.mkdir()
    (beside / "agents.json").write_text(json.dumps({**data, "run": "beside", "workspace_id": "WS-1"}))
    took = 500 if other == "older" else 2000  # an older run's roster still names it, never ended
    os.utime(beside / "agents.json", (took, took))
    if other == "later-ended":
        (beside / "ended").touch()
    code = team.main(["--run", str(run), "end"])
    cmux = tmp_path / "cmux.log"
    closes = [c for c in (cmux.read_text() if cmux.exists() else "").splitlines() if c.startswith("close")]
    (meta,) = saved_runs(tmp_path)
    left = json.loads(meta.read_text())["not_closed"]
    if other == "later":
        assert code == 1 and closes == []  # its seats are the later run's now
        assert "beside" in left[0]
    else:
        assert code == 0 and closes == ["close-workspace --workspace WS-1 --force"] and left == []


def test_a_run_whose_roster_is_a_list_of_seats_is_saved_with_them(home, run, tmp_path):
    data = json.loads((run / "agents.json").read_text())
    seats = [{**{k: v for k, v in a.items() if k != "surface"}, "tmux_target": a["tab_title"]} for a in data["agents"].values()]
    (run / "agents.json").write_text(json.dumps(seats))  # team.parse_roster's other shape: tmux seats, socket "default"
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    seats = {s["seat"]: s for s in json.loads(meta.read_text())["seats"]}
    assert seats["orchestrator"]["cli"] == "claude" and seats["orchestrator"]["model"] == "opus"
    assert seats["orchestrator"]["sessions"][0]["id"] == "aaaaaaaa-lead"


def test_a_run_whose_seats_moved_to_a_later_run_is_still_saved(home, run, tmp_path):
    data = json.loads((run / "agents.json").read_text())
    (run / "agents.json").write_text(json.dumps({**data, "workspace_id": "WS-1", "agents": {}}))
    assert team.main(["--run", str(run), "end"]) == 0
    assert len(saved_runs(tmp_path)) == 1
    assert not (tmp_path / "cmux.log").exists()  # the workspace is the later run's now


def test_the_runs_scratch_folder_is_left_out_of_the_save(home, run, tmp_path):
    (run / "scratch/agent1/uv-cache").mkdir(parents=True)  # a seat's throwaway space: clones, caches, build output
    (run / "scratch/agent1/uv-cache/wheel.bin").write_bytes(b"\0" * 64)
    (run / "plans").mkdir()
    (run / "plans/agent1-T1.md").write_text("the plan\n")
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    got = {str(p.relative_to(meta.parent)) for p in meta.parent.rglob("*")}
    assert "run/plans/agent1-T1.md" in got
    assert not [g for g in got if g.startswith("run/scratch")]


def test_convert_turns_each_saved_log_folder_into_atif_before_the_after_save_hook(home, run, tmp_path, monkeypatch):
    calls = tmp_path / "calls"
    conv = tmp_path / "convert"
    conv.write_text(f'#!/bin/sh\necho "convert $*" >>"{calls}"\n')
    conv.chmod(0o755)
    after = tmp_path / "after"
    after.write_text(f'#!/bin/sh\necho "after $*" >>"{calls}"\n')
    after.chmod(0o755)
    monkeypatch.setenv("AGENT_TEAM_CONVERT", str(conv))
    monkeypatch.setenv("AGENT_TEAM_AFTER_SAVE", str(after))
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    d = meta.parent
    assert calls.read_text().splitlines() == [
        f"convert {d}/{logs} --all --out {d}/atif/{out}"
        for logs, out in ((".claude/projects", "claudeprojects"), (".codex/sessions", "codexsessions"),
                          (".gemini/antigravity-cli/brain", "geminiantigravity-clibrain"), (".grok/sessions", "groksessions"))
    ] + [f"after {d}"]  # fmt: skip


def test_a_converter_that_fails_leaves_the_save_standing(home, run, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("AGENT_TEAM_CONVERT", "/no/such/converter")
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    assert (meta.parent / "DONE").is_file()
    assert "could not convert" in capsys.readouterr().err


@pytest.fixture
def wire(tmp_path, monkeypatch):
    """Another machine's home, and fakes on PATH that log each call: ssh runs its command in that home
    (with a login shell that reads no profile, which would put the real psql first), rsync copies a
    folder into it, and psql takes the row it is given."""
    remote, log, fakes = tmp_path / "remote", tmp_path / "wire.log", tmp_path / "wire"
    remote.mkdir()
    fakes.mkdir()
    (fakes / "login").write_text('#!/bin/sh\nshift\nexec /bin/sh -c "$1"\n')
    (fakes / "login").chmod(0o755)
    bodies = {
        "ssh": f'while [ "$1" = -o ]; do shift 2; done; shift\ncd "{remote}" && HOME="{remote}" SHELL="{fakes / "login"}" exec /bin/sh -c "$*"\n',
        "rsync": f'for a; do src=$dst; dst=$a; done\nmkdir -p "{remote}/${{dst#*:}}" && cp -R "$src". "{remote}/${{dst#*:}}"\n',
        "psql": f'cat >>"{log}"\n',
    }
    for name, body in bodies.items():
        (fakes / name).write_text(f'#!/bin/sh\necho "{name} $*" >>"{log}"\n{body}')
        (fakes / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{fakes}:{os.environ['PATH']}")
    monkeypatch.delenv("AGENT_TEAM_PSQL", raising=False)  # yours would reach a real database from the "host"
    return remote, log


def rows(log: Path) -> int:
    """How many rows psql was given: the lines it read, never the ssh command that holds one."""
    return sum(line.startswith("insert into saved (vm, lane, folder)") for line in log.read_text().splitlines())


def files_in(folder: Path) -> list[str]:
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())


def test_a_run_saved_with_a_host_to_publish_to_lands_there_whole_and_is_announced_in_its_database(home, run, tmp_path, monkeypatch, wire):
    remote, log = wire
    (tmp_path / "settings.env").write_text("LANE_PROXY=\nAGENT_TEAM_PUBLISH=mac\nexport AGENT_TEAM_SAVED_DB='lanes'\n")
    monkeypatch.setenv("AGENT_TEAM_PROXY_ENV", str(tmp_path / "settings.env"))
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    dest = meta.parent
    there = remote / ".local/share/agent-team-runs" / dest.parent.name / dest.name
    assert files_in(there) == files_in(dest) and (there / "DONE").is_file()
    assert [p.name for p in there.parent.iterdir()] == [dest.name]  # nothing half-copied left beside it
    calls = log.read_text()
    assert f"-v lane={dest.parent.name} -v folder={there} -d lanes" in calls
    assert rows(log) == 1


def test_a_machine_whose_proxy_is_kept_in_its_own_file_still_publishes_from_the_repos_env(home, run, tmp_path, monkeypatch, wire):
    remote, log = wire
    (tmp_path / "proxy.env").write_text("LANE_PROXY=http://proxy.example\nLANE_PROXY_KEY=k\n")
    monkeypatch.setenv("AGENT_TEAM_PROXY_ENV", str(tmp_path / "proxy.env"))
    (tmp_path / "repo.env").write_text("AGENT_TEAM_PUBLISH=mac\nAGENT_TEAM_SAVED_DB=lanes\n")
    monkeypatch.setattr(ending.proxy, "OURS", tmp_path / "repo.env")
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    assert (remote / ".local/share/agent-team-runs" / meta.parent.parent.name / meta.parent.name / "DONE").is_file()
    assert rows(log) == 1


def test_no_test_reads_the_publish_settings_of_the_checkout_it_runs_in(run, tmp_path):
    # the suite run from a checkout whose .env publishes would announce its fixture runs for real
    checkout = Path(ending.__file__).resolve().parents[3] / ".env"
    assert ending.proxy.OURS != checkout and not ending.proxy.OURS.exists()


def test_a_run_saved_with_nowhere_to_publish_to_announces_nothing(home, run, tmp_path, wire):
    assert team.main(["--run", str(run), "end"]) == 0
    assert saved_runs(tmp_path) and not wire[1].exists()


def test_a_run_saved_with_only_a_database_is_announced_where_it_was_saved(home, run, tmp_path, monkeypatch, wire):
    monkeypatch.setenv("AGENT_TEAM_SAVED_DB", "lanes")
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    calls = wire[1].read_text()
    assert f"-v folder={meta.parent} -d lanes" in calls
    assert "ssh" not in calls and "rsync" not in calls


def test_a_publish_that_fails_leaves_the_save_and_team_publish_finishes_it_once(home, run, tmp_path, monkeypatch, wire, capsys):
    remote, log = wire
    monkeypatch.setenv("AGENT_TEAM_PUBLISH", "mac")
    monkeypatch.setenv("AGENT_TEAM_SAVED_DB", "lanes")
    rsync = tmp_path / "wire" / "rsync"
    good = rsync.read_text()
    rsync.write_text('#!/bin/sh\necho "rsync: connection unexpectedly closed" >&2\nexit 12\n')
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    dest = meta.parent
    assert f"run `team publish {dest}`" in capsys.readouterr().err
    assert rows(log) == 0  # a run not there is never announced
    rsync.write_text(good)
    for _ in range(2):  # a second publish finds it there and announces it again, copied once
        assert team.main(["publish", str(dest)]) == 0
    there = remote / ".local/share/agent-team-runs" / dest.parent.name / dest.name
    assert files_in(there) == files_in(dest)
    assert [p.name for p in there.parent.iterdir()] == [dest.name]
    assert rows(log) == 2


def test_the_hosts_own_psql_setting_writes_its_row(home, run, tmp_path, monkeypatch, wire):
    remote, log = wire
    fakes = tmp_path / "wire"
    (fakes / "pg-of-the-host").write_text((fakes / "psql").read_text())
    (fakes / "pg-of-the-host").chmod(0o755)
    (fakes / "psql").write_text('#!/bin/sh\necho "psql: not found" >&2\nexit 127\n')  # the host's PATH has none
    ssh = fakes / "ssh"
    ssh.write_text(ssh.read_text().replace("SHELL=", f'AGENT_TEAM_PSQL="{fakes / "pg-of-the-host"}" SHELL='))
    monkeypatch.setenv("AGENT_TEAM_PUBLISH", "mac")
    monkeypatch.setenv("AGENT_TEAM_SAVED_DB", "lanes")
    assert team.main(["--run", str(run), "end"]) == 0
    assert rows(log) == 1


def test_a_retry_after_the_row_failed_announces_the_run_without_copying_it_again(home, run, tmp_path, monkeypatch, wire):
    remote, log = wire
    fakes = tmp_path / "wire"
    psql = (fakes / "psql").read_text()
    (fakes / "psql").write_text('#!/bin/sh\necho "psql: connection refused" >&2\nexit 2\n')
    monkeypatch.setenv("AGENT_TEAM_PUBLISH", "mac")
    monkeypatch.setenv("AGENT_TEAM_SAVED_DB", "lanes")
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    dest = meta.parent
    there = remote / ".local/share/agent-team-runs" / dest.parent.name / dest.name
    assert (there / "DONE").is_file() and rows(log) == 0
    (fakes / "psql").write_text(psql)
    (fakes / "rsync").write_text('#!/bin/sh\necho "rsync: copied again" >&2\nexit 1\n')
    assert team.main(["publish", str(dest)]) == 0
    assert rows(log) == 1 and files_in(there) == files_in(dest)


def test_publish_takes_only_a_saved_run(run, monkeypatch, capsys):
    monkeypatch.setenv("AGENT_TEAM_SAVED_DB", "lanes")
    assert team.main(["publish", str(run)]) != 0
    assert "is not a saved run" in capsys.readouterr().err
