"""nudge: tell a watcher that sleeps (minder.py) that something changed, over a named pipe at
<run>/locks/<name>.wake. Not `team wake` (wake.py), which follows a GitHub Actions run.

A writer calls `nudge`; the watcher holds `open_fifo` and sleeps in `wait`, which returns the reasons
sent (one letter each) as soon as one arrives, and an empty set when its time is up. The watcher reads
the record itself on each wake, so a nudge carries no data, and one sent while nobody listens is
dropped: it never blocks or fails the writer.
"""

from __future__ import annotations

import contextlib
import os
import select
import stat
from pathlib import Path
from typing import Any

# board ops after which the minder has something to do: a mistake to tell, a `running` hold to watch.
# Its own records (told, quiet, nagged, stop-told, a release) are left out, so it never wakes itself.
MINDER_OPS = frozenset({"mistake", "hold"})


def fifo_path(run: Path, name: str) -> Path:
    return run / "locks" / f"{name}.wake"


def open_fifo(run: Path, name: str) -> tuple[int, int]:
    """The watcher's ends of its pipe, made when it is not there: (read, dummy write). The write end
    stays open so that a writer closing never ends the read side's input (an end of file wakes `select`
    for good). OSError where the run folder cannot hold a pipe."""
    path = fifo_path(run, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileNotFoundError):
        if not stat.S_ISFIFO(path.lstat().st_mode):  # something else left at that name
            path.unlink()
    with contextlib.suppress(FileExistsError):
        os.mkfifo(path, 0o600)
    rfd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        wfd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
    except OSError:
        os.close(rfd)
        raise
    return rfd, wfd


def close_fifo(rfd: int, wfd: int) -> None:
    for fd in (rfd, wfd):
        with contextlib.suppress(OSError):
            os.close(fd)


def drain(rfd: int) -> set[str]:
    """Every reason sent since the last read."""
    got = b""
    while True:
        try:
            chunk = os.read(rfd, 4096)
        except BlockingIOError:
            break
        if not chunk:
            break
        got += chunk
    return set(got.decode("ascii", "ignore"))


def wait(rfd: int, timeout: float) -> set[str]:
    """Sleep until a nudge arrives or `timeout` seconds pass; the reasons sent, or an empty set."""
    ready, _, _ = select.select([rfd], [], [], max(0.0, timeout))
    return drain(rfd) if ready else set()


def nudge(run: Path, name: str, reason: bytes) -> None:
    """Send one reason letter to watcher `name`. With no pipe, no watcher, or a full pipe, nothing
    happens; nor is anything written into a plain file left at the pipe's name."""
    with contextlib.suppress(OSError):
        fd = os.open(fifo_path(run, name), os.O_WRONLY | os.O_NONBLOCK)
        try:
            if stat.S_ISFIFO(os.fstat(fd).st_mode):
                os.write(fd, reason)
        finally:
            os.close(fd)


def nudge_events(run: Path, events: list[dict[str, Any]]) -> None:
    """Nudge the minder when the board events just appended concern it."""
    if any(e.get("op") in MINDER_OPS for e in events):
        nudge(run, "minder", b"b")
