"""Where a run's repo started and ended (commits.py), on real git repos: run.json's commits."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import board
import commits
import ending
import orchestra
import team
from test_board_rules import run  # noqa: F401  (run is a fixture)
from test_ending import home, saved_runs  # noqa: F401  (home is a fixture)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def commit(repo: Path, name: str) -> str:
    (repo / name).write_text(name)
    git(repo, "add", name)
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", name)
    return git(repo, "rev-parse", "HEAD")


def push_to(origin: Path, tmp: Path, name: str) -> str:
    """Move origin's default branch on by one commit, from a clone of its own."""
    other = tmp / f"other-{name}"
    if not other.exists():
        subprocess.run(["git", "clone", "-q", str(origin), str(other)], check=True)
    git(other, "pull", "-q")
    sha = commit(other, name)
    git(other, "push", "-q", "origin", "main")
    return sha


@pytest.fixture
def repo(tmp_path):
    """A clone of an origin whose default branch is main; the clone is checked out on main."""
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
    commit(seed, "first")
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(seed), str(origin)], check=True)
    clone = tmp_path / "owner" / "app"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True)
    return clone


def test_a_reading_is_githubs_default_branch_as_it_is_now_and_the_folders_own_checkout(repo, tmp_path):
    origin = tmp_path / "origin.git"
    ahead = push_to(origin, tmp_path, "landed")  # main moved on after the clone, which never fetched
    git(repo, "switch", "-qc", "fix/thing")
    mine = commit(repo, "mine")
    (repo / "loose").write_text("not committed")
    got = commits.read(repo)
    assert got["remote"] == {"ref": "refs/heads/main", "sha": ahead}  # not the clone's stale origin/main
    assert got["checkout"] == {"path": str(repo.resolve()), "sha": mine, "branch": "fix/thing", "dirty": True}
    assert got["repo"] == f"{tmp_path.name}/origin" and got["at"].endswith("Z")  # owner/name, no .git


def test_a_linked_worktree_or_a_folder_inside_reads_as_its_checkout(repo, tmp_path):
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "-b", "side", str(wt))
    (wt / "sub").mkdir()
    got = commits.read(wt / "sub")
    assert got["checkout"]["path"] == str(wt.resolve()) and got["checkout"]["branch"] == "side"
    assert got["checkout"]["dirty"] is False


def test_a_reading_that_cannot_be_taken_says_why_and_never_raises(repo, tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    assert commits.read(plain) == {"at": commits.read(plain)["at"], "path": str(plain), "error": "no git repo here"}
    git(repo, "remote", "set-url", "origin", str(tmp_path / "gone/owner/app.git"))  # GitHub unreachable
    got = commits.read(repo)
    assert got["remote"]["error"] and "sha" not in got["remote"] and got["repo"] == "owner/app"
    assert got["checkout"]["sha"] == git(repo, "rev-parse", "HEAD")


def test_an_error_keeps_no_login_a_remotes_address_carried(repo, monkeypatch):
    real = commits.git

    def failing(folder, *args):
        if args[:1] == ("ls-remote",):
            return subprocess.CompletedProcess(
                args, 128, "", "fatal: unable to access 'https://x-access-token:ghp_secret@github.com/o/r.git/': 403\n"
            )
        return real(folder, *args)

    monkeypatch.setattr(commits, "git", failing)
    error = commits.read(repo)["remote"]["error"]
    assert "ghp_secret" not in error and "x-access-token" not in error and "github.com" not in error
    assert "128" in error  # why it failed, without anything git printed


@pytest.mark.parametrize("origin", [
    "https://x-access-token:ghp_secret@github.com/owner/app.git",
    "https://github.com/owner/app.git?access_token=ghp_secret",
    "https://github.com/owner/app#ghp_secret",
    "git@github.com:owner/app.git",
    "ssh://git@github.com/owner/app",
])
def test_a_reading_keeps_only_owner_and_name_of_the_remotes_address(origin):
    assert commits.repo_of(origin) == "owner/app"  # no login, token, query or fragment


def test_an_address_naming_no_owner_and_name_gives_no_repo():
    assert commits.repo_of("") is None
    assert commits.repo_of("https://github.com/app") is None


def test_the_launch_takes_the_start_once_and_a_top_up_keeps_it(repo, tmp_path, run):
    raw = (run / "lineup.json").read_bytes()
    orchestra.prepare_run(run, raw, workdir=repo)
    first = json.loads((run / "commits/start.json").read_text())
    assert first["remote"]["sha"] == git(repo, "rev-parse", "HEAD")
    push_to(tmp_path / "origin.git", tmp_path, "later")
    orchestra.prepare_run(run, raw, workdir=repo)  # a top-up: the work started where it first did
    assert json.loads((run / "commits/start.json").read_text()) == first


def test_end_is_read_in_the_starts_folder_again_each_time(repo, tmp_path, run, capsys):
    assert team.main(["--run", str(run), "commits", "end"]) == 1  # no start: nowhere to read
    commits.start(run, repo / ".")
    landed = push_to(tmp_path / "origin.git", tmp_path, "landed")
    assert team.main(["--run", str(run), "commits", "end"]) == 0
    assert json.loads((run / "commits/end.json").read_text())["remote"]["sha"] == landed
    later = push_to(tmp_path / "origin.git", tmp_path, "later")
    assert team.main(["--run", str(run), "commits", "end"]) == 0
    assert json.loads((run / "commits/end.json").read_text())["remote"]["sha"] == later
    out = capsys.readouterr().out
    assert f"end " in out and later in out and "on GitHub refs/heads/main" in out


def test_done_takes_the_end_once_nothing_is_left(repo, tmp_path, run, monkeypatch):
    monkeypatch.setenv("TEAM_SEAT", "orchestrator")
    monkeypatch.setattr(ending, "detach", lambda r: None)
    commits.start(run, repo)
    landed = push_to(tmp_path / "origin.git", tmp_path, "landed")
    assert team.main(["--run", str(run), "done"]) == 0
    assert commits.kept(run, "end")["remote"]["sha"] == landed


def test_done_takes_no_end_while_work_is_left(repo, run, monkeypatch):
    monkeypatch.setenv("TEAM_SEAT", "orchestrator")
    monkeypatch.setattr(ending, "detach", lambda r: None)
    commits.start(run, repo)
    board.main(["--run", str(run), "add", "slow page", "--seat", "user"])
    board.main(["--run", str(run), "take", "T1", "--seat", "agent1"])
    assert team.main(["--run", str(run), "done"]) == 1
    assert commits.kept(run, "end") is None


def test_the_save_keeps_both_readings_and_the_issue_in_run_json(home, repo, tmp_path, run, monkeypatch):
    commits.start(run, repo)
    landed = push_to(tmp_path / "origin.git", tmp_path, "landed")  # the run ended with no `commits end`
    monkeypatch.setattr(sys, "stdin", type("S", (), {"read": lambda self: "start ...\n\nPick up here: T2\n"})())
    assert team.main(["--run", str(run), "issue", "https://linear.app/x/issue/X-1"]) == 0
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    info = json.loads(meta.read_text())
    start, end = info["commits"]["start"], info["commits"]["end"]
    assert start["remote"]["sha"] == git(repo, "rev-parse", "HEAD") and end["remote"]["sha"] == landed
    assert info["issue"]["url"] == "https://linear.app/x/issue/X-1"
    assert info["issue"]["text"] == "start ...\n\nPick up here: T2\n"


def test_a_run_with_no_start_saves_null_readings_and_no_issue(home, tmp_path, run):
    assert team.main(["--run", str(run), "end"]) == 0
    (meta,) = saved_runs(tmp_path)
    info = json.loads(meta.read_text())
    assert info["commits"] == {"start": None, "end": None} and info["issue"] is None
