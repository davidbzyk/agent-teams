"""hooks/team_guard.py, the plugin's PreToolUse hook, and scripts/review.py, the one local review
per ticket it lets through."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
GUARD = PLUGIN / "hooks" / "team_guard.py"
sys.path.insert(0, str(PLUGIN / "scripts"))
import board
import review


def guard(call: dict, run: Path | None) -> dict | None:
    env = {k: v for k, v in os.environ.items() if k not in ("TEAM_RUN", "TEAM_SEAT")}
    if run:
        env["TEAM_RUN"] = str(run)
    r = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(call), capture_output=True,
                       text=True, env=env, check=True)  # fmt: skip
    return json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else None


def bash(command: str, cwd: str = ".") -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd}


@pytest.fixture
def run(tmp_path, monkeypatch):
    for name in ("TEAM_SEAT", "TEAM_RUN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BOARD_LIVE", "0")
    r = tmp_path / "run"
    r.mkdir()
    return r


def test_outside_a_team_run_nothing_is_refused(run):
    assert guard({"tool_name": "Agent", "tool_input": {}}, None) is None
    assert guard(bash("claude -p hi"), None) is None


@pytest.mark.parametrize("tool", ["Agent", "Task", "Workflow"])
def test_a_team_run_refuses_the_subagent_tools(run, tool):
    got = guard({"tool_name": tool, "tool_input": {}}, run)
    assert (
        got["permissionDecision"] == "deny"
        and "the team is the network" in got["permissionDecisionReason"]
    )


@pytest.mark.parametrize("command", [
    "claude -p 'review this'",
    "cd wt && claude --model haiku --print x",
    "FOO=1 codex exec 'fix it'",
    "git diff | /usr/local/bin/cursor-agent -p review",
    "out=$(gemini -p hi)",
    "nohup pi --print x &",
    'echo "$(cd wt && claude -p x)"',
    "x=`claude -p hi`",
    "(claude -p x)",
    "# don't\nclaude -p x",
    "for i in 1 2; do claude -p $i; done",
    "claude 2>&1 -p x",
    "git status && \\\n  claude -p x",
    "bash <<'EOF'\nclaude -p x\nEOF",
    "cat <<EOF\n$(claude -p x)\nEOF",
    "cat <<'EOF'\ntext\nEOF\nclaude -p x",
    "echo $((1<<2))\nclaude -p x",
    "bash -c 'claude -p review'",
    "cd wt && bash -eo pipefail -c 'git diff | claude -p review'",
    "zsh -lc \"sh -c 'codex exec x'\"",
    "eval 'claude -p x'",
    "bash <<< 'claude -p x'",
    "bash -s arg <<'EOF'\nclaude -p x\nEOF",
    "timeout -k 5 60 claude -p x",
    "env -u FOO BAR=1 claude -p x",
    "git ls-files | xargs -n 1 claude -p",
])  # fmt: skip
def test_a_team_run_refuses_headless_agent_clis(run, command):
    got = guard(bash(command), run)
    assert (
        got["permissionDecision"] == "deny"
        and "review.py" in got["permissionDecisionReason"]
    )


@pytest.mark.parametrize("command", [
    "claude --version",
    "codex --help",
    "python3 plugin/scripts/review.py T3",
    "rg -n 'claude -p' docs",
    "git log -p",
    "printf '%s' 'example && claude -p review'",
    "echo 'a; codex exec x' > notes.md",
    'echo "fix || gemini -p it" | wc -l',
    "cat > doc.md <<'EOF'\nclaude -p review\nit's `codex exec` too\nEOF",
    "cat <<-EOF\n\tclaude -p review\n\tEOF\ngit status",
    "cat <<A <<'B'\ngemini -p a\nA\nclaude -p b\nB",
    "git status  # then claude -p review; claude -p again",
    "args=(claude -p x)",
    "args=(bash -c 'claude -p x')",
    "bash -c 'echo \"claude -p x\"'",
    "bash run.sh 'claude -p x'",
    "cat <<< 'claude -p x'",
    "command -v claude",
    "timeout 60 git log -p",
])  # fmt: skip
def test_other_commands_pass(run, command):
    assert guard(bash(command), run) is None


def test_a_push_from_a_stopped_tickets_branch_is_refused_until_a_redesign(
    run, tmp_path
):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "-b", "fix/guard", str(repo)], check=True)
    b = lambda *a: board.main(["--run", str(run), *a])
    b("add", "guard", "--branch", "fix/guard", "--seat", "orchestrator")
    assert guard(bash("git push -u origin HEAD", str(repo)), run) is None
    b("finding", "T1", "quoting", "--seat", "agent1")
    b("finding", "T1", "quoting", "--seat", "agent1")
    got = guard(bash("git add -A && git push --force-with-lease", str(repo)), run)
    assert (
        got["permissionDecision"] == "deny"
        and "2 findings of 'quoting'" in got["permissionDecisionReason"]
    )
    elsewhere = tmp_path / "main-checkout"
    subprocess.run(["git", "init", "-q", "-b", "main", str(elsewhere)], check=True)
    for moved in (f"cd {repo} && git push", f"git -C {repo} push", "cd ../repo; git push"):
        got = guard(bash(moved, str(elsewhere)), run)
        assert got and got["permissionDecision"] == "deny", moved
    assert guard(bash("git push", str(elsewhere)), run) is None
    for passed in (f"(cd {repo}); git push", f"x=$(cd {repo} && pwd); git push"):
        assert guard(bash(passed, str(elsewhere)), run) is None, passed  # only the subshell moved
    for sub in (f"(cd {repo} && git push)", f"bash -c 'cd {repo} && git push'", f"eval 'cd {repo}'; git push"):
        got = guard(bash(sub, str(elsewhere)), run)
        assert got and got["permissionDecision"] == "deny", sub
    passed = f"bash -c 'cd {repo}'; git push"
    assert guard(bash(passed, str(elsewhere)), run) is None
    quoted = "git commit -m 'wip && git push later'"  # a push in quoted text is not a push
    assert guard(bash(quoted, str(repo)), run) is None
    b("ruling", "T1", "redesign", "track quoted values", "--seat", "orchestrator")
    assert guard(bash("git push", str(repo)), run) is None


def test_review_runs_sonnet_once_per_ticket_and_again_only_with_a_reason(
    run, tmp_path, monkeypatch, capsys
):
    repo = tmp_path / "repo"
    git = lambda *a: subprocess.run(
        ["git", "-C", str(repo), *a], check=True, capture_output=True
    )
    repo.mkdir()
    git("init", "-q", "-b", "main")
    git(
        "-c",
        "user.email=a@b",
        "-c",
        "user.name=a",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "base",
    )
    (repo / "app.py").write_text("x = 1\n")
    board.main(
        [
            "--run",
            str(run),
            "add",
            "page",
            "--worktree",
            str(repo),
            "--seat",
            "orchestrator",
        ]
    )
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    seen = tmp_path / "argv"
    (bin_ / "claude").write_text("#!/bin/sh\ncat > /dev/null\nexit 42\n")
    (bin_ / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    git("add", "-A")
    argv = ["--run", str(run), "--seat", "agent1", "T1", "--base", "main"]
    assert review.main(argv) == 42  # a reviewer that fails records no review
    assert "nothing recorded" in capsys.readouterr().err
    assert not [e for e in board.read_events(run)[0] if e.get("review")]
    (bin_ / "claude").write_text(
        f'#!/bin/sh\necho "$@" > {seen}\ncat > /dev/null\necho no defects\n'
    )
    assert review.main(argv) == 0
    assert seen.read_text().split() == [
        "-p",
        "--model",
        "sonnet",
        "--disallowedTools",
        "Agent,Task,Workflow",
    ]
    assert review.main(argv) == 1
    assert "had its local review" in capsys.readouterr().err
    assert review.main([*argv, "--again", "rewrote the parser"]) == 0
    notes = [e["text"] for e in board.read_events(run)[0] if e.get("review")]
    assert notes == [
        "local review by sonnet",
        "local review by sonnet, again: rewrote the parser",
    ]


@pytest.mark.parametrize(
    "extra", [None, PLUGIN.parent / "issue-lanes" / "templates" / "lanes"]
)
def test_every_toolkit_path_in_a_new_runs_brief_is_a_real_file(tmp_path, extra):
    import re

    import team

    files = {
        dest.name: body.decode()
        for dest, body in team.template_plan(
            tmp_path / "run", extra, {"pr_round": "pr_round.py"}
        )
    }
    brief = files["brief.md"]
    assert "{{" not in brief
    named = set(re.findall(r"(/\S+?/(?:skills|scripts)/[\w./-]+?\.(?:md|py))", brief))
    assert len(named) >= 4
    assert [p for p in named if not Path(p).is_file()] == []


@pytest.mark.parametrize(
    "extra",
    [
        None,
        PLUGIN.parent / "issue-lanes" / "templates" / "lanes",
        PLUGIN / "templates" / "alert-triage",
    ],
)
def test_every_lineups_brief_carries_the_review_protocol(tmp_path, extra):
    import team

    plan = team.template_plan(tmp_path / "run", extra, {"pr_round": "pr_round.py"})
    brief = next(body.decode() for dest, body in plan if dest.name == "brief.md")
    review = PLUGIN / "scripts" / "review.py"
    assert f"python3 {review} <id>" in brief
    assert "B finding <id>" in brief and "B ready <" in brief
    assert (PLUGIN / "skills" / "review-findings" / "SKILL.md").as_posix() in brief
