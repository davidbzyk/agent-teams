"""server/cmux-server-orchestra, the Mac side of the Linux server team (launch/server-from-mac)."""

import importlib.machinery
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "server/cmux-server-orchestra"


def load(monkeypatch, lineup=None, fake=True):
    if lineup is None:
        monkeypatch.delenv("AGENT_TEAM_SERVER_LINEUP", raising=False)
    else:
        monkeypatch.setenv("AGENT_TEAM_SERVER_LINEUP", str(lineup))
    loader = importlib.machinery.SourceFileLoader("cmux_server_orchestra", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    calls = []
    if not fake:
        return module, calls

    def run(argv, input_text=None):
        calls.append(argv)
        command = argv[-1]
        if command.endswith("cmux-orchestra-start-agents --names"):
            return "orchestrator\nagent1"
        if command.endswith("cmux-orchestra-start-agents --board-url"):
            return "http://server.example:8797/"
        if "cmux-orchestra-mac-layout" in command:
            return json.dumps({"pane": {"surfaces": [{"name": "orchestrator"}, {"name": "agent1"}]}})
        raise AssertionError(f"unexpected call: {argv}")

    monkeypatch.setattr(module, "run", run)
    return module, calls


def test_check_tests_the_route_and_starts_nothing_on_the_server(monkeypatch, capsys):
    module, calls = load(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["cmux-server-orchestra", "--check"])
    module.main()
    sent = [argv[-1] for argv in calls]
    assert not any("cmux-orchestra-mac-layout" in c or "--refresh-routing" in c for c in sent), sent
    assert not any(argv[0] == module.CMUX for argv in calls)
    out = capsys.readouterr().out
    assert "2 seats" in out and "nothing was started" in out
    assert "board: http://server.example:8797/" in out


def test_check_says_so_when_the_server_lineup_has_no_orchestrator(monkeypatch):
    module, calls = load(monkeypatch)
    monkeypatch.setattr(module, "run", lambda argv, input_text=None: "agent1\nagent2")
    monkeypatch.setattr(sys, "argv", ["cmux-server-orchestra", "--check"])
    with pytest.raises(RuntimeError, match="orchestrator"):
        module.main()


def test_a_host_lineup_is_passed_to_every_server_script(monkeypatch, tmp_path, capsys):
    lineup = tmp_path / "mine.json"
    lineup.write_text(json.dumps({"lineup": "mine", "ssh_host": "box",
                                  "host_lineup": "~/lineups/my server.json"}))
    module, calls = load(monkeypatch, lineup)
    monkeypatch.setattr(sys, "argv", ["cmux-server-orchestra", "--check"])
    module.main()
    assert {argv[-2] for argv in calls} == {"box"}
    assert all(argv[-1].startswith("AGENT_TEAM_SERVER_LINEUP='~/lineups/my server.json' ")
               for argv in calls)


def test_the_team_and_workspace_come_from_the_servers_lineup(monkeypatch, tmp_path, capsys):
    """A Mac copy that sets only host_lineup still updates the second team's registry and opens its
    workspace: both come from the lineup the server runs, not from the Mac's copy."""
    lineup = tmp_path / "b.json"
    lineup.write_text(json.dumps({"ssh_host": "box", "host_lineup": "~/server-b.json"}))
    module, calls = load(monkeypatch, lineup)
    served = module.run

    def run(argv, input_text=None):
        if argv[0] == module.CMUX:
            calls.append(argv)
            if "list-panels" in argv:
                return json.dumps({"surfaces": [
                    {"type": "terminal", "title": n, "ref": f"surface:{n}", "id": n}
                    for n in ("orchestrator", "agent1")]})
            return json.dumps({"workspace_ref": "workspace:5", "workspace_id": "W5"})
        command = argv[-1]
        if command.endswith("--team"):
            return "server-b"
        if command.endswith("--workspace"):
            return "Orchestra B"
        if "UPDATE_ROSTER" in command or "/usr/bin/python3" in command:
            calls.append(argv)
            return "{}"
        return served(argv, input_text)

    monkeypatch.setattr(module, "run", run)
    monkeypatch.setattr(sys, "argv", ["cmux-server-orchestra"])
    module.main()
    create = next(a for a in calls if a[0] == module.CMUX and "create" in a)
    assert create[create.index("--name") + 1] == "Orchestra B"
    update = next(a[-1] for a in calls if a[0] != module.CMUX and "/usr/bin/python3" in a[-1])
    assert ".local/state/agent-team/server-b/agents.json server-b" in update


def ssh_exits(monkeypatch, code, stderr):
    """Every command the script starts exits CODE with STDERR, as /usr/bin/ssh would."""
    monkeypatch.setattr(subprocess, "run",
                        lambda argv, **kw: subprocess.CompletedProcess(argv, code, "", stderr))


def test_an_unreachable_ssh_host_says_where_it_comes_from_and_how_to_fix_it(monkeypatch):
    module, _ = load(monkeypatch, fake=False)
    ssh_exits(monkeypatch, 255, "ssh: Could not resolve hostname server: nodename nor servname provided")
    monkeypatch.setattr(sys, "argv", ["cmux-server-orchestra", "--check"])
    with pytest.raises(RuntimeError) as error:
        module.main()
    message = str(error.value)
    assert "Could not resolve hostname server" in message
    assert "ssh_host" in message and "lineups/server.json" in message
    assert "Host server" in message and "~/.ssh/config" in message
    assert "AGENT_TEAM_SERVER_LINEUP" in message


def test_a_failing_server_script_gets_no_ssh_advice(monkeypatch):
    module, _ = load(monkeypatch, fake=False)
    ssh_exits(monkeypatch, 1, "is Postgres set up? run launch/server --setup-db")
    monkeypatch.setattr(sys, "argv", ["cmux-server-orchestra", "--check"])
    with pytest.raises(RuntimeError) as error:
        module.main()
    assert str(error.value) == "is Postgres set up? run launch/server --setup-db"
