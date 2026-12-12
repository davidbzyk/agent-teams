"""team wake: tell a seat when a GitHub Actions run ends, so that no seat watches it.

  team wake RUN_ID [--repo OWNER/REPO]

The PR queue tells the orchestrator about a PR's checks; a run it does not read (a release, a
migration, a deploy) gets this. It starts a watcher on its own and returns: the watcher reads the
run once a minute (`gh run view`) and messages the seat that asked once GitHub says it completed,
with its conclusion. A read GitHub refuses or answers with nothing is asked again a minute later.
It stops without a word once the team has ended.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board
import minder
import team

EVERY = 60  # seconds between reads: a watcher that read every 3 s used up the hour's GitHub calls (2026-11-28)


def send(run: Path, seat: str, text: str) -> bool:
    return minder.send(run, seat, text, "github")


def read(number: str, repo: str | None) -> dict[str, Any]:
    """The run's status, conclusion, workflow and link; {} when GitHub does not answer."""
    argv = ["gh", "run", "view", number, "--json", "status,conclusion,workflowName,url"]
    argv += ["--repo", repo] if repo else []
    try:
        r = subprocess.run(argv, capture_output=True, text=True, check=False, timeout=60)
        got = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else {}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def watch(run: Path, number: str, to: str, repo: str | None, sleep: Callable[[float], None]) -> int:
    """Read run `number` until it has completed, then tell seat `to`."""
    while run.is_dir() and not board.ended_marker(run).exists():
        got = read(number, repo)
        if got.get("status") == "completed":
            name = got.get("workflowName") or "GitHub"
            send(run, to, f"{name} run {number} has ended: {got.get('conclusion') or 'no conclusion'}. {got.get('url') or ''}")
            return 0
        sleep(EVERY)
    return 0


def cmd_wake(run: Path, number: str, repo: str | None, watching: bool, to: str | None) -> int:
    if not number.isdigit():
        raise team.TeamError(f"{number!r} is not a GitHub run number")
    if watching:
        return watch(run, number, to or "orchestrator", repo, time.sleep)
    seat = os.environ.get("TEAM_SEAT") or "orchestrator"
    argv = [sys.executable, str(Path(__file__).with_name("team.py")), "--run", str(run), "wake", number]
    argv += ["--to", seat, "--watch", *(["--repo", repo] if repo else [])]
    (run / "locks").mkdir(exist_ok=True)
    with (run / "locks" / "wake.log").open("a") as log:  # the seat's tab can close: the watch goes on
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    print(f"{seat} is told when run {number} ends; end your turn")
    return 0
