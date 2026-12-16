"""store.py on Postgres: comments are the team's and kept in order, and a team's run is found by
the workspace its roster names."""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pg
import store


def make(tmp: Path, dsn: str, run_id: str, team: str = "mac") -> store.PgStore:
    return store.new_run(tmp / run_id, dsn, team, run_id, tmp / f"{team}.lock")


def test_a_run_the_database_will_not_take_leaves_no_folder(tmp_path, pg_dsn):
    make(tmp_path, pg_dsn, "r1")
    with pytest.raises(store.pg.PgError):
        store.new_run(tmp_path / "again", pg_dsn, "mac", "r1", tmp_path / "mac.lock")  # its id is taken
    assert not (tmp_path / "again").exists()


def test_a_run_whose_folder_cannot_be_made_leaves_no_row(tmp_path, pg_dsn, monkeypatch):
    def full(*_a, **_k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(store, "write_atomic", full)
    with pytest.raises(OSError):
        make(tmp_path, pg_dsn, "r1")
    assert "r1" not in store.run_ids(pg_dsn) and not (tmp_path / "r1").exists()


def test_a_folder_another_process_made_meanwhile_is_left_alone(tmp_path, pg_dsn, monkeypatch):
    theirs = tmp_path / "r1"
    real_run = store.PgStore._run

    def then_made(self, sql, **values):  # the folder appears between the check and the mkdir
        real_run(self, sql, **values)
        theirs.mkdir(exist_ok=True)
        (theirs / "keep").write_text("theirs")

    monkeypatch.setattr(store.PgStore, "_run", then_made)
    with pytest.raises(FileExistsError):
        make(tmp_path, pg_dsn, "r1")
    assert (theirs / "keep").read_text() == "theirs"
    assert "r1" not in store.run_ids(pg_dsn)


def test_comments_are_kept_in_order_per_ticket(tmp_path, pg_dsn):
    s = make(tmp_path, pg_dsn, "r1")
    s.append_comment("T1", "user", "Use the newest-first sort")
    s.append_comment("T2", "agent1", "on it")
    s.append_comment("T1", "agent1", "line one\nline two")
    got = s.comments("T1")
    assert [(c["by"], c["body"]) for c in got] == [
        ("user", "Use the newest-first sort"),
        ("agent1", "line one\nline two"),
    ]
    assert all(c["ticket"] == "T1" for c in got) and got[0]["n"] < got[1]["n"]
    every = s.comments()
    assert [c["ticket"] for c in every] == ["T1", "T2", "T1"]
    assert all(isinstance(datetime.fromisoformat(c["ts"]), datetime) for c in every)


def test_comments_are_the_teams_not_the_runs(tmp_path, pg_dsn):
    make(tmp_path, pg_dsn, "r1").append_comment("T1", "user", "first run")
    assert [c["body"] for c in make(tmp_path, pg_dsn, "r2").comments("T1")] == ["first run"]
    assert make(tmp_path, pg_dsn, "b1", team="server").comments() == []


def test_run_for_workspace_prefers_the_ref_then_the_newest_title(tmp_path, pg_dsn):
    r1 = make(tmp_path, pg_dsn, "r1")
    r1.write_roster({"workspace": "workspace:1", "workspace_title": "Mac Orchestra", "agents": {}})
    r2 = make(tmp_path, pg_dsn, "r2")
    r2.write_roster({"workspace": "workspace:2", "workspace_title": "Mac Orchestra", "agents": {}})
    other = make(tmp_path, pg_dsn, "b1", team="server")
    other.write_roster({"workspace": "workspace:9", "workspace_title": "Mac Orchestra", "agents": {}})

    find = lambda ref, title="Mac Orchestra": store.run_for_workspace(pg_dsn, "mac", ref, title)  # noqa: E731
    assert find("workspace:1") == tmp_path / "r1"
    assert find("workspace:9") == tmp_path / "r2"  # the server's workspace:9 is not this team's
    assert find("workspace:9", "Another") is None
    (tmp_path / "r2" / "store.json").unlink()
    assert find("workspace:9") == tmp_path / "r1"
    assert find(None, None) is None


def test_run_for_workspace_needs_the_title_with_the_ref(tmp_path, pg_dsn):
    r1 = make(tmp_path, pg_dsn, "r1")
    r1.write_roster({"workspace": "workspace:1", "workspace_title": "Mac Orchestra", "agents": {}})
    # after a cmux restart workspace:1 can be another workspace: the ref alone is not this run's
    assert store.run_for_workspace(pg_dsn, "mac", "workspace:1", "Another") is None


def test_the_run_that_took_a_workspace_last_is_known_by_when(tmp_path, pg_dsn):
    r1 = make(tmp_path, pg_dsn, "r1")
    r1.write_roster({"workspace_id": "WS-1", "agents": {}})
    r2 = make(tmp_path, pg_dsn, "r2")
    r2.write_roster({"workspace_id": "WS-1", "agents": {"lead": {"tab_title": "lead", "surface": "s:1"}}})
    pg.run(pg_dsn, "update runs set started = now() - interval '1 hour' where id = 'r2'")
    (earlier,) = r2.other_workspaces()["WS-1"]
    assert earlier[0] == tmp_path / "r1"
    assert earlier[1] < r2.took_workspace()  # r2 began before r1 but its seat came in after
    (later,) = r1.other_workspaces()["WS-1"]
    assert later == (tmp_path / "r2", r2.took_workspace()) and later[1] > r1.took_workspace()


def test_run_ids_and_team_has_runs(tmp_path, pg_dsn):
    assert store.run_ids(pg_dsn) == set() and not store.team_has_runs(pg_dsn, "mac")
    make(tmp_path, pg_dsn, "r1")
    make(tmp_path, pg_dsn, "b1", team="server")
    assert store.run_ids(pg_dsn) == {"r1", "b1"}
    assert store.team_has_runs(pg_dsn, "mac") and not store.team_has_runs(pg_dsn, "other")


def test_two_teams_starting_in_the_same_minute_get_different_run_ids(tmp_path, pg_dsn, monkeypatch):
    import teamrun

    monkeypatch.setattr(teamrun, "STATE", tmp_path / "state")
    monkeypatch.setattr(teamrun, "new_run_id", lambda runs, now=None, taken=frozenset(), _f=teamrun.new_run_id:
                        _f(runs, datetime(2026, 11, 30, 18, 40), taken))
    (tmp_path / "state").mkdir()
    lineup = {"store": pg_dsn}
    first = teamrun.start(tmp_path / "l.json", {**lineup, "lineup": "server"}, b"{}")
    second = teamrun.start(tmp_path / "l.json", {**lineup, "lineup": "server-b"}, b"{}")
    assert (first.run.name, second.run.name) == ("2026-11-30-1840", "2026-11-30-1840-b")
    assert store.run_ids(pg_dsn) == {"2026-11-30-1840", "2026-11-30-1840-b"}


def test_a_file_runs_logbook_rows_leave_out_the_tables_header(tmp_path):
    template = Path(__file__).resolve().parents[1] / "templates" / "team-run" / "logbook.md"
    text = template.read_text() + "\n| 11-27 10:00 | agent1 | started | T1 |\n"
    (tmp_path / "logbook.md").write_text(text)
    assert store.FileStore(tmp_path).log_rows(0) == ["| 11-27 10:00 | agent1 | started | T1 |"]
    (tmp_path / "logbook.md").write_text("| when | who | event | detail |\n|---|---|---|---|\n")
    assert store.FileStore(tmp_path).log_rows(0) == []


def test_run_for_workspace_prefers_the_workspace_id(tmp_path, pg_dsn):
    # a ref is reused after a cmux restart; the workspace's id is its own
    make(tmp_path, pg_dsn, "r1").write_roster({
        "workspace": "workspace:1", "workspace_id": "ID-A", "workspace_title": "Mac Orchestra",
        "agents": {}})
    make(tmp_path, pg_dsn, "r2").write_roster({
        "workspace": "workspace:2", "workspace_id": "ID-B", "workspace_title": "Mac Orchestra",
        "agents": {}})
    find = lambda ref, wid, title="Mac Orchestra": store.run_for_workspace(  # noqa: E731
        pg_dsn, "mac", ref, title, wid)
    assert find("workspace:1", "ID-B") == tmp_path / "r2"  # r2's workspace got r1's old ref
    assert find("workspace:2", "ID-A") == tmp_path / "r1"  # the older run, by its id
    assert find("workspace:1", "ID-C") == tmp_path / "r2"  # an id no run recorded: the newest
    assert find("workspace:7", "ID-A", "Renamed") == tmp_path / "r1"  # the id outlives a rename


LINEUPS = Path(__file__).resolve().parents[1] / "lineups"


@pytest.mark.parametrize("name", ["server", "server-b"])
def test_a_server_run_has_the_team_settings_that_enforce_its_rungs(tmp_path, pg_dsn, monkeypatch, name):
    import board
    import orchestra
    import teamrun

    monkeypatch.setattr(teamrun, "STATE", tmp_path / "state")
    path = LINEUPS / f"{name}.json"
    raw, seats = orchestra.load_lineup(path)
    run = teamrun.start(path, {**json.loads(path.read_text()), "store": pg_dsn}, raw).run
    seat = {s["model_window"]: s["tab"] for s in seats if s["tab"] != "orchestrator"}
    ticket = {"id": "T1", "class": "database"}
    assert "rung HIGH;" in (board.above(run, seat["haiku"], ticket) or "")  # the template's database rung
    assert board.above(run, seat["opus"], ticket) is None
    assert str(run) in (run / "brief.md").read_text()
    assert not (run / "logbook.md").exists()  # in the database


def test_a_server_lineups_own_templates_replace_the_shared_ones(tmp_path, pg_dsn, monkeypatch):
    import teamrun

    monkeypatch.setattr(teamrun, "STATE", tmp_path / "state")
    monkeypatch.setattr(teamrun, "tailnet", lambda: "no tailnet")
    (tmp_path / "own").mkdir()
    (tmp_path / "own" / "brief.md").write_text("The backlog of {{team}}\n")
    lineup = {"lineup": "ours", "store": pg_dsn, "templates": "own"}
    run = teamrun.start(tmp_path / "l.json", lineup, b"{}").run
    assert (run / "brief.md").read_text() == "The backlog of ours\n"
    assert (run / "team.toml").is_file()


def test_a_server_launch_makes_its_teams_folder_of_saved_runs(tmp_path, pg_dsn, monkeypatch):
    import teamrun

    monkeypatch.setattr(teamrun, "STATE", tmp_path / "state")
    monkeypatch.setattr(teamrun, "tailnet", lambda: "no tailnet")
    monkeypatch.setenv("AGENT_TEAM_SAVED", str(tmp_path / "saved"))
    teamrun.start(tmp_path / "l.json", {"lineup": "server-b", "store": pg_dsn}, json.dumps({"lineup": "server-b"}).encode())
    assert (tmp_path / "saved" / "server-b").is_dir()


def test_a_file_roster_saved_with_a_bom_is_read(tmp_path):
    roster = {"dir": "/repo", "agents": {"lead": {"role": "orchestrator"}}}
    (tmp_path / "agents.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(roster).encode())
    assert store.FileStore(tmp_path).roster_data() == roster


@pytest.mark.parametrize("on_pg", [True, False])
def test_a_resumed_session_is_kept_once_and_a_new_one_after_it(tmp_path, request, on_pg):
    st = make(tmp_path, request.getfixturevalue("pg_dsn"), "r1") if on_pg else store.FileStore(tmp_path)
    for sid in ("a", "b", "a"):  # b came with a /clear; a was then resumed
        st.add_session("agent3", sid)
    st.add_session("orchestrator", "a")
    if on_pg:
        got = st._rows("select seat, session_id from sessions order by started, session_id")
        rows = [(r["seat"], r["session_id"]) for r in got]
    else:
        rows = [(r["seat"], r["session_id"]) for r in map(json.loads, (tmp_path / "sessions.jsonl").read_text().splitlines())]
    assert rows == [("agent3", "a"), ("agent3", "b"), ("orchestrator", "a")]


def test_a_session_file_cut_mid_character_still_takes_sessions(tmp_path):
    (tmp_path / "sessions.jsonl").write_bytes(b'{"seat": "agent3", "session_id": "a"}\n{"seat": "\xc3')
    st = store.FileStore(tmp_path)
    st.add_session("agent3", "a")
    st.add_session("agent3", "b")
    lines = (tmp_path / "sessions.jsonl").read_bytes().splitlines()
    assert len(lines) == 3 and json.loads(lines[2])["session_id"] == "b"


def test_a_later_run_that_resumes_a_session_has_it_among_its_own(tmp_path, pg_dsn):
    first = make(tmp_path / "1", pg_dsn, "r1")
    first.add_session("orchestrator", "a", "/home/.claude/projects/x/a.jsonl")
    later = make(tmp_path / "2", pg_dsn, "r2")
    later.add_session("orchestrator", "a", "/home/.claude/projects/x/a.jsonl")  # claude --resume a
    assert [s["session_id"] for s in later.sessions()] == ["a"]
    assert [s["session_id"] for s in first.sessions()] == ["a"]
