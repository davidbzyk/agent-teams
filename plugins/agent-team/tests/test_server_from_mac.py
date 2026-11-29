"""server/cmux-server-orchestra, the Mac side of the Linux server team (launch/server-from-mac)."""

import importlib.machinery
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "server/cmux-server-orchestra"


def load(monkeypatch, lineup=None):
    if lineup is None:
        monkeypatch.delenv("AGENT_TEAM_SERVER_LINEUP", raising=False)
    else:
        monkeypatch.setenv("AGENT_TEAM_SERVER_LINEUP", str(lineup))
    loader = importlib.machinery.SourceFileLoader("cmux_server_orchestra", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    calls = []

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
