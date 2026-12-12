"""team wake: tell a seat when a GitHub Actions run ends, so that no seat watches it.

  team wake RUN_ID [--repo OWNER/REPO]

The PR queue tells the orchestrator about a PR's checks; a run it does not read (a release, a
migration, a deploy) gets this. It starts a watcher on its own and returns: the watcher reads the
run once a minute (`gh run view`) and messages the seat that asked once GitHub says it completed,
with its conclusion and each job's. A message that does not land is sent again each minute, and a
read GitHub refuses or answers with nothing is asked again a minute later. It stops without a word once the team has ended, and `team end` stops it with the other helpers.
"""

from __future__ import annotations

import argparse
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

SENDER = "github"  # a helper (team.HELPERS): it may message the tab it was started from
EVERY = 60  # seconds between reads: a watcher that read every 3 s used up the hour's GitHub calls (2026-11-28)
TRIES = 30  # sends of a finished run's message: one sat queued at an idle orchestrator for 1.5 hours (2026-12-12)


def send(run: Path, seat: str, text: str) -> bool:
    return minder.send(run, seat, text, SENDER, landed=True)


def read(number: str, repo: str | None) -> dict[str, Any]:
    """The run's status, conclusion, workflow, link and jobs; {} when GitHub does not answer."""
    argv = ["gh", "run", "view", number, "--json", "status,conclusion,workflowName,url,jobs"]
    argv += ["--repo", repo] if repo else []
    try:
        r = subprocess.run(argv, capture_output=True, text=True, check=False, timeout=60)
        got = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else {}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def watch(run: Path, number: str, to: str, repo: str | None, sleep: Callable[[float], None]) -> int:
    """Read run `number` until it has completed, then tell seat `to`; a message that did not land is
    sent again a minute later, TRIES times, and then noted on the board."""
    tries = 0
    while run.is_dir() and not board.ended_marker(run).exists():
        got = read(number, repo)
        if got.get("status") == "completed":
            name = got.get("workflowName") or "GitHub"
            jobs = ", ".join(
                f"{j.get('name')}: {j.get('conclusion') or 'no conclusion'}"
                for j in got.get("jobs") or []
                if isinstance(j, dict)
            )
            text = f"{name} run {number} has ended: {got.get('conclusion') or 'no conclusion'}."
            text += f" Jobs: {jobs}." if jobs else ""
            text += f" {got.get('url') or ''}"
            if send(run, to, text.strip()):
                return 0
            tries += 1
            if tries >= TRIES:
                note = f"wake: run {number} ended, message to {to} never landed"
                board.change(run, lambda _: [board.event(SENDER, "note", board.NO_TICKET, text=note)])
                return 1
        sleep(EVERY)
    return 0


def cmd_wake(run: Path, number: str, repo: str | None) -> int:
    """Start the watch on its own, for the seat that asked, and return."""
    if not number.isdigit():
        raise team.TeamError(f"{number!r} is not a GitHub run number")
    seat = os.environ.get("TEAM_SEAT") or "orchestrator"
    argv = [sys.executable, str(Path(__file__).resolve()), "--run", str(run), number, "--to", seat]
    argv += ["--repo", repo] if repo else []
    (run / "locks").mkdir(exist_ok=True)
    with (run / "locks" / "wake.log").open("a") as log:  # the seat's tab can close: the watch goes on
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    print(f"{seat} is told when run {number} ends; end your turn")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="wake.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run", required=True)
    p.add_argument("number")
    p.add_argument("--to", required=True)
    p.add_argument("--repo")
    args = p.parse_args(argv)
    return watch(Path(args.run), args.number, args.to, args.repo, time.sleep)


if __name__ == "__main__":
    sys.exit(main())
