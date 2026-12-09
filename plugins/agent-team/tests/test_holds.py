"""Holds: a seat that breaks a rule is stopped until it fixes it, and the board says so."""

from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
for folder in ("scripts", "hooks"):
    sys.path.insert(0, str(PLUGIN / folder))
import board
import holds
import orchestra
import roles
import team_guard
import team_start
from test_board_rules import b, run, tickets  # noqa: F401  (run is a fixture)

PR_NEEDS = board.pr_needs  # conftest.py stands in for it
ORCH = ("--seat", "orchestrator")


@pytest.fixture
def hook(run, monkeypatch, capsys):
    """Call the PreToolUse hook as a seat of `run`: why it refused, or None."""

    def call(seat: str, tool: str, session: str = "s1", **given) -> str | None:
        monkeypatch.setenv("TEAM_RUN", str(run))
        monkeypatch.setenv("TEAM_SEAT", seat)
        body = {"tool_name": tool, "session_id": session, "cwd": str(run), "tool_input": given}
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(body)))
        capsys.readouterr()
        assert team_guard.main() == 0
        monkeypatch.delenv("TEAM_RUN")
        monkeypatch.delenv("TEAM_SEAT")
        out = capsys.readouterr().out
        return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"] if out.strip() else None

    return call


def started(run, seat="agent2", n=1, pr=None):
    b(run, "add", f"work {n}", "--class", "build", *ORCH)
    assert b(run, "take", f"T{n}", "--seat", seat) == 0
    if pr:
        assert b(run, "put", f"T{n}", "--pr", str(pr), "--seat", seat) == 0


def held(run) -> dict[str, list[str]]:
    got = board.holds_now(run, board.read_events(run)[0])
    return {seat: list(rules) for seat, rules in got.items()}


# ------------------------------------------------------------------------------------ skills, stop


@pytest.mark.parametrize("tool", ["Edit", "Write", "apply_patch"])
def test_a_seat_edits_only_once_it_has_opened_its_tickets_skills(run, hook, tool):
    started(run)
    why = hook("agent2", tool, file_path="x.py")
    assert "you are held" in why and "everyone/seat-basics/SKILL.md" in why
    assert held(run) == {"agent2": ["skills"]}
    for s in roles.skills("build"):
        assert hook("agent2", "Read", file_path=str(roles.SKILLS / s / "SKILL.md")) is None
    assert hook("agent2", tool, file_path="x.py") is None
    assert held(run) == {}
    assert hook("agent2", tool, "a new session", file_path="x.py")  # it remembers nothing


def test_a_shell_command_that_opens_a_skill_counts_once(run, hook):
    started(run)
    files = " ".join(str(roles.SKILLS / s / "SKILL.md") for s in roles.skills("build"))
    for _ in range(2):
        hook("agent2", "Bash", command=f"cat {files}")
    reads = [e for e in board.read_events(run)[0] if e["op"] == "read"]
    assert [e["skill"] for e in reads] == roles.skills("build")


@pytest.mark.parametrize("command", ["ls {}", "test -f {}", "echo 'cat {}'", "wc -l {}"])
def test_naming_a_skill_is_not_reading_it(command):
    path = roles.SKILLS / "everyone/seat-basics/SKILL.md"
    assert holds.opened("Bash", {"command": command.format(path)}) == []
    assert holds.opened("Bash", {"command": f"cd / && sed -n 1,200p {path}"}) == ["everyone/seat-basics"]


def test_a_seat_with_no_ticket_is_not_held_and_the_orchestrator_reads_its_own(run, hook):
    assert hook("agent2", "Edit", file_path="x.py") is None
    assert "orchestrator/orchestrator-loop" in hook("orchestrator", "Bash", command="bin/team assign agent2 T1")


@pytest.mark.parametrize(
    ("command", "stops"),
    [
        ("git commit -m x", True),
        ("cd a && git -C b push", True),
        ("gh pr create --fill", True),
        ("gh pr merge 7 --squash", True),
        ("/x/bin/team assign agent1 T1", True),
        ("git status", False),
        ("gh pr view 7", False),
        ("/x/bin/team send orchestrator 'git push'", False),
    ],
)
def test_what_counts_as_shipping(command, stops):
    assert team_guard.ships(command) is stops


def test_a_stopped_seat_ships_nothing_until_it_is_released(run, hook):
    assert b(run, "hold", "agent2", "wait for the spec", "--seat", "agent1") == 1
    assert b(run, "hold", "agent2", "wait for the spec", *ORCH) == 0
    assert "wait for the spec" in hook("agent2", "Bash", command="git push")
    assert hook("agent2", "Bash", command="git status") is None
    assert b(run, "release", "agent2", "it is in", "--seat", "agent2") == 1
    assert b(run, "release", "agent2", "it is in", *ORCH) == 0
    assert hook("agent2", "Bash", command="git push") is None


def test_only_the_person_releases_the_orchestrator(run):
    b(run, "hold", "orchestrator", "stop merging", "--seat", board.human.seat())
    assert b(run, "release", "orchestrator", "carry on", *ORCH) == 1
    assert b(run, "release", "orchestrator", "carry on", "--seat", board.human.seat()) == 0


# ----------------------------------------------------------------------------------------- own PRs


def test_a_seat_finishes_its_own_pr_first(run, monkeypatch, capsys):
    started(run, pr=7)
    b(run, "add", "work 2", "--class", "build", *ORCH)
    monkeypatch.setattr(board, "pr_needs", lambda t, cwd: "failing checks")
    assert b(run, "take", "T2", "--seat", "agent2") == 1
    assert "PR 7 (T1) is agent2's and has failing checks" in capsys.readouterr().err
    assert held(run) == {"agent2": ["own-pr"]}
    monkeypatch.setattr(board, "pr_needs", lambda t, cwd: None)
    assert b(run, "take", "T2", "--seat", "agent2") == 0
    assert held(run) == {}


def test_a_blocked_pr_does_not_stop_its_seat(run, monkeypatch):
    started(run, pr=7)
    b(run, "add", "work 2", "--class", "build", *ORCH)
    monkeypatch.setattr(board, "pr_needs", lambda t, cwd: "failing checks")
    b(run, "block", "T1", "main is red", *ORCH)
    assert b(run, "take", "T2", "--seat", "agent2") == 0


def test_a_pr_nobody_is_on_comes_before_new_work(run, monkeypatch, capsys):
    started(run)
    b(run, "note", "T1", "up", "--pr", "7", "--seat", "agent2")
    b(run, "reopen", "T1", "not done", *ORCH)
    b(run, "add", "work 2", "--class", "build", *ORCH)
    monkeypatch.setattr(board, "pr_needs", lambda t, cwd: "2 open review threads")
    assert b(run, "take", "T2", "--seat", "agent1") == 1
    assert "PR 7 (T1) has 2 open review threads" in capsys.readouterr().err
    assert b(run, "take", "T1", "--seat", "agent1") == 0


def test_github_down_stops_nobody(run, monkeypatch):
    def down(t, cwd):
        raise board.BoardError("no network")

    started(run, pr=7)
    b(run, "add", "work 2", "--class", "build", *ORCH)
    monkeypatch.setattr(board, "pr_needs", down)
    assert b(run, "take", "T2", "--seat", "agent2") == 0


def test_a_pr_is_read_in_its_own_repo_never_the_callers(run, monkeypatch, tmp_path, capsys):
    asked = []
    monkeypatch.setattr(board, "pr_needs", lambda t, cwd: asked.append(cwd))
    t = {"id": "T1", "pr": 7, "worktree": str(tmp_path / "gone")}
    monkeypatch.delenv("GH_REPO")
    board.pr_checked(run, t)
    assert asked == [] and "was not checked" in capsys.readouterr().err
    monkeypatch.setattr(board, "roster_file", lambda r: {"dir": str(tmp_path)})
    board.pr_checked(run, t)
    board.pr_checked(run, t | {"worktree": str(run)})
    assert asked == [str(tmp_path), str(run)]


def test_an_unknown_conflict_is_asked_about_again(run, monkeypatch):
    answers = ["UNKNOWN", "CONFLICTING"]

    def github(variables, cwd, repo, query):
        pr = {"state": "OPEN", "mergeable": answers.pop(0), "reviewThreads": {"nodes": [{"isResolved": False}]},
              "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": "FAILURE"}}}]}}  # fmt: skip
        return {"data": {"repository": {"pullRequest": pr}}}

    monkeypatch.setattr(board, "gh_graphql", github)
    monkeypatch.setattr(board.time, "sleep", lambda s: None)
    got = PR_NEEDS({"pr": 7}, None)
    assert got == "1 open review thread, a conflict with its base, failing checks"


# -------------------------------------------------------------------------------- a real run, servers


def test_a_pr_is_done_only_after_a_run_that_worked(run, capsys):
    started(run, pr=7)
    assert b(run, "done", "T1", *ORCH) == 1
    assert held(run) == {"agent2": ["no-run"]}  # whose ticket it is
    assert b(run, "ready", "7") == 1
    assert b(run, "--seat", "agent2", "ran", "T1", "true") == 1  # no worktree: run where?
    b(run, "note", "T1", "here", "--worktree", str(run), "--seat", "agent2")
    assert b(run, "--seat", "agent2", "ran", "T1", "false") == 1
    assert b(run, "done", "T1", *ORCH) == 1
    assert b(run, "--seat", "agent2", "ran", "T1", "true && false") == 1
    assert b(run, "--seat", "agent2", "ran", "T1", "test -d . && true") == 0  # one quoted line
    assert b(run, "--seat", "agent2", "ran", "T1", "true", "--quick", "a b") == 0
    assert tickets(run)["T1"]["ran"]["text"] == "ran `true --quick 'a b'`: exit 0"
    assert b(run, "done", "T1", *ORCH) == 0
    assert held(run) == {}
    b(run, "reopen", "T1", "broken", *ORCH)
    assert tickets(run)["T1"]["ran"] is None


def test_a_hold_ends_when_its_ticket_moves_to_another_seat_or_is_run(run):
    started(run, pr=7)
    b(run, "done", "T1", *ORCH)
    assert held(run) == {"agent2": ["no-run"]}
    b(run, "reassign", "T1", "agent1", "a redesign", *ORCH)
    assert held(run) == {}
    b(run, "put", "T1", "--pr", "7", "--seat", "agent1")
    b(run, "done", "T1", *ORCH)
    assert held(run) == {"agent1": ["no-run"]}
    b(run, "norun", "T1", "a comment", *ORCH)
    assert held(run) == {}


def test_only_a_chief_says_there_is_nothing_to_run(run):
    started(run, pr=7)
    assert b(run, "norun", "T1", "a comment", "--seat", "agent2") == 1
    assert b(run, "norun", "T1", "a comment", *ORCH) == 0
    assert b(run, "done", "T1", *ORCH) == 0


def test_the_person_is_never_held(run):
    started(run, pr=7)
    assert b(run, "done", "T1", "--seat", board.human.seat()) == 0
    assert held(run) == {}


def test_a_seat_stops_its_servers_before_it_puts_a_ticket_back(run, monkeypatch, capsys):
    started(run)
    b(run, "note", "T1", "here", "--worktree", str(run), "--seat", "agent2")
    monkeypatch.setattr(holds, "left_running", lambda worktree, seat, r: ["41 node"])
    for command in (("put", "T1"), ("note", "T1", "up", "--pr", "7"), ("drop", "T1", "x"), ("block", "T1", "x")):
        assert b(run, *command, "--seat", "agent2") == 1
        assert "41 node" in capsys.readouterr().err and held(run) == {"agent2": ["running"]}
    monkeypatch.setattr(holds, "left_running", lambda worktree, seat, r: [])
    assert b(run, "put", "T1", "--pr", "7", "--seat", "agent2") == 0
    assert held(run) == {}


def test_only_a_server_the_seat_itself_started_in_its_worktree_counts(run, monkeypatch, tmp_path):
    env = {"1": f"node TEAM_SEAT=agent2 TEAM_RUN={run}", "2": "node", "3": f"node TEAM_SEAT=agent2 TEAM_RUN={run}"}
    cwd = {"1": tmp_path / "wt" / "web", "2": tmp_path / "wt", "3": tmp_path / "wt-other"}

    def output(argv):
        if "-sTCP:LISTEN" in argv:
            return "\n".join([*env, str(os.getpid())])
        if argv[0] == "lsof":
            return "".join(f"p{p}\ncnode\nfcwd\nn{cwd[p]}\n" for p in argv[argv.index("-p") + 1].split(","))
        return env[argv[-1]] if "eww" in argv else ""

    monkeypatch.setattr(holds, "output", output)
    assert holds.left_running(str(tmp_path / "wt"), "agent2", run) == ["1 node"]


# -------------------------------------------------------------------------------- the board, launching


def test_the_board_opens_with_what_needs_attention(run):
    started(run, pr=7)
    b(run, "done", "T1", *ORCH)
    b(run, "add", "work 2", *ORCH)
    b(run, "take", "T2", "--seat", "agent1")
    b(run, "put", "T2", "--seat", "agent1")
    md, page = (run / "board.md").read_text(), (run / "board.html").read_text()
    top = md.split("## Report cards")[0]
    assert "- agent2 is held: T1 has no real run recorded" in top
    assert "- in review with no PR: T2" in top
    assert '<li class="al-held">agent2 is held' in page and "held 1 time" in page
    assert "agent2 was held: T1 has no real run" in board.pick_up_here(run)


def test_taking_the_ticket_you_hold_prints_it_again(run, capsys):
    started(run)
    capsys.readouterr()
    assert b(run, "take", "T1", "--seat", "agent2") == 0
    assert "agent2 took T1: work 1" in capsys.readouterr().out
    assert sum(e["op"] == "take" for e in board.read_events(run)[0]) == 1


def test_a_session_is_told_its_seat_and_its_skills(run, monkeypatch, capsys):
    team_start.main()
    assert capsys.readouterr().out == ""
    monkeypatch.setenv("TEAM_RUN", str(run))
    for seat, says in (("agent2", "everyone/seat-basics/SKILL.md"), ("orchestrator", "You lead this run")):
        monkeypatch.setenv("TEAM_SEAT", seat)
        team_start.main()
        out = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
        assert out["hookEventName"] == "SessionStart" and says in out["additionalContext"]


def test_only_a_codex_seat_gets_the_hooks_on_its_command_line():
    assert "hooks.PreToolUse=" in orchestra.seat_command("codex --model x", "r", "agent1")
    for command in ("claude --model x", "agy", "pi", "cursor-agent"):
        assert "hooks." not in orchestra.seat_command(command, "r", "agent1")
