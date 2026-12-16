"""commits: where the team's repo stood when the run started and when it ended, as a cloud lane's
`lane-commits` records it, for the saved run's run.json (`commits: {start, end}`).

  team.py commits start <folder>   at launch, after the repo is pulled and before any seat starts:
                                   kept in the run's commits/start.json, once (a top-up keeps the first)
  team.py commits end              at wind-down, once `board left` names nothing (`team done` takes it
                                   too): kept in commits/end.json, again each time
  team.py commits read [<folder>]  one reading, printed and kept nowhere
  team.py commits                  both readings, one line each, for the Pick-up-here issue

A reading is the default branch's commit on GitHub (`git ls-remote --symref origin HEAD`, never a
fetched ref or a worktree's HEAD) and the commit checked out in the folder, with its branch and whether
it had changes not committed. One that cannot be taken is written with its error; it never stops a
launch, a run or a save.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

FOLDER = "commits"
# A reading is published (run.json, the Pick-up-here issue), so nothing of the remote's address goes in
# it but owner/name, and nothing git printed: an address can carry a login or a token anywhere in it
NAME = re.compile(r"[A-Za-z0-9_.-]+")


def repo_of(origin: str) -> str | None:
    """owner/name from the remote's address, or None when it names no such pair."""
    if "://" in origin:
        path = urlsplit(origin).path  # no login, query or fragment
    elif ":" in origin.split("/", 1)[0]:  # [user@]host:owner/name.git
        path = origin.split(":", 1)[1]
    else:
        path = origin  # a folder
    parts = [p for p in path.split("/") if p][-2:]
    if len(parts) != 2:
        return None
    owner, name = parts[0], parts[1].removesuffix(".git")
    return f"{owner}/{name}" if NAME.fullmatch(owner) and NAME.fullmatch(name) else None


def git(folder: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(["git", "-C", folder, *args], check=False, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, env=env, timeout=60)  # fmt: skip


def read(folder: str | Path) -> dict[str, Any]:
    """One reading of `folder`'s repo: {at, repo, remote: {ref, sha} or {error}, checkout: {path, sha,
    branch, dirty}}, or {at, path, error} when no reading of it can be taken."""
    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        # git finds the repo, so a linked worktree (whose .git is a file) or a folder inside the
        # checkout reads as its repo
        top = git(str(folder), "rev-parse", "--show-toplevel")
        if top.returncode != 0:
            return {"at": at, "path": str(folder), "error": "no git repo here"}
        path = top.stdout.strip()
        repo = repo_of(git(path, "remote", "get-url", "origin").stdout.strip())
        # the default branch as GitHub has it now, not as this clone last fetched it
        head = git(path, "ls-remote", "--symref", "origin", "HEAD")
        if head.returncode == 0:
            ref = sha = None
            for ln in head.stdout.splitlines():
                parts = ln.split()
                if len(parts) == 3 and parts[0] == "ref:" and parts[2] == "HEAD":
                    ref = parts[1]
                elif len(parts) == 2 and parts[1] == "HEAD":
                    sha = parts[0]
            remote: dict[str, Any] = {"ref": ref, "sha": sha}
        else:
            remote = {"error": f"GitHub could not be read: git ls-remote exited {head.returncode}"}
        sha = git(path, "rev-parse", "-q", "--verify", "HEAD").stdout.strip()
        branch = git(path, "symbolic-ref", "-q", "--short", "HEAD").stdout.strip()
        dirty = bool(git(path, "status", "--porcelain").stdout.strip())
    except (OSError, subprocess.SubprocessError) as e:
        return {"at": at, "path": str(folder), "error": f"git could not run ({type(e).__name__})"}
    return {"at": at, "repo": repo, "remote": remote,
            "checkout": {"path": path, "sha": sha or None, "branch": branch or None, "dirty": dirty}}  # fmt: skip


def kept(run: Path, which: str) -> dict[str, Any] | None:
    """The reading kept for `which` (start or end), or None when none was kept or it cannot be read."""
    try:
        got = json.loads((run / FOLDER / f"{which}.json").read_text())
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def keep(run: Path, which: str, reading: dict[str, Any]) -> None:
    (run / FOLDER).mkdir(parents=True, exist_ok=True)
    part = run / FOLDER / f"{which}.json.part"
    part.write_text(json.dumps(reading, indent=2) + "\n")
    part.replace(run / FOLDER / f"{which}.json")


def folder_of(run: Path) -> str | None:
    """The folder the start reading was taken in."""
    got = kept(run, "start")
    if not got:
        return None
    return (got.get("checkout") or {}).get("path") or got.get("path")


def start(run: Path, folder: str | Path) -> str:
    """Take the start reading once: a launch run again on the same run is no new start of the work.
    Never raises; returns its line, or why it was not taken."""
    try:
        if kept(run, "start") is None:
            keep(run, "start", read(Path(folder).resolve()))
        return line(run, "start")
    except OSError as e:
        return f"start: not recorded ({e})"


def end(run: Path) -> str | None:
    """Take the end reading in the folder the start was taken in, again each time; None when there
    is no start reading to take it from. Never raises."""
    folder = folder_of(run)
    if not folder:
        return None
    try:
        keep(run, "end", read(folder))
    except OSError:
        return None
    return line(run, "end")


def for_save(run: Path) -> dict[str, Any]:
    """run.json's commits: both kept readings, the end read now when none was kept; a reading the
    run could not give is None."""
    last = kept(run, "end")
    if last is None and (folder := folder_of(run)):
        last = read(folder)
    return {"start": kept(run, "start"), "end": last}


def line(run: Path, which: str) -> str:
    """The kept reading in one line."""
    r = kept(run, which)
    if r is None:
        return f"{which}: none taken"
    co, remote = r.get("checkout") or {}, r.get("remote") or {}
    out = (f"{which} {r.get('at')}: {r.get('repo') or '?'} on GitHub {remote.get('ref') or '?'} "
           f"{remote.get('sha') or remote.get('error') or '?'}, checked out {co.get('sha') or r.get('error') or '?'}"
           f" on {co.get('branch') or 'no branch'}")  # fmt: skip
    if co.get("dirty"):
        out += " with changes not committed"
    return out + f" in {co.get('path') or r.get('path')}"


def cmd_commits(run: Path, what: str | None, folder: str | None) -> int:
    if what == "start":
        if not folder:
            raise ValueError("give the folder: team commits start <folder>")
        print(start(run, folder))
        return 0
    if what == "end":
        got = end(run)
        if got is None:
            print("team commits: no start reading, so no folder to read; the save reads none", flush=True)
            return 1
        print(line(run, "start"))
        print(got)
        return 0
    if what == "read":
        where = folder or folder_of(run)
        if not where:
            raise ValueError("no folder given and no start reading")
        print(json.dumps(read(where), indent=2))
        return 0
    print(line(run, "start"))
    print(line(run, "end"))
    return 0
