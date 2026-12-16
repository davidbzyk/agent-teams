"""lanes_up.py on this Mac: `cmux local-tmux start <seat>` per seat, which opens one tab per seat
in the lanes workspace, the start line typed into each new session, and a roster that team send
reads over tmux."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "scripts"))
sys.path.insert(0, str(PLUGIN.parent / "agent-team" / "scripts"))
import lanes_up
import team

TEAM_BIN = Path(lanes_up.orchestra.__file__).resolve().parents[1] / "bin"  # the agent-team plugin's

SOCK = "/fake/.cmux/local-tmux/server.sock"

# cmux 0.65: `local-tmux start NAME` from outside a terminal opens a tab attached to NAME next to
# the caller ($CMUX_WORKSPACE_ID), or reuses NAME and its tab when they exist; a new workspace
# comes with one blank tab; closing a tab leaves its session running
FAKE_CMUX = r"""#!{python}
import json, os, sys
from pathlib import Path

path = Path(os.environ["FAKE_STATE"])
st = json.loads(path.read_text()) if path.exists() else {"sessions": [], "workspaces": [], "n": 0}
argv = sys.argv[1:]
sock = os.environ["FAKE_SOCK"]


def ref(kind):
    st["n"] += 1
    return "%s:%d" % (kind, st["n"])


def surfaces():
    return [s for w in st["workspaces"] for s in w["panes"][0]["surfaces"]]


if argv[:2] == ["local-tmux", "start"]:
    name, cwd = argv[2], argv[argv.index("--cwd") + 1]
    assert "CMUX_SURFACE_ID" not in os.environ and "CMUX_PANEL_ID" not in os.environ
    if name in st.get("dead", []):  # a registry row whose session died with a restart
        print("Error: local-tmux session identity changed; refusing to operate on "
              "replacement session: " + name, file=sys.stderr)
        sys.exit(1)
    ws = next(w for w in st["workspaces"] if w["id"] == os.environ["CMUX_WORKSPACE_ID"])
    sess = next((s for s in st["sessions"] if s["name"] == name), None)
    if not sess:
        sess = {"name": name, "cwd": cwd, "typed": "", "entered": False, "surface": None,
                "created": str(1000 + st["n"])}  # tmux's session_created, one per session
        st["sessions"].append(sess)
    if not any(s["id"] == sess["surface"] for s in surfaces()):
        sid = "UUID-" + ref("s")
        ws["panes"][0]["surfaces"].append({"ref": ref("surface"), "id": sid, "title": "Terminal"})
        sess["surface"] = sid
    print("OK session=%s surface=%s mode=local-tmux" % (name, sess["surface"]))
elif argv[:1] == ["rename-tab"]:
    sid = argv[argv.index("--surface") + 1]
    next(s for s in surfaces() if s["id"] == sid)["title"] = argv[-1]
elif argv[:1] == ["close-surface"]:
    r = argv[argv.index("--surface") + 1]
    for w in st["workspaces"]:
        w["panes"][0]["surfaces"] = [s for s in w["panes"][0]["surfaces"] if s["ref"] != r]
elif argv[:2] == ["local-tmux", "close"]:
    st["sessions"] = [s for s in st["sessions"] if s["name"] != argv[2]]
    st.setdefault("closed", []).append(argv[2])
    print("OK closed session=" + argv[2])
elif argv[:3] == ["local-tmux", "list", "--json"]:
    rows = [{"session_name": s["name"], "live": True} for s in st["sessions"]]
    rows += [{"session_name": d, "live": False, "stale": True} for d in st.get("dead", [])]
    rows.append({"session_name": "someone-else", "live": True})
    print(json.dumps({"count": len(rows), "sessions": rows, "socket_path": sock}))
elif argv[:3] == ["local-tmux", "cleanup", "--prune"]:  # removes only dead rows
    st.setdefault("pruned", []).extend(st.pop("dead", []))
    print("Removed %d stale local tmux session(s)" % len(st["pruned"]))
elif argv[:1] == ["tree"]:
    print(json.dumps({"caller": {}, "windows": [{"ref": "window:1", "workspaces": st["workspaces"]}]}))
elif argv[:2] == ["workspace", "create"]:
    if "--layout" in argv:  # the layout's surfaces run their own commands
        lay = json.loads(argv[argv.index("--layout") + 1])
        surf = [{"ref": ref("surface"), "id": "UUID-" + ref("s"), "title": s["name"],
                 "type": s["type"], "command": s.get("command"), "url": s.get("url")}
                for s in lay["pane"]["surfaces"]]
    else:
        surf = [{"ref": ref("surface"), "id": "blank", "title": "Terminal"}]
    st["workspaces"].append({"ref": ref("workspace"), "id": "WS-" + ref("w"),
                             "title": argv[argv.index("--name") + 1],
                             "panes": [{"ref": ref("pane"), "surfaces": surf}]})
    print("OK " + st["workspaces"][-1]["ref"])
elif argv[:3] == ["workspace-action", "--action", "unpin"]:
    r = argv[argv.index("--workspace") + 1]
    for w in st["workspaces"]:
        if w["ref"] == r:
            w["pinned"] = False
elif argv[:1] == ["close-workspace"]:
    r = argv[argv.index("--workspace") + 1]
    if any(w.get("pinned") for w in st["workspaces"] if w["ref"] == r):
        print("Error: protected: Pinned workspaces can't be closed while pinned.", file=sys.stderr)
        sys.exit(1)
    st["workspaces"] = [w for w in st["workspaces"] if w["ref"] != r]
else:
    sys.exit(3)
path.write_text(json.dumps(st))
"""

FAKE_TMUX = r"""#!{python}
import json, os, sys
from pathlib import Path

path = Path(os.environ["FAKE_STATE"])
st = json.loads(path.read_text())
argv = sys.argv[1:]
assert argv[:2] == ["-S", os.environ["FAKE_SOCK"]], argv
if argv[2] == "display-message":
    name = argv[argv.index("-t") + 1].strip("=:")
    print(next(s for s in st["sessions"] if s["name"] == name).get("created", "100"))
    sys.exit(0)
assert argv[2:4] == ["send-keys", "-t"], argv
s = next(s for s in st["sessions"] if s["name"] == argv[4])
if argv[5:7] == ["-l", "--"]:
    s["typed"] += argv[7]
else:
    s["entered"] = argv[5] == "Enter"
path.write_text(json.dumps(st))
"""

# ssh to mac1, where the fake cmux plays mac1's cmux: `-G` prints the resolved config, anything
# else runs the remote command here
FAKE_SSH = r"""#!{python}
import os, subprocess, sys
argv = sys.argv[1:]
if argv[0] == "-G":
    print("user me\nhostname " + os.environ["FAKE_SSH_HOSTNAME"] + "\nport 22")
    sys.exit(0)
while argv and argv[0].startswith("-"):
    argv = argv[2:] if argv[0] == "-o" else argv[1:]
assert argv[0] == "mac1", argv
sys.exit(subprocess.run(argv[1:]).returncode)
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, src in (("cmux", FAKE_CMUX), ("tmux", FAKE_TMUX), ("ssh", FAKE_SSH)):
        (bindir / name).write_text(src.replace("{python}", sys.executable))
    for cli in ("claude", "codex", "agy", "cursor-agent", "pi"):
        (bindir / cli).write_text("#!/bin/sh\nexit 0\n")
    for p in bindir.iterdir():
        p.chmod(p.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    monkeypatch.setenv("LANES_CMUX", str(bindir / "cmux"))
    monkeypatch.setenv("LANES_TMUX", str(bindir / "tmux"))
    monkeypatch.setenv("LANES_HOST", "MacBookPro")
    monkeypatch.setenv("ORCHESTRA_WATCH", "0")  # no background watcher in tests
    monkeypatch.setenv("BOARD_LIVE", "0")
    monkeypatch.setenv(
        "CMUX_SURFACE_ID", "the-callers-tab"
    )  # the start calls must drop it
    monkeypatch.setenv("CMUX_SOCKET_PATH", "/fake/cmux.sock")  # a terminal inside cmux
    monkeypatch.setenv("FAKE_STATE", str(tmp_path / "state.json"))
    monkeypatch.setenv("FAKE_SOCK", SOCK)
    monkeypatch.setenv("LANES_PAUSE", "0")
    monkeypatch.setenv("LANES_TAILSCALE", str(bindir / "no-tailscale"))  # no tailnet
    work = tmp_path / "work"
    work.mkdir()
    env = {"tmp": tmp_path, "work": work, "runs": tmp_path / "runs", "store": None}
    read = lanes_up.orchestra.lineup_options  # on files, unless the test sets a store
    monkeypatch.setattr(
        lanes_up.orchestra, "lineup_options", lambda *a: {**read(*a), "store": env["store"]}
    )
    return env


@pytest.fixture
def on_pg(pg_dsn, pg_psql, env, monkeypatch):
    """The lanes' lineup with a Postgres store."""
    monkeypatch.setenv("AGENT_TEAM_PSQL", pg_psql)
    monkeypatch.setattr(lanes_up.orchestra.teamrun, "STATE", env["tmp"] / "state")
    env["store"] = pg_dsn
    return env


def up(env, *extra: str) -> int:
    return lanes_up.main(
        ["--dir", str(env["work"]), "--runs-root", str(env["runs"]), *extra]
    )


def state(env) -> dict:
    return json.loads((env["tmp"] / "state.json").read_text())


def save(env, st: dict) -> None:
    (env["tmp"] / "state.json").write_text(json.dumps(st))


def sessions(env) -> dict[str, dict]:
    return {s["name"]: s for s in state(env)["sessions"]}


def pin_all(env) -> None:
    """The user pins the open workspaces in cmux, which will not close a pinned one."""
    st = state(env)
    save(env, {**st, "workspaces": [{**w, "pinned": True} for w in st["workspaces"]]})


def tabs(env, title: str = "Issue Lanes") -> list[str]:
    (ws,) = [w for w in state(env)["workspaces"] if w["title"] == title]
    return [s["title"] for s in ws["panes"][0]["surfaces"]]


SEATS = ["orchestrator", *(f"lane{n}" for n in range(1, 11)), "watch"]
ALL = [*SEATS, "board"]


def test_one_tab_per_seat_named_after_it_and_no_blank_tab(env, capsys):
    assert up(env) == 0
    assert (
        "workspace 'Issue Lanes': started 13, 0 were running" in capsys.readouterr().out
    )
    assert tabs(env) == ALL


def test_a_lanes_launch_makes_its_teams_folder_of_saved_runs(env):
    assert up(env) == 0
    saved = Path(os.environ["AGENT_TEAM_SAVED"]) / "lanes"
    assert saved.is_dir() and not any(saved.iterdir())
    assert stat.S_IMODE(saved.stat().st_mode) == 0o700


def test_every_lineup_started_here_keeps_its_record_in_postgres():
    for lineup in (lanes_up.LINEUP, TRIAGE):
        assert json.loads(lineup.read_text())["store"] == "postgresql:///agent_team"


def test_a_run_with_a_store_keeps_its_record_in_postgres(on_pg, capsys):
    assert up(on_pg) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    st = lanes_up.store.store_for(run)
    assert (st.pg, st.team, st.run_id) == (True, "lanes", run.name)
    assert list(st.roster_data()["agents"]) == SEATS
    assert st.roster_data()["tmux_socket"] == SOCK
    assert (run / "brief.md").exists()
    assert not (run / "agents.json").exists() and not (run / "board.html").exists()
    assert up(on_pg) == 0  # again: the same run
    assert Path(capsys.readouterr().out.splitlines()[0]) == run
    assert up(on_pg, "--fresh") == 0  # a new one
    newest = Path(capsys.readouterr().out.splitlines()[0])
    assert newest != run
    before = state(on_pg)
    elsewhere = ("--runs-root", str(on_pg["tmp"] / "elsewhere"))
    assert up(on_pg, *elsewhere) == 2  # its seats run on another run, which keeps them
    assert "--fresh" in capsys.readouterr().err and state(on_pg) == before
    assert lanes_up.store.store_for(newest).roster_data()["agents"]
    assert up(on_pg, *elsewhere, "--fresh") == 0  # another root, its own run
    assert Path(capsys.readouterr().out.splitlines()[0]).parent == on_pg["tmp"] / "elsewhere"


def test_it_does_not_take_seats_running_on_a_run_that_kept_them(on_pg, capsys):
    other = on_pg["tmp"] / "other"
    assert up(on_pg) == 0
    first = Path(capsys.readouterr().out.splitlines()[0])
    assert up(on_pg, "--runs-root", str(other), "--fresh") == 0  # restarts every seat on another run
    capsys.readouterr()
    before = state(on_pg)
    assert up(on_pg) == 2  # this root's newest run exists, but did not start these seats
    assert "--fresh" in capsys.readouterr().err and state(on_pg) == before
    assert up(on_pg, "--run", first.name) == 2
    capsys.readouterr()
    assert up(on_pg, "--runs-root", str(other)) == 0  # the run that started them goes on


def test_seats_whose_roster_write_failed_are_recorded_by_the_next_start(on_pg, capsys, monkeypatch):
    write = lanes_up.orchestra.write_roster

    def down(*args, **kwargs):
        raise OSError("the store is down")

    monkeypatch.setattr(lanes_up.orchestra, "write_roster", down)
    with pytest.raises(OSError):
        up(on_pg)  # the seats started, and their roster was not written
    monkeypatch.setattr(lanes_up.orchestra, "write_roster", write)
    run = max(on_pg["runs"].iterdir(), key=lambda d: d.stat().st_mtime)
    capsys.readouterr()
    assert up(on_pg, "--run", run.name) == 0  # no run records them, so they are this one's
    assert "started 0" in capsys.readouterr().out
    assert set(lanes_up.orchestra.roster_agents(run)) == set(SEATS) and set(sessions(on_pg)) == set(ALL)


def test_seats_start_again_on_their_run_when_only_its_board_is_left(on_pg, capsys):
    assert up(on_pg) == 0
    first = Path(capsys.readouterr().out.splitlines()[0])
    st = state(on_pg)
    st["sessions"] = [s for s in st["sessions"] if s["name"] == "board"]  # the roster records no board
    save(on_pg, st)
    assert up(on_pg) == 0
    assert Path(capsys.readouterr().out.splitlines()[0]) == first
    assert set(sessions(on_pg)) == {*ALL, "board"}


def test_its_seats_started_by_hand_are_on_record_there_too(on_pg, capsys):
    hand_started(on_pg, ALL)
    assert up(on_pg, "--roster") == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    assert list(lanes_up.store.store_for(run).roster_data()["agents"]) == SEATS


def test_two_teams_share_a_database(on_pg, capsys):
    triage_env(on_pg)
    runs = []
    for extra in ([], ["--lineup", str(TRIAGE), "--runs-root", str(on_pg["tmp"] / "other")]):
        assert up(on_pg, *extra) == 0
        runs.append(Path(capsys.readouterr().out.splitlines()[0]))
    assert [lanes_up.store.store_for(r).team for r in runs] == ["lanes", "alert-triage"]
    assert runs[0].name != runs[1].name  # a run's name is its key in the database


def test_it_serves_the_live_board(on_pg, capsys, monkeypatch):
    assert up(on_pg) == 0  # without a tailnet, to this Mac
    assert "board page: http://127.0.0.1:8799/\n" in capsys.readouterr().out
    assert "--bind 127.0.0.1 --port 8799 " in sessions(on_pg)["board"]["typed"]
    tailnet(on_pg, monkeypatch, "8799")
    assert up(on_pg, "--fresh") == 0
    out = capsys.readouterr().out
    assert "board page from any Mac on the tailnet: http://127.0.0.1:8799/\n" in out
    typed = sessions(on_pg)["board"]["typed"]
    assert "http.server" not in typed
    assert f"BOARD_TAILSCALE={on_pg['tmp'] / 'bin' / 'tailscale-fake'} " in typed
    assert f"board_server.py --run {out.splitlines()[0]} " in typed


def test_a_run_on_files_is_not_taken_up_by_a_lineup_with_a_store(on_pg, capsys):
    (on_pg["runs"] / "old").mkdir(parents=True)
    (on_pg["runs"] / "old" / "agents.json").write_text(json.dumps({"lanes_workspace": "Issue Lanes"}))
    for named in (["--run", "old"], [], ["--roster"]):  # its seats still write there
        assert up(on_pg, *named) == 2
        assert "old keeps its record in files" in capsys.readouterr().err


def test_a_database_that_does_not_answer_starts_nothing(on_pg, capsys):
    on_pg["store"] = "postgresql:///agent_team"  # the tests' guard: no server there
    assert up(on_pg) == 2
    assert "setup-db" in capsys.readouterr().err
    assert not (on_pg["tmp"] / "state.json").exists() or not state(on_pg)["sessions"]


def test_fresh_ends_no_seat_when_the_database_will_not_take_the_run(on_pg, capsys):
    assert up(on_pg, "--run", "first") == 0
    before = state(on_pg)
    (on_pg["runs"] / "first").rename(on_pg["tmp"] / "moved")  # its row stays
    assert up(on_pg, "--fresh", "--run", "first") == 2
    assert "already in the database" in capsys.readouterr().err
    on_pg["store"] = "postgresql:///agent_team"  # and one that doesn't answer
    assert up(on_pg, "--fresh") == 2
    (on_pg["tmp"] / "moved").rename(on_pg["runs"] / "first")
    assert up(on_pg, "--fresh", "--run", "first") == 2  # its own run, which needs it too
    assert state(on_pg) == before


def test_fresh_ends_no_seat_when_the_database_reads_but_will_not_write(on_pg, capsys, monkeypatch):
    assert up(on_pg) == 0
    before = state(on_pg)

    def refused(*_a, **_k):
        raise lanes_up.store.pg.PgError("permission denied for table runs")

    monkeypatch.setattr(lanes_up.store, "new_run", refused)
    assert up(on_pg, "--fresh") == 2
    assert "permission denied" in capsys.readouterr().err
    assert state(on_pg) == before


def test_the_start_line_is_typed_into_each_new_session(env, capsys):
    assert up(env) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    assert run.parent == env["runs"] and run.name.endswith("-macbookpro")
    got = sessions(env)
    assert list(got) == ALL
    for tab in SEATS:
        s = got[tab]
        assert s["cwd"] == str(env["work"]) and s["entered"]
        assert s["typed"].startswith(f"export TEAM_SEAT={tab} TEAM_RUN={run} PATH={shlex.quote(str(TEAM_BIN))}:\"$PATH\"; ")
    export = got["lane1"]["typed"].split("; ", 1)[0]  # a lane types `board` and `team` by name
    r = subprocess.run(["/bin/sh", "-c", f"{export}; command -v board; command -v team"], capture_output=True,
                       text=True, env={"PATH": "/usr/bin:/bin"}, check=True)  # fmt: skip
    assert r.stdout.splitlines() == [str(TEAM_BIN / "board"), str(TEAM_BIN / "team")]
    assert "board.py" in got["board"]["typed"]
    assert (run / "brief.md").read_text().startswith(f"# Lane brief, run {run.name}")


def test_the_roster_lets_t_send_reach_each_seat_by_its_session(env, capsys):
    assert up(env) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    roster = json.loads((run / "agents.json").read_text())
    assert (roster["transport"], roster["tmux_socket"]) == ("tmux", SOCK)
    assert roster["agents"]["lane9"]["tmux_target"] == "lane9"
    term = team.terminal(team.parse_roster(roster))
    assert isinstance(term, team.Tmux) and term.base[-2:] == ["-S", SOCK]


def test_running_it_again_with_the_tabs_open_changes_nothing(env, capsys):
    assert up(env) == 0
    first = capsys.readouterr().out.splitlines()[0]
    assert up(env) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == first  # the same run folder
    assert "started 0, 13 were running" in out
    assert tabs(env) == ALL  # no tab doubled


def test_after_the_tabs_close_a_rerun_reopens_them_and_types_only_new_seats(
    env, capsys
):
    assert up(env) == 0
    capsys.readouterr()
    st = state(env)
    st["workspaces"] = []  # the user closed the workspace: the sessions keep running
    st["sessions"] = [s for s in st["sessions"] if s["name"] != "lane4"]
    next(s for s in st["sessions"] if s["name"] == "lane1")["typed"] = "already running"
    save(env, st)
    assert up(env) == 0
    assert "started 1, 12 were running" in capsys.readouterr().out
    assert tabs(env) == ALL
    assert sessions(env)["lane4"]["typed"].startswith("export TEAM_SEAT=lane4 ")
    assert sessions(env)["lane1"]["typed"] == "already running"


def test_fresh_closes_the_seats_and_starts_the_lineup_in_a_new_run(env, capsys):
    assert up(env) == 0
    first = capsys.readouterr().out.splitlines()[0]
    pin_all(env)
    assert up(env, "--fresh") == 0
    second = capsys.readouterr().out.splitlines()[0]
    assert second != first and Path(first).exists()  # the old run folder is kept
    got = sessions(env)
    assert len(got) == 13 and f"TEAM_RUN={second}" in got["lane1"]["typed"]
    assert sorted(state(env)["closed"]) == sorted(ALL)  # never someone else's session
    assert tabs(env) == ALL


def test_a_dry_run_opens_nothing(env, capsys):
    assert up(env, "--dry-run") == 0
    out = capsys.readouterr().out
    assert (
        "local-tmux start lane1 --cwd" in out and "then types: export TEAM_SEAT" in out
    )
    assert state(env)["workspaces"] == [] and not env["runs"].exists()


def test_outside_a_cmux_terminal_it_starts_nothing(env, capsys, monkeypatch):
    assert up(env) == 0
    capsys.readouterr()
    before = state(env)
    monkeypatch.delenv("CMUX_SOCKET_PATH")  # an ssh shell, say
    assert up(env, "--fresh") == 2
    assert "inside this Mac's cmux" in capsys.readouterr().err
    assert state(env) == before  # not even --fresh closed a seat
    assert up(env, "--dry-run") == 0  # a dry run still works anywhere


def test_the_workspace_title_can_be_set(env, capsys):
    assert up(env, "--workspace", "Lanes") == 0
    assert tabs(env, "Lanes") == ALL


def hand_started(env, names: list[str]) -> None:
    """Seats the user started by hand: local-tmux sessions named after them, no tab of ours."""
    rows = [{"name": t, "cwd": "~", "typed": "", "entered": True} for t in names]
    save(env, {"sessions": rows, "workspaces": [], "n": 0})


def tailnet(env, monkeypatch, port: str = "9") -> None:
    fake = env["tmp"] / "bin" / "tailscale-fake"
    me = {"Self": {"TailscaleIPs": ["127.0.0.1", "fd7a::1"], "DNSName": ""}}
    fake.write_text(f"#!/bin/sh\necho '{json.dumps(me)}'\n")
    fake.chmod(0o755)
    monkeypatch.setenv("LANES_TAILSCALE", str(fake))
    monkeypatch.setenv("LANES_BOARD_PORT", port)  # nothing listens there


def test_roster_writes_the_team_for_seats_started_by_hand_and_touches_none(
    env, capsys, monkeypatch
):
    monkeypatch.delenv("CMUX_SOCKET_PATH")  # it starts nothing, so it runs anywhere
    hand_started(env, ALL[:-2])  # watch and board not started
    assert up(env, "--roster") == 0
    out = capsys.readouterr().out.splitlines()
    run = Path(out[0])
    assert out[1] == "roster: " + " ".join(ALL[:-2])
    assert out[2] == "not running, so not in the roster: watch board"
    roster = json.loads((run / "agents.json").read_text())
    assert list(roster["agents"]) == SEATS[:-1]
    assert (roster["transport"], roster["tmux_socket"]) == ("tmux", SOCK)
    assert roster["agents"]["lane9"]["tmux_target"] == "lane9"
    assert (run / "brief.md").exists() and (run / "board.md").exists()
    assert all(not s["typed"] for s in sessions(env).values())  # nothing typed
    assert state(env)["workspaces"] == [] and "closed" not in state(env)


def test_roster_says_so_when_no_seat_is_running(env, capsys):
    assert up(env, "--roster") == 2
    assert "no seat of this lineup is running here" in capsys.readouterr().err


def test_roster_cannot_be_fresh(env, capsys):
    hand_started(env, ALL)
    assert up(env, "--roster", "--fresh") == 2
    assert "can't be --fresh" in capsys.readouterr().err
    assert len(sessions(env)) == len(ALL)  # nothing closed


def test_roster_gives_the_board_line_when_the_board_page_is_not_served(
    env, capsys, monkeypatch
):
    tailnet(env, monkeypatch)
    hand_started(env, ALL)
    assert up(env, "--roster") == 0
    out = capsys.readouterr().out
    assert "the board page isn't served yet" in out
    assert "-m http.server 9 --bind 127.0.0.1 --directory" in out


def test_the_board_session_serves_the_board_page_on_the_tailnet(
    env, capsys, monkeypatch
):
    tailnet(env, monkeypatch, "8799")
    assert up(env) == 0
    out = capsys.readouterr().out
    run = Path(out.splitlines()[0])
    typed = sessions(env)["board"]["typed"]
    assert f"-m http.server 8799 --bind 127.0.0.1 --directory {run}" in typed
    assert "board.py" in typed  # and it still shows the board
    assert (
        "board page from any Mac on the tailnet: http://127.0.0.1:8799/board.html"
        in out
    )


def test_without_tailscale_the_board_only_shows(env, capsys):
    assert up(env) == 0
    capsys.readouterr()
    typed = sessions(env)["board"]["typed"]
    assert "http.server" not in typed and "board.py" in typed


def test_roster_replaces_an_old_roster_that_names_other_sessions_and_models(
    env, capsys
):
    hand_started(env, ALL)
    old = env["runs"] / "11-18-26-studio-e"
    old.mkdir(parents=True)
    stale = {
        "run": old.name,
        "transport": "tmux",
        "tmux_socket": SOCK,
        "lanes_workspace": "Issue Lanes",
        "agents": {
            t: {"tmux_target": f"lanes-{t}", "model": "deepseek-v4-pro"} for t in SEATS
        },
    }
    (old / "agents.json").write_text(json.dumps(stale))
    assert up(env, "--roster", "--run", old.name) == 0
    out = capsys.readouterr().out
    assert "roster changed: the old one is kept as" in out
    roster = json.loads((old / "agents.json").read_text())
    assert {a["tmux_target"] for a in roster["agents"].values()} == set(SEATS)
    assert roster["agents"]["lane10"]["model"] == "deepseek-flash"
    assert all(not s["typed"] for s in sessions(env).values())  # still touches no seat


def test_roster_keeps_the_model_a_running_seat_was_started_with(env, capsys):
    assert up(env) == 0
    run = Path(capsys.readouterr().out.splitlines()[0])
    path = run / "agents.json"
    recorded = json.loads(path.read_text())
    was = {
        "model": "gpt-6.2-sol",
        "command": "codex --model gpt-6.2-sol",
        "cli": "codex",
    }
    recorded["agents"]["lane3"] |= was  # lane3 was started before the lineup changed
    path.write_text(json.dumps(recorded))
    assert up(env, "--roster") == 0
    out = capsys.readouterr().out
    assert (
        "kept the model each was started with: lane3 (gpt-6.2-sol, the lineup has"
        in out
    )
    after = json.loads(path.read_text())["agents"]
    assert {k: after["lane3"][k] for k in was} == was
    assert (
        after["lane4"] == recorded["agents"]["lane4"]
    )  # an unchanged seat is as it was
    # lane3 is closed and started again: a new session, so it takes the lineup's model
    st = state(env)
    next(s for s in st["sessions"] if s["name"] == "lane3")["created"] = "200"
    save(env, st)
    assert up(env, "--roster") == 0
    assert "kept the model" not in capsys.readouterr().out
    assert json.loads(path.read_text())["agents"]["lane3"]["model"] != "gpt-6.2-sol"


TRIAGE = (
    Path(lanes_up.__file__).resolve().parents[2]
    / "agent-team"
    / "lineups"
    / "alert-triage.json"
)
TRIAGE_SEATS = [
    "orchestrator",
    "opus",
    "sonnet",
    "haiku",
    "astra",
    "terra",
    "luna",
    "deepseek",
    "grok",
]


def triage_env(env):
    for cli in ("cursor-agent",):
        exe = env["tmp"] / "bin" / cli
        exe.write_text("#!/bin/sh\nexit 0\n")
        exe.chmod(0o755)


def test_alert_triage_runs_beside_another_team_on_the_same_mac(env, capsys):
    triage_env(env)
    assert up(env) == 0  # the lanes: sessions orchestrator, lane1, ..., board
    capsys.readouterr()
    assert up(env, "--lineup", str(TRIAGE)) == 0
    out = capsys.readouterr().out
    assert "workspace 'Alert Triage': started 10, 0 were running" in out
    run = Path(out.splitlines()[0])
    assert tabs(env, "Alert Triage") == [
        *TRIAGE_SEATS,
        "board",
    ]  # tabs keep the plain names
    got = sessions(env)
    for seat in TRIAGE_SEATS:
        assert got[f"triage-{seat}"]["typed"].startswith(
            f"export TEAM_SEAT={seat} TEAM_RUN={run} PATH={shlex.quote(str(TEAM_BIN))}:\"$PATH\"; "
        )
    assert "http.server" not in got["triage-board"]["typed"]  # no tailnet in tests
    assert (
        str(run) not in got["orchestrator"]["typed"]
    )  # the lanes' own seats are untouched
    roster = json.loads((run / "agents.json").read_text())
    assert roster["agents"]["grok"]["tmux_target"] == "triage-grok"
    assert (
        (run / "brief.md")
        .read_text()
        .startswith(f"# Alert Triage brief, run {run.name}")
    )
    assert roster["agents"]["terra"]["reasoning"] == "high"
    assert tabs(env) == ALL
    assert up(env, "--lineup", str(TRIAGE)) == 0  # again: nothing new
    assert "started 0, 10 were running" in capsys.readouterr().out


def test_alert_triage_serves_its_board_on_its_own_port(env, capsys, monkeypatch):
    triage_env(env)
    tailnet(env, monkeypatch)
    monkeypatch.delenv("LANES_BOARD_PORT")
    assert up(env, "--lineup", str(TRIAGE)) == 0
    assert "http.server 8798 " in sessions(env)["triage-board"]["typed"]
    monkeypatch.setitem(lanes_up.PORT, "lineup", 0)


def triage_before_the_rename(env, capsys) -> Path:
    """Alert triage started on its lineup from before its codex seat was renamed: its run."""
    triage_env(env)
    old = json.loads(TRIAGE.read_text())
    old["agents"] = {
        ("sol" if k == "astra" else k): (v | {"model": "gpt-6.2-sol"} if k == "astra" else v)
        for k, v in old["agents"].items()
    }
    old["rungs"] = {r: ["sol" if t == "astra" else t for t in ts] for r, ts in old["rungs"].items()}
    old["templates"] = str((TRIAGE.parent / old["templates"]).resolve())
    was = env["tmp"] / "triage-old.json"
    was.write_text(json.dumps(old))
    assert up(env, "--lineup", str(was)) == 0
    return Path(capsys.readouterr().out.splitlines()[0])


def test_a_running_seat_the_lineup_renamed_is_refused_not_left_outside_the_roster(env, capsys):
    triage_before_the_rename(env, capsys)
    assert up(env, "--lineup", str(TRIAGE)) == 2
    assert "sol runs 'gpt-6.2-sol (high)', the lineup no longer has it" in capsys.readouterr().err
    got = sessions(env)
    assert "triage-sol" in got  # left running: closing it is the person's call
    assert "triage-astra" not in got  # and nothing started beside it


def test_fresh_ends_a_recorded_seat_the_lineup_no_longer_lists(env, capsys):
    run = triage_before_the_rename(env, capsys)
    fresh = ("--lineup", str(TRIAGE), "--fresh", "--run", run.name)
    assert up(env, *fresh, "--dry-run") == 0  # the restart plan, not a refusal
    assert "triage-sol" in sessions(env) and "triage-astra" not in sessions(env)
    capsys.readouterr()
    assert up(env, *fresh) == 0
    got = sessions(env)
    assert "triage-sol" not in got and "triage-astra" in got


def test_a_bad_sessions_prefix_is_refused(env, capsys):
    triage_env(env)
    bad = env["tmp"] / "bad.json"
    bad.write_text(
        json.dumps({**json.loads(TRIAGE.read_text()), "sessions": "has space"})
    )
    assert up(env, "--lineup", str(bad)) == 2
    assert "`sessions` must be a short name" in capsys.readouterr().err


def test_agent_team_is_found_in_a_plugin_install(tmp_path):
    # Claude Code installs each plugin at <cache>/<marketplace>/<plugin>/<version>; the newest
    # agent-team beside issue-lanes is the one the lanes run on.
    mkt = tmp_path / "cache" / "agent-teams"
    here = mkt / "issue-lanes" / "0.3.0" / "scripts"
    here.mkdir(parents=True)
    shutil.copy(lanes_up.__file__, here / "lanes_up.py")
    real = PLUGIN.parent / "agent-team" / "scripts"
    for version, age in (("0.7.0", 1000), ("0.8.0", 0)):
        d = mkt / "agent-team" / version
        d.mkdir(parents=True)
        (d / "scripts").symlink_to(real, target_is_directory=True)
        os.utime(d, (time.time() - age, time.time() - age))
    env = {k: v for k, v in os.environ.items() if k != "AGENT_TEAM_DIR"}
    got = subprocess.run(
        [sys.executable, str(here / "lanes_up.py"), "--agent-team"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert got.returncode == 0 and got.stdout == f"{mkt / 'agent-team' / '0.8.0'}\n"
    env["AGENT_TEAM_DIR"] = str(PLUGIN.parent / "agent-team")
    got = subprocess.run(
        [sys.executable, str(here / "lanes_up.py"), "--agent-team"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert got.stdout == f"{(PLUGIN.parent / 'agent-team').resolve()}\n"


@pytest.fixture
def mac1(env, monkeypatch):
    """This Mac views mac1, whose seats are the fake cmux's sessions; the board page is not
    served (nothing listens on port 9)."""
    bindir = env["tmp"] / "bin"
    monkeypatch.setenv("LANES_SSH", str(bindir / "ssh"))
    monkeypatch.setenv("LANES_REMOTE_CMUX", str(bindir / "cmux"))
    monkeypatch.setenv("FAKE_SSH_HOSTNAME", "127.0.0.1")
    monkeypatch.setenv("LANES_BOARD_PORT", "9")
    return env


def view(*extra: str) -> int:
    return lanes_up.main(["--view-from", "mac1", *extra])


def view_tabs(env, title: str = "Issue Lanes (mac1)") -> dict[str, dict]:
    (ws,) = [w for w in state(env)["workspaces"] if w["title"] == title]
    return {s["title"]: s for s in ws["panes"][0]["surfaces"]}


def test_view_from_opens_a_tab_per_seat_attached_over_ssh_and_touches_none(
    mac1, capsys
):
    hand_started(mac1, ALL)
    assert view() == 0
    assert (
        "opened 'Issue Lanes (mac1)': a tab per seat running on mac1"
        in capsys.readouterr().out
    )
    got = view_tabs(mac1)
    assert list(got) == ALL
    ssh, cmux = str(mac1["tmp"] / "bin" / "ssh"), str(mac1["tmp"] / "bin" / "cmux")
    assert got["lane9"]["command"] == (
        f"{ssh} -t mac1 '{cmux} local-tmux attach lane9 --headless'"
    )
    assert got["orchestrator"]["type"] == "terminal"
    assert got["board"]["type"] == "terminal"  # no board page, so it attaches too
    assert all(not s["typed"] for s in sessions(mac1).values())  # nothing typed
    assert "closed" not in state(mac1) and len(sessions(mac1)) == len(ALL)


def test_view_from_attaches_a_prefixed_lineups_sessions_under_plain_tab_names(mac1):
    hand_started(mac1, [f"triage-{t}" for t in [*TRIAGE_SEATS, "board"]])
    assert view("--lineup", str(TRIAGE)) == 0
    got = view_tabs(mac1, "Alert Triage (mac1)")
    assert list(got) == [*TRIAGE_SEATS, "board"]  # each tab keeps the seat's name
    assert got["grok"]["command"].endswith(
        "local-tmux attach triage-grok --headless'"
    )


def test_view_from_again_replaces_the_view_instead_of_doubling_it(mac1, capsys):
    hand_started(mac1, ALL)
    assert view() == 0
    pin_all(mac1)
    assert view() == 0
    assert "replaced 'Issue Lanes (mac1)'" in capsys.readouterr().out
    assert [w["title"] for w in state(mac1)["workspaces"]] == ["Issue Lanes (mac1)"]
    assert list(view_tabs(mac1)) == ALL
    assert "closed" not in state(mac1)  # replacing the view ends no seat


def test_view_from_leaves_lanes_running_on_this_mac_alone(mac1, capsys):
    """This Mac runs its own lanes (workspace `Issue Lanes`) and views mac1's: the view gets
    its own workspace, and a rerun replaces only the view."""
    assert up(mac1) == 0
    local = tabs(mac1)
    assert view() == 0
    assert view() == 0
    assert tabs(mac1) == local  # the local lanes' workspace is untouched
    assert [w["title"] for w in state(mac1)["workspaces"]] == [
        "Issue Lanes",
        "Issue Lanes (mac1)",
    ]
    assert "closed" not in state(mac1)


def test_view_from_opens_the_running_seats_and_names_the_missing_ones(mac1, capsys):
    hand_started(mac1, [t for t in ALL if t != "lane10"])
    assert view() == 1
    assert "not running on mac1: lane10" in capsys.readouterr().err
    assert "lane10" not in view_tabs(mac1)


def test_view_from_says_so_when_nothing_runs_there(mac1, capsys):
    assert view() == 2
    assert "no seat of this lineup is running on mac1" in capsys.readouterr().err


def test_view_from_shows_the_board_page_when_mac1_serves_it(mac1, monkeypatch):
    import functools
    import http.server
    import threading

    (mac1["tmp"] / "board.html").write_text("<h1>board</h1>")
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=str(mac1["tmp"])
    )
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("LANES_BOARD_PORT", str(srv.server_address[1]))
    hand_started(mac1, ALL)
    try:
        assert view() == 0
    finally:
        srv.shutdown()
    board = view_tabs(mac1)["board"]
    assert board["type"] == "browser"
    assert board["url"] == f"http://127.0.0.1:{srv.server_address[1]}/board.html"


def test_view_from_cannot_be_fresh_or_roster(mac1, capsys):
    hand_started(mac1, ALL)
    for flag in ("--fresh", "--roster"):
        assert view(flag) == 2
        assert "--view-from only attaches" in capsys.readouterr().err
    assert len(sessions(mac1)) == len(ALL) and state(mac1)["workspaces"] == []


def after_a_restart(env, dead: list[str], live: list[str] = ()) -> None:
    """The Mac restarted: each seat's registry row outlived its session (cmux lists it as not
    live and refuses to start that name again until the row is pruned)."""
    rows = [
        {"name": t, "cwd": "~", "typed": "", "entered": True, "surface": None}
        for t in live
    ]
    save(env, {"sessions": rows, "workspaces": [], "n": 0, "dead": dead})


def test_after_a_restart_the_dead_rows_are_pruned_and_every_seat_starts(env, capsys):
    after_a_restart(env, ALL)
    assert up(env) == 0
    assert "removed dead sessions left from before a restart" in capsys.readouterr().err
    assert state(env)["pruned"] == ALL and "dead" not in state(env)
    got = sessions(env)
    assert set(got) == set(ALL)
    assert all(got[t]["typed"] for t in ALL)  # each seat got its start line
    assert tabs(env) == ALL


def test_a_dead_row_is_not_a_running_seat_and_a_live_one_is_kept(env, capsys):
    after_a_restart(env, ["lane5"], live=["lane3"])
    assert up(env) == 0
    out = capsys.readouterr().out
    assert "started 12, 1 were running" in out
    assert sessions(env)["lane3"]["typed"] == ""  # the running seat is not typed into
    assert sessions(env)["lane5"]["typed"]  # the dead one starts again
    assert "closed" not in state(env)  # pruning closes no live session


def test_a_dry_run_says_it_would_prune_and_prunes_nothing(env, capsys):
    after_a_restart(env, ["orchestrator", "lane1"])
    assert up(env, "--dry-run") == 0
    assert "first removes dead sessions: lane1, orchestrator" in capsys.readouterr().out
    assert state(env)["dead"] == ["orchestrator", "lane1"] and "pruned" not in state(
        env
    )


def test_nothing_is_pruned_when_no_seat_is_dead(env):
    assert up(env) == 0
    assert "pruned" not in state(env)


def test_lanes_whose_team_ended_start_a_new_run(tmp_path):
    run = tmp_path / "12-11-26-mac"
    run.mkdir()
    (run / "agents.json").write_text(json.dumps({"transport": "tmux", "lanes_workspace": "Issue Lanes", "agents": {}}))
    opts = {"store": None, "team": "lanes"}
    assert lanes_up.pick_run(tmp_path, None, "Issue Lanes", "mac", opts) == run
    (run / "ended").touch()  # `team done` closed it
    assert lanes_up.pick_run(tmp_path, None, "Issue Lanes", "mac", opts) != run
