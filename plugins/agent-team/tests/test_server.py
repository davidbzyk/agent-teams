"""server/cmux-orchestra-start-agents: the server's seats and their commands come from the plugin's
lineup (lineups/server.json on lineups/server-roster.json), and the registry the server's orchestrator messages
from is written from it. tmux is a fake that records its calls."""

from __future__ import annotations

import json
import os
import runpy
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
START = PLUGIN / "server" / "cmux-orchestra-start-agents"
ROSTER = json.loads((PLUGIN / "lineups" / "server-roster.json").read_text())
sys.path.insert(0, str(PLUGIN / "scripts"))
import orchestra  # noqa: E402
import store  # noqa: E402
import teamrun  # noqa: E402

# the roster writes {model} and {reasoning}; what starts is each seat with them filled in
FILLED = [orchestra.fill(s) for s in ROSTER["seats"]]
SEATS =["orchestrator", *(f"agent{i}" for i in range(1, len(ROSTER["seats"]) + 1))]

FAKE_TMUX = r"""#!/usr/bin/env python3
import json, os, sys
path = os.environ["FAKE_TMUX_STATE"]
st = json.load(open(path))
argv = sys.argv[1:]
st["calls"].append(argv)
cmd, code = argv[0], 0
if cmd == "has-session":
    code = 0 if argv[2].lstrip("=") in st["sessions"] else 1
elif cmd == "new-session":
    name = argv[argv.index("-s") + 1]
    st["sessions"][name] = {"window": "@%d" % (len(st["sessions"]) + 1), "argv": argv}
    print(st["sessions"][name]["window"])
elif cmd == "show-options":  # a session's @team-run
    print(st["sessions"].get(argv[2].strip("=:"), {}).get("@team-run", ""))
elif cmd == "list-windows":
    pass  # no window of this session is in the asked directory
elif cmd == "new-window":
    print("@99")
elif cmd == "set-option":
    for s in st["sessions"].values():
        if s["window"] == argv[argv.index("-t") + 1]:
            s[argv[-2]] = argv[-1]
elif cmd == "list-panes":
    for i, (name, s) in enumerate(st["sessions"].items()):
        launch = s.get("@orchestra-launch", "")
        print("\t".join([name, "1", "1", "0", "%%%d" % i, s["window"], "$%d" % i, launch]))
json.dump(st, open(path, "w"))
sys.exit(code)
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    fake = tmp_path / "tmux"
    fake.write_text(FAKE_TMUX)
    fake.chmod(0o755)
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"calls": [], "sessions": {}}))
    work = tmp_path / "repo"
    work.mkdir()
    monkeypatch.setenv("FAKE_TMUX_STATE", str(state))
    monkeypatch.setenv("ORCHESTRA_TMUX", f"{sys.executable} {fake}")
    monkeypatch.setenv("ORCHESTRA_REGISTRY", str(tmp_path / "registry" / "agents.json"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    # The server's lineup without its Postgres store: these tests are about the seats, and must never
    # reach the team's real database or state folder
    monkeypatch.setenv("AGENT_TEAM_STATE", str(tmp_path / "agent-team"))
    lineups = tmp_path / "lineups"
    lineups.mkdir()
    lineup = json.loads((PLUGIN / "lineups" / "server.json").read_text())
    lineup.pop("store", None)
    (lineups / "server.json").write_text(json.dumps(lineup))
    (lineups / "server-roster.json").write_text((PLUGIN / "lineups" / "server-roster.json").read_text())
    return {"state": state, "work": work, "registry": tmp_path / "registry" / "agents.json",
            "lineup": lineups / "server.json"}


def start(env, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(START), "--lineup", str(env["lineup"]), *args],
        capture_output=True, text=True, env=os.environ,
    )


def state(env) -> dict:
    return json.loads(env["state"].read_text())


def test_the_seat_names_come_from_the_servers_roster(env):
    r = start(env, "--names")
    assert r.returncode == 0 and r.stdout.split() == SEATS
    assert state(env)["calls"] == []  # asking for the names touches no session


def test_a_dry_run_starts_nothing(env):
    r = start(env, "--dry-run", str(env["work"]))
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert len(lines) == len(SEATS)
    assert lines[1] == (
        f"agent1: would start (new session) in {env['work']}: {FILLED[0]['command']}"
    )
    assert {c[0] for c in state(env)["calls"]} == {"has-session"}
    assert not env["registry"].exists()


def test_a_server_lineups_orchestrator_env_is_set_for_its_orchestrator_alone(env):
    lineup = json.loads(env["lineup"].read_text())
    env["lineup"].write_text(json.dumps(lineup | {"orchestrator_env": {"AGY_CLI_AUTO_COMPACT_OVERRIDE": "800K"}}))
    r = start(env, "--refresh-routing", str(env["work"]))
    assert r.returncode == 0, r.stderr
    sessions = state(env)["sessions"]
    lead = sessions["orchestrator"]["argv"][-1]
    assert f"exec env AGY_CLI_AUTO_COMPACT_OVERRIDE=800K {ROSTER['orchestrator']['cli']} " in lead
    assert not [s for s, v in sessions.items() if s != "orchestrator" and "AGY_CLI" in v["argv"][-1]]


def test_every_seat_starts_with_the_roster_command_and_the_registry_matches(env):
    env["registry"].parent.mkdir()
    env["registry"].write_text(
        json.dumps(
            {
                "run": "11-20-26",
                "agents": {"agent1": {"model": "old", "surface_id": "S1"}, "gone": {}},
            }
        )
    )
    r = start(env, "--refresh-routing", str(env["work"]))
    assert r.returncode == 0, r.stderr
    st = state(env)
    assert list(st["sessions"]) == SEATS
    deepseek = st["sessions"][SEATS[-1]]["argv"]
    assert deepseek[-1] == f"exec {FILLED[-1]['command']}"
    assert deepseek[deepseek.index("-c") + 1] == str(env["work"])
    registry = json.loads(env["registry"].read_text())
    assert registry["run"] == "11-20-26"  # what the Mac viewer wrote is kept
    assert list(registry["agents"]) == ["agent1", *SEATS[:1], *SEATS[2:]]
    one = registry["agents"]["agent1"]
    assert (one["model"], one["command"], one["surface_id"]) == (
        FILLED[0]["model"],
        FILLED[0]["command"],
        "S1",
    )
    lead = registry["agents"]["orchestrator"]
    assert (lead["role"], lead["model"]) == ("orchestrator", ROSTER["orchestrator"]["model"])
    assert all(a["tmux_target"].startswith("%") for a in registry["agents"].values())


def test_a_seat_left_running_keeps_the_model_it_was_launched_with(env):
    st = state(env)
    st["sessions"] = {name: {"window": f"@{i}", "argv": []} for i, name in enumerate(SEATS)}
    # agent2's selected window was launched with model X; the registry says another window's Y
    x = {"cli": "claude", "model": "X", "reasoning": "high", "model_window": "x", "command": "claude --model X"}
    st["sessions"]["agent2"]["@orchestra-launch"] = json.dumps(x)
    env["state"].write_text(json.dumps(st))
    env["registry"].parent.mkdir()
    env["registry"].write_text(
        json.dumps(
            {
                "agents": {
                    "orchestrator": {"model": "claude-fable-5", "command": "old"},
                    "agent2": {"model": "Y", "command": "claude --model Y"},
                }
            }
        )
    )
    r = start(env, "--missing-only", "--refresh-routing", str(env["work"]))
    assert r.returncode == 0, r.stderr
    registry = json.loads(env["registry"].read_text())["agents"]
    lead = registry["orchestrator"]
    assert (lead["model"], lead["command"]) == ("claude-fable-5", "old")  # what really runs
    assert lead["tmux_target"].startswith("%") and lead["role"] == "orchestrator"
    assert (registry["agent2"]["model"], registry["agent2"]["command"]) == ("X", "claude --model X")
    # a running seat with no record takes the lineup's, the best there is to go on
    assert registry["agent1"]["model"] == ROSTER["seats"][0]["model"]


def test_missing_only_leaves_a_running_seat_alone(env):
    st = state(env)
    st["sessions"] = {name: {"window": "@1", "argv": []} for name in SEATS[:-1]}
    env["state"].write_text(json.dumps(st))
    r = start(env, "--missing-only", str(env["work"]))
    assert r.returncode == 0, r.stderr
    started = [c for c in state(env)["calls"] if c[0] == "new-session"]
    assert [c[c.index("-s") + 1] for c in started] == [SEATS[-1]]


@pytest.fixture
def reconnect(env, monkeypatch, tmp_path):
    """Run cmux-orchestra-start-agents here, every seat live in a run whose record has the repo
    folder as its `dir` and $HOME as the default directory: the rosters it writes."""
    lineup = json.loads(env["lineup"].read_text())
    lineup["store"] = "postgresql:///fake"
    env["lineup"].write_text(json.dumps(lineup))
    run = tmp_path / "runs" / "12-05-26"
    run.mkdir(parents=True)
    (run / store.STORE_FILE).write_text("{}")
    st = state(env)
    st["sessions"] = {name: {"window": f"@{i}", "argv": [], "@team-run": str(run)} for i, name in enumerate(SEATS)}
    env["state"].write_text(json.dumps(st))
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))  # the default directory, as the Mac's reconnect uses
    written = []

    class Kept:  # the run's record, which the PR queue reads the repo from
        def roster_data(self):
            return {"dir": str(env["work"])}

        def write_roster(self, data):
            written.append(data)

    monkeypatch.setattr(store, "store_for", lambda r: Kept())
    monkeypatch.setattr(teamrun, "tailnet", lambda: "no tailnet in a test")
    monkeypatch.setattr(orchestra, "start_minder", lambda run: None)

    def start_here(*args):
        monkeypatch.setattr(sys, "argv", [str(START), "--lineup", str(env["lineup"]), *args])
        runpy.run_path(str(START), run_name="__main__")
        return written[-1]

    return start_here


def test_a_reconnect_with_no_directory_keeps_the_runs_repo_folder(env, reconnect):
    assert reconnect("--missing-only", "--refresh-routing")["dir"] == str(env["work"])


def test_a_directory_given_is_the_runs_repo_folder_from_then_on(reconnect, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    assert reconnect("--missing-only", "--refresh-routing", str(other))["dir"] == str(other.resolve())


def test_the_server_launch_takes_where_the_repo_starts_once(reconnect, tmp_path):
    repo = tmp_path / "app"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "commit", "-q", "--allow-empty", "-m", "first"], check=True)  # fmt: skip
    first = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, capture_output=True,
                           text=True).stdout.strip()  # fmt: skip
    kept = tmp_path / "runs" / "12-05-26" / "commits" / "start.json"
    reconnect("--missing-only", "--refresh-routing", str(repo))
    got = json.loads(kept.read_text())
    assert got["checkout"]["sha"] == first and "error" in got["remote"]  # no origin: said, never fatal
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "commit", "-q", "--allow-empty", "-m", "later"], check=True)  # fmt: skip
    reconnect("--missing-only", "--refresh-routing", str(repo))
    assert json.loads(kept.read_text()) == got  # a reconnect keeps the first


@pytest.mark.parametrize("wrapper", [["tmux-orchestra"], ["cmux-orchestra", "--headless"]])
def test_a_launcher_given_no_folder_names_none_so_a_reconnect_keeps_its_repo(tmp_path, wrapper):
    server, bin_, log = tmp_path / "server", tmp_path / "bin", tmp_path / "routed"
    server.mkdir()
    bin_.mkdir()
    (server / wrapper[0]).write_bytes((PLUGIN / "server" / wrapper[0]).read_bytes())
    # the seats' script beside it: records the routing call and stops the launcher there
    (server / START.name).write_text(
        '#!/bin/sh\ncase "$*" in *--refresh-routing*) printf "%s\\n" "$@" > "$LOG"; exit 3 ;; esac\n'
        '[ "$1" = --names ] && echo orchestrator\nexit 0\n'
    )
    for tool in ("flock", "ptyxis", "busctl", "systemctl", "systemd-run", "npx", "tmux"):
        (bin_ / tool).write_text("#!/bin/sh\nexit 0\n")
    for f in [*bin_.iterdir(), *server.iterdir()]:
        f.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "LOG": str(log), "XDG_RUNTIME_DIR": str(tmp_path)}

    def routed(*folder: str) -> list[str]:
        r = subprocess.run([server / wrapper[0], *wrapper[1:], *folder], env=env, capture_output=True, text=True)
        assert r.returncode == 3, r.stderr
        return log.read_text().split()

    assert routed()[-1] == "--refresh-routing"  # the run's repo stays as recorded
    assert routed(str(tmp_path))[-1] == str(tmp_path.resolve())


def second_team(env, **extra) -> None:
    """The env's lineup turned into a second team on the same server."""
    lineup = json.loads(env["lineup"].read_text())
    lineup.update({"lineup": "datasets", "sessions": "ds-", "workspace": "Datasets",
                   "board_port": 8796}, **extra)
    env["lineup"].write_text(json.dumps(lineup))


def test_a_second_team_runs_its_seats_in_prefixed_sessions(env):
    second_team(env)
    assert start(env, "--names").stdout.split() == SEATS  # seats keep their names
    assert (start(env, "--prefix").stdout, start(env, "--workspace").stdout) == ("ds-\n", "Datasets\n")
    r = start(env, "--refresh-routing", str(env["work"]))
    assert r.returncode == 0, r.stderr
    assert list(state(env)["sessions"]) == [f"ds-{s}" for s in SEATS]
    registry = json.loads(env["registry"].read_text())["agents"]
    assert list(registry) == SEATS and all(a["tmux_target"].startswith("%") for a in registry.values())
    assert [a["tmux_session"] for a in registry.values()] == [f"ds-{s}" for s in SEATS]


def test_the_first_team_ignores_the_second_teams_sessions(env):
    st = state(env)
    st["sessions"] = {f"ds-{name}": {"window": "@1", "argv": []} for name in SEATS}
    env["state"].write_text(json.dumps(st))
    r = start(env, "--missing-only", str(env["work"]))
    assert r.returncode == 0, r.stderr
    started = [c[c.index("-s") + 1] for c in state(env)["calls"] if c[0] == "new-session"]
    assert started == SEATS


def test_without_a_prefix_the_sessions_are_the_seat_names(env):
    assert (start(env, "--prefix").stdout, start(env, "--workspace").stdout) == ("\n", "Orchestra\n")


@pytest.mark.parametrize("bad", ["ds team", "-ds", 7, "x" * 17])
def test_a_bad_prefix_is_refused(env, bad):
    second_team(env, sessions=bad)
    r = start(env, "--prefix")
    assert r.returncode == 1 and "`sessions` must be a short name" in r.stderr


def test_a_server_seat_types_board_and_team_by_name(env, reconnect):
    st = state(env)
    del st["sessions"]["agent1"]  # one seat to start in the live run
    env["state"].write_text(json.dumps(st))
    reconnect("--missing-only", "--refresh-routing")
    start_line = state(env)["sessions"]["agent1"]["argv"][-1]
    export = start_line.split("; ", 1)[0]
    r = subprocess.run(["/bin/sh", "-c", f"{export}; command -v board; command -v team"], capture_output=True,
                       text=True, env={"PATH": "/usr/bin:/bin"}, check=True)  # fmt: skip
    assert r.stdout.splitlines() == [str(PLUGIN / "bin" / "board"), str(PLUGIN / "bin" / "team")]


def test_with_your_proxy_set_every_seat_starts_through_it_without_a_store_too(env, monkeypatch):
    settings = env["work"].parent / "proxy.env"
    settings.write_text("LANE_PROXY=http://proxy.example\nLANE_PROXY_KEY=k\n")
    monkeypatch.setenv("AGENT_TEAM_PROXY_ENV", str(settings))
    r = start(env, str(env["work"]))
    assert r.returncode == 0, r.stderr
    proxied = f"env AGENT_TEAM_PROXY_ENV={shlex.quote(str(settings))} {PLUGIN / 'bin' / 'proxied'} "
    assert {s: proxied in v["argv"][-1] for s, v in state(env)["sessions"].items()} == dict.fromkeys(SEATS, True)
