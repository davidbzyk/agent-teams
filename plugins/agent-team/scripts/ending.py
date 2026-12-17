"""ending: how a team run ends on the machine it ran on, as a cloud lane's `lane-done` ends a lane.

  team.py done           the orchestrator's last command: `board left --end`, then `team end` on its own
  team.py [--run RUN] end   close the team and save its run (a person runs it by hand; never a seat)

`end` waits TEAM_END_WAIT seconds (default 30) for last words, stops the run's helpers (board watch,
minder, PR queue, board server, second AI, `team wake` watches: every process of one of HELPERS whose argv names this run)
and closes its seats: a cmux roster's workspace, or a tmux roster's sessions (and a lanes workspace).
The team is closed first so its logs stop changing; they stay where the CLIs wrote them, so a save
that fails loses nothing and `team end` can run again.

Then it copies each CLI session the run recorded (store `sessions`, written by the SessionStart hook),
at its path under $HOME, with a Claude session's own folder (its subagents), the run folder (all but
its scratch/, the seats' throwaway space), and, for a run on Postgres, the team's board rows
(board/<table>.jsonl). Every file is hashed as it is read and again in the copy, and files.sha256
lists them. The copy becomes

    $AGENT_TEAM_SAVED (default ~/.local/share/agent-team-runs)/<team>/<YYYY-MM-DD-HHMMSS>-<id>/

where <id> is the first 8 characters of the orchestrator's newest session id (the run's name, when
none was recorded), with run.json: {lane, session, host, run, saved_at, commits: {start, end} (commits.py:
where the repo started and ended), issue (the Pick-up-here issue as `team issue` kept it)}. That is a Rex lane's layout,
so a reader of saved lanes reads these too. Then AGENT_TEAM_CONVERT, when set, turns each CLI's
log folder into ATIF under atif/, as a Rex lane's LANE_CONVERT does. Last, AGENT_TEAM_AFTER_SAVE,
when set, runs with the saved folder as its last argument. A failure notifies, and the run's
locks/end.log says why.
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
import platform
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import board
import commits
import orchestra
import pg
import proxy
import store
import team
from lean import owner_home
from teamrun import saved_root, saved_team

HERE = Path(__file__).resolve().parent
HELPERS = ("board.py", "minder.py", "pr_queue.py", "board_server.py", "checker.py", "wake.py")
# the team's record: events fold every run's tickets and notes are kept per team; the rest is this run's
BOARD_TEAM = ("events", "notes")
BOARD_RUN = ("messages", "logbook", "ledger", "comments", "sessions", "seats")
# Where each CLI saves its sessions, under home: a recorded log anywhere else is not copied
LOGS = tuple(map(Path, (".claude/projects", ".codex/sessions", ".gemini/antigravity-cli/brain",
                        ".grok/sessions", ".grok/agent-host", ".pi/agent/sessions")))  # fmt: skip
# Grok 2.0's unified host, whose hooks name no file: the conversation under projects/, the rest of the
# session (its tool results among it) in sessions/<id>/
GROK_HOST = Path(".grok/agent-host")
# The seats' throwaway space in the run folder (clones, caches, build output): never saved. A server-b
# run's came to 16 GB of its 16.3 GB save on 2026-12-13
SCRATCH = "scratch"


class Kept(Exception):
    """The run was not saved; the reason says why."""


def say(run: Path, text: str) -> None:
    """A line for whoever ends the team, also kept in the run's locks/end.log when it does not go
    there already (a `team end` started by hand prints to its terminal; a detached one to the log)."""
    print(text, file=sys.stderr)
    log = run / "locks" / "end.log"
    try:
        if log.exists() and os.path.samestat(os.fstat(2), log.stat()):
            return
        log.parent.mkdir(exist_ok=True)
        with log.open("a") as f:
            f.write(text + "\n")
    except OSError:
        pass


def tell(text: str) -> None:
    """A notification on this machine's desktop, when it has one."""
    argv = (["osascript", "-e", f"display notification {json.dumps(text)} with title \"Agent team\""]
            if platform.system() == "Darwin" else ["notify-send", "Agent team", text])  # fmt: skip
    try:
        subprocess.run(argv, check=False, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass


# ------------------------------------------------------------------------------------------- done


def detach(run: Path) -> None:
    """Start `team end` in a session of its own, as no seat, so closing the orchestrator's tab does
    not stop it; its output goes to the run's locks/end.log."""
    env = {k: v for k, v in os.environ.items() if k not in ("TEAM_SEAT", "TEAM_RUN")}
    (run / "locks").mkdir(exist_ok=True)
    with (run / "locks" / "end.log").open("a") as log:
        subprocess.Popen([sys.executable, str(HERE / "team.py"), "--run", str(run), "end"],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env,
                         start_new_session=True)  # fmt: skip


def cmd_done(run: Path) -> int:
    """The orchestrator's last command: nothing may be left on the board, and then the run ends."""
    if os.environ.get("TEAM_SEAT") != "orchestrator":  # as board.chiefs() has it, which `left --end` checks
        raise team.TeamError("only the orchestrator ends the team")
    left = [sys.executable, str(HERE / "board.py"), "--run", str(run), "left"]
    r = subprocess.run([*left, "--end"], check=False, capture_output=True, text=True)
    if r.returncode != 0:
        print(f"team done: not ending the team, this is left:\n{(r.stdout + r.stderr).strip()}\n"
              "Do each, then run `team done` again.", file=sys.stderr)  # fmt: skip
        return 1
    # where the repo ended, now that nothing is left; one not taken here the save takes itself
    if commits.end(run) is None:
        print("team done: where the repo ended could not be recorded; the save reads it instead", file=sys.stderr)
    try:
        detach(run)
    except OSError as e:
        again = subprocess.run([*left, "--resume"], check=False, capture_output=True, text=True)
        opened = "its board is open again" if again.returncode == 0 else "run `board left --resume`"
        print(f"team done: the end could not start ({e}), so the team stays up; {opened}", file=sys.stderr)
        return 1
    print("Signalled. In about a minute this team is closed and its run saved. Stop here.")
    return 0


# ------------------------------------------------------------------------------------------ issue

ISSUE = "issue.json"


def cmd_issue(run: Path, url: str, text: str) -> int:
    """Keep the Pick-up-here issue's text as the orchestrator just wrote it there, again each time,
    so the save carries it (run.json's issue): a Linear issue is read only through the seat's own
    sign-in, so the save cannot fetch it."""
    if not text.strip():
        raise team.TeamError("give the issue's text on stdin, as you wrote it there")
    at = datetime.now().astimezone().isoformat(timespec="seconds")
    part = run / f"{ISSUE}.part"
    part.write_text(json.dumps({"url": url, "at": at, "text": text}, indent=2, ensure_ascii=False) + "\n")
    part.replace(run / ISSUE)
    print(f"kept the text of {url} for the saved run")
    return 0


def issue_of(run: Path) -> dict[str, Any] | None:
    """The kept issue, or None when none was kept."""
    try:
        got = json.loads((run / ISSUE).read_text())
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


# -------------------------------------------------------------------------------------------- end


def helpers(run: Path) -> list[int]:
    """The pids of this run's helpers: a process of one of HELPERS with `--run <run>` in its argv."""
    r = subprocess.run(["ps", "-axww", "-o", "pid=,command="], check=False, capture_output=True, text=True)
    out = []
    for ln in r.stdout.splitlines():
        pid, _, cmd = ln.strip().partition(" ")
        try:
            argv = shlex.split(cmd)
        except ValueError:
            continue
        named = any(Path(a).name in HELPERS for a in argv[:3])
        ours = any(a == "--run" and b in (str(run), str(run.resolve())) for a, b in zip(argv, argv[1:]))
        if named and ours and pid.isdigit() and int(pid) != os.getpid():
            out.append(int(pid))
    return out


def roster_of(data: Any) -> team.Roster | None:
    """The run's roster (an object or a list of seats), or None when it holds no seat: they are a
    later run's now, as a seat is on one run at a time. TeamError when it cannot be read."""
    if not (data.get("agents") if isinstance(data, dict) else data):
        return None
    return team.parse_roster(data)


def close_marked(run: Path, socket: str) -> list[str]:
    """Close the tmux sessions the server launcher marked as this run's (their @team-run), for a run
    whose seats record names none: a later launch reconnects to the run its sessions name, so a
    session marked with this run is this run's. What may still be open, one line each."""
    tmux = team.Tmux(socket)
    try:
        r = tmux.run("list-sessions", "-F", "#{session_name}\t#{@team-run}")
        if r.returncode != 0:
            gone = any(m in r.stderr for m in ("no server running", "error connecting to"))
            return [] if gone else [f"tmux sessions marked with this run: {r.stderr.strip()}"]
        left = []
        for line in r.stdout.splitlines():
            name, _, owner = line.partition("\t")
            if owner in (str(run), str(run.resolve())):
                k = tmux.run("kill-session", "-t", f"={name}")
                if k.returncode != 0 and tmux.run("has-session", "-t", f"={name}").returncode == 0:
                    left.append(f"tmux session {name}: {k.stderr.strip()}")
        return left
    except team.TeamError:  # no tmux on this machine, so no session of this run runs in one
        return []


def close(run: Path, st: Any, data: Any) -> list[str]:
    """Stop the run's helpers and close what is still this run's; a seat or workspace that a later
    run took is that run's to close. What this run had that may still be open, one line each."""
    left = []
    for pid in helpers(run):
        try:
            os.kill(pid, 15)
        except ProcessLookupError:
            pass
        except OSError as e:
            left.append(f"helper {pid}: {e}")
    try:
        roster = roster_of(data)
    except team.TeamError as e:
        return [*left, f"the seats: their roster cannot be read ({e})"]
    meta = data if isinstance(data, dict) else {}
    if roster is None:
        if meta.get("transport", "tmux") != "tmux":  # a cmux run's seats moved on: no tmux of it
            return left
        return left + close_marked(run, str(meta.get("tmux_socket") or "default"))
    if roster.transport == "cmux" and not roster.ssh:
        ws = meta.get("workspace_id") or meta.get("workspace")
        try:
            # the run that took this workspace last holds it; an older run's roster may still name it
            took = st.took_workspace() if ws else 0.0
            later = [p for p, t in st.other_workspaces().get(str(ws), []) if t > took and not orchestra.ended(p)]
            if later:
                left.append(f"cmux workspace {ws}: run {later[0].name} has it now, so it was left open")
            elif ws:
                close_workspace(str(ws))
        except (orchestra.OrchestraError, pg.PgError) as e:
            left.append(f"cmux workspace {ws}: {e}")
    elif roster.transport == "tmux":
        tmux = team.Tmux(roster.socket)
        ours, others, live = board.tmux_seats(run, {"tmux_socket": roster.socket})
        try:
            gone = "/" in roster.socket and not Path(roster.socket).exists()
            if ours is None and not gone:  # no tmux server there means nothing of this run runs there
                err = tmux.run("list-sessions").stderr
                gone = any(m in err for m in ("no server running", "error connecting to"))
                if not gone:
                    left += [f"tmux seat {a.tab}: tmux did not answer, so it may still be open" for a in roster.agents]
            for tab in ours or {}:
                # the session the seat was found in, whole, as a seat may open more windows in it and
                # its recorded pane may be gone; = keeps a name from matching a longer one (lane10)
                exact = f"={live[tab]}"
                r = tmux.run("kill-session", "-t", exact)
                if r.returncode != 0 and tmux.run("has-session", "-t", exact).returncode == 0:
                    left.append(f"tmux session {live[tab]} of {tab}: {r.stderr.strip()}")
        except team.TeamError as e:
            left.append(f"tmux seats: {e}")
            gone = False
        title = meta.get("lanes_workspace")
        try:
            if title and not others and (ours is not None or gone):
                ws = orchestra.find_workspace(orchestra.tree(), str(title))
                if ws:
                    close_workspace(str(ws.get("id") or ws.get("ref")))
        except (orchestra.OrchestraError, team.TeamError) as e:
            left.append(f"cmux workspace {title}: {e}")
    else:  # cmux-tui, or seats on another Mac over cmux ssh
        left.append(f"the seats' tabs ({roster.transport} on {roster.ssh or 'this machine'}): close them yourself")
    return left


def close_workspace(ws: str) -> None:
    """Close a workspace whose seats still run (--force), unpinning it first: cmux refuses to close a
    pinned one, and unpinning one that is not pinned does nothing."""
    orchestra.cmux("workspace-action", "--action", "unpin", "--workspace", ws)
    orchestra.cmux("close-workspace", "--workspace", ws, "--force")


def copy_file(src: Path, dst: Path, sums: dict[str, str], rel: str) -> None:
    """Copy one file, hashing the bytes as they are read."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    data = src.read_bytes()
    dst.write_bytes(data)
    sums[rel] = hashlib.sha256(data).hexdigest()


def copy_tree(src: Path, dst: Path, sums: dict[str, str], rel: str) -> None:
    """Copy the regular files under src: a link could lead anywhere on this machine."""
    if src.is_symlink() or not src.is_dir():
        return
    for p in sorted(src.rglob("*")):  # rglob does not go into a linked folder
        if p.is_file() and not p.is_symlink():
            r = p.relative_to(src)
            copy_file(p, dst / r, sums, f"{rel}/{r}")


def under_home(path: Path, home: Path | None = None) -> Path | None:
    home = (home or owner_home()).resolve()
    try:
        return path.resolve().relative_to(home)
    except ValueError:
        return None


def log_of(s: dict[str, str], run: Path) -> tuple[Path, Path | None]:
    """(home, log under it in a CLI's session folder) of a recorded session: in your home, or in a
    seat's own home beside the run (proxy.homes_of), which a seat sent to your CLI API proxy has (bin/proxied). Grok's
    unified host names no file, so its log is looked for by the session's id."""
    # a seat's home, or the folder holding the run's homes, that is a link could lead the copy elsewhere
    homes = proxy.homes_of(run)
    linked = homes.is_symlink() or homes.parent.is_symlink()
    seats = [] if linked else sorted(h for h in homes.glob("*") if h.is_dir() and not h.is_symlink())
    for home in (owner_home(), *seats):
        if s["transcript"]:
            rel = under_home(Path(s["transcript"]), home)
        else:
            pattern = f"*/agent-transcripts/{glob.escape(s['session_id'])}/*.jsonl"
            found = sorted((home / GROK_HOST / "projects").glob(pattern)) if s["session_id"] else []
            rel = under_home(found[0], home) if found else None
        if rel and any(r in rel.parents for r in LOGS):
            return home.resolve(), rel
    return owner_home().resolve(), None


def save(run: Path, part: Path, st: Any) -> tuple[dict[str, str], list[str], str | None, dict[str, list]]:
    """Copy the run into `part`: (file sums, sessions with no file to copy, orchestrator's newest
    session, each seat's copied sessions as {id, file, sha256})."""
    sums: dict[str, str] = {}
    missing, lead = [], None
    logs: dict[str, list[dict[str, str]]] = {}
    for s in st.sessions():
        if s["seat"] == "orchestrator":
            lead = s["session_id"]
        # Every path below comes from where the recorded one really leads, so no link can take the
        # copy out of the CLI's session folder
        src, rel = log_of(s, run)
        logs_root = next((r for r in LOGS if rel and r in rel.parents), None)
        if rel is None or logs_root is None or not (src / rel).is_file():
            missing.append(f"{s['seat']} {s['session_id']} {s['transcript'] or '(its CLI named no file)'}"
                           + ("" if not s["transcript"] or logs_root else " (not in a CLI's session folder)"))  # fmt: skip
            continue
        # Antigravity (brain/<id>/) and Grok (<cwd>/<id>/) keep the whole session in a folder of its
        # name, the log inside it; Claude keeps the log beside one, holding its subagents
        own = next((a for a in rel.parents if a.name == s["session_id"] and logs_root in a.parents), None)
        if own is not None:
            copy_tree(src / own, part / own, sums, str(own))
            if logs_root == GROK_HOST:
                rest = GROK_HOST / "sessions" / s["session_id"]
                if under_home(src / rest, src) == rest:  # no link on the way, as from a seat's own home
                    copy_tree(src / rest, part / rest, sums, str(rest))
        else:
            copy_file(src / rel, part / rel, sums, str(rel))
            copy_tree(src / rel.with_suffix(""), part / rel.with_suffix(""), sums, str(rel.with_suffix("")))
        logs.setdefault(s["seat"], []).append({"id": s["session_id"], "file": str(rel), "sha256": sums[str(rel)]})
    rel = under_home(run) or Path("run")
    for p in sorted(run.iterdir()):
        if p.name == SCRATCH or p.is_symlink():
            continue
        if p.is_file():
            copy_file(p, part / rel / p.name, sums, f"{rel}/{p.name}")
        else:
            copy_tree(p, part / rel / p.name, sums, f"{rel}/{p.name}")
    scrub(part, rel, sums, getattr(st, "dsn", None))
    if getattr(st, "pg", False):
        (part / "board").mkdir()
        for tbl in (*BOARD_TEAM, *BOARD_RUN):
            where = "team = :'team'" + ("" if tbl in BOARD_TEAM else " and run_id = :'run'")
            rows = pg.rows(st.dsn, f"select to_jsonb(t) as row from {tbl} t where {where}",
                           team=st.team, run=st.run_id)  # fmt: skip
            text = "".join(json.dumps(r["row"], ensure_ascii=False) + "\n" for r in rows)
            (part / "board" / f"{tbl}.jsonl").write_text(text)
            sums[f"board/{tbl}.jsonl"] = hashlib.sha256(text.encode()).hexdigest()
    return sums, missing, lead, logs


def scrub(part: Path, rel: Path, sums: dict[str, str], dsn: str | None) -> None:
    """Keep the store's address, which can hold a password, out of the copied run folder: store.json
    is left out, every JSON object there (lineup.json, and each lineup.<utc>.json a relaunch kept)
    loses its "store", and the run's own address is blanked in any other file that holds it."""
    for p in sorted((part / rel).rglob("*")):
        key = str(p.relative_to(part))
        if not p.is_file():
            continue
        if p.name == store.STORE_FILE:
            p.unlink()
            del sums[key]
            continue
        data = p.read_bytes()
        if p.suffix == ".json":
            try:
                held = json.loads(data)
            except ValueError:
                held = None
            if isinstance(held, dict) and "store" in held:
                del held["store"]
                data = (json.dumps(held, indent=2) + "\n").encode()
        if dsn and dsn.encode() in data:
            data = data.replace(dsn.encode(), b"<store address>")
        if data != p.read_bytes():
            p.write_bytes(data)
            sums[key] = hashlib.sha256(data).hexdigest()


def started_at(st: Any) -> str | None:
    """When the run started: its `runs` row on Postgres, else its first recorded session."""
    if getattr(st, "pg", False):
        got = pg.rows(st.dsn, "select started from runs where id = :'run'", run=st.run_id)
        return got[0]["started"] if got else None
    return min((str(s["started"]) for s in st.sessions() if s.get("started")), default=None)


def checked(part: Path, sums: dict[str, str]) -> None:
    """Every file in the copy is one that was read, with the bytes that were read."""
    found = {str(p.relative_to(part)) for p in part.rglob("*") if p.is_file()}
    if found != set(sums):
        raise Kept(f"the copy holds {len(found)} files and {len(sums)} were read")
    for rel, sha in sums.items():
        if hashlib.sha256((part / rel).read_bytes()).hexdigest() != sha:
            raise Kept(f"{rel} in the copy does not match what was read")


def cmd_end(run: Path) -> int:
    if os.environ.get("TEAM_SEAT"):
        raise team.TeamError("a seat ends the team with `team done`")
    run = run.resolve()
    if not run.is_dir():
        raise team.TeamError(f"run folder {run} is missing")
    time.sleep(float(os.environ.get("TEAM_END_WAIT") or 30))  # for the last words of whoever said so
    try:
        st = store.store_for(run)
        data = st.roster_data() or {}
    except (pg.PgError, OSError, ValueError) as e:
        tell(f"{run.name} could NOT be ended: its record cannot be read")
        raise team.TeamError(f"the run's record cannot be read: {e}")
    left = close(run, st, data)
    for x in left:
        say(run, f"team end: not closed: {x}")
    try:
        dest = keep(run, st, data, left)
    except (Kept, OSError, pg.PgError) as e:
        say(run, f"team end: {run.name} was NOT saved: {e}. Its logs are where the CLIs wrote them; "
                 "run `team end` again.")  # fmt: skip
        tell(f"{run.name} could NOT be saved. See {run}/locks/end.log")
        return 1
    convert(run, dest)
    why = publish(dest)
    if why:
        say(run, f"team end: {run.name} is saved, but was not published ({why}); run `team publish {dest}`")
    after_save(run, dest)
    tell(f"{run.name} is saved in {dest}" + (f"; {len(left)} things were not closed" if left else ""))
    return 1 if left else 0


def convert(run: Path, dest: Path) -> None:
    """AGENT_TEAM_CONVERT, when set (as a Rex lane's LANE_CONVERT): a command that turns a folder of
    session logs into ATIF, run on each CLI's log folder in the saved run, into atif/<that folder's
    path without dots and slashes>, its output in convert.log. The save stands whatever it does."""
    conv = os.environ.get("AGENT_TEAM_CONVERT")
    if not conv:
        return
    for logs in LOGS:
        if not (dest / logs).is_dir():
            continue
        out = dest / "atif" / str(logs).replace(".", "").replace("/", "")
        try:
            with (dest / "convert.log").open("a") as log:
                r = subprocess.run([*shlex.split(conv), str(dest / logs), "--all", "--out", str(out)],
                                   check=False, cwd="/", stdin=subprocess.DEVNULL, stdout=log, stderr=log)  # fmt: skip
        except (OSError, ValueError) as e:
            say(run, f"team end: could not convert {logs}: {e}")
            continue
        if r.returncode != 0:
            say(run, f"team end: could not convert {logs} (see convert.log in {dest})")


def publish(dest: Path) -> str | None:
    """Announce a saved run as a Rex lane's is: a row in the `saved` table of the psql database
    AGENT_TEAM_SAVED_DB names, whose trigger wakes whatever listens on run_saved (trace-to-skill).
    With AGENT_TEAM_PUBLISH, an ssh host, the run is first copied into that host's own folder of saved
    runs, moved into place in one rename as keep() does, and the row goes into that host's database.
    Both are read from the environment, else the repo's .env. Why it failed, or None."""
    db, host = proxy.value("AGENT_TEAM_SAVED_DB"), proxy.value("AGENT_TEAM_PUBLISH")
    lane, leaf = dest.parent.name, dest.name
    q = shlex.quote
    insert = "insert into saved (vm, lane, folder) values (:'vm', :'lane', :'folder')"

    def row(psql: str) -> list[str]:  # the shell line that writes the row for the run at $to, if there is a database
        vm = socket.gethostname().split(".")[0]
        return [f"echo {q(insert)} | {psql} -XqAt -v ON_ERROR_STOP=1 -v vm={q(vm)} -v lane={q(lane)} "
                f"-v folder=\"$to\" -d {q(db)}"] if db else []  # fmt: skip

    def step(argv: list[str]) -> tuple[str | None, str]:  # (why it failed, or None; what it printed)
        try:
            r = subprocess.run(argv, check=False, cwd="/", stdin=subprocess.DEVNULL, capture_output=True, text=True)
        except OSError as e:
            return f"{argv[0]} could not run: {e}", ""
        if r.returncode != 0:
            return f"{argv[0]} failed: {(r.stderr.strip().splitlines() or [f'exit status {r.returncode}'])[-1]}", ""
        return None, r.stdout

    if not host:
        if not db:
            return None
        psql = " ".join(map(q, shlex.split(os.environ.get("AGENT_TEAM_PSQL") or "psql")))
        return step(["/bin/sh", "-c", " && ".join([f"to={q(str(dest))}", *row(psql)])])[0]
    to = f".local/share/agent-team-runs/{lane}"
    part, there = f"{to}/.publishing-{leaf}", f"{to}/{leaf}"
    ssh = ["ssh", "-o", "BatchMode=yes", host]
    # a run already there (a retry after its row failed) is announced again, never copied again
    why, out = step([*ssh, f"cd && mkdir -p {q(to)} && if [ -e {q(there)} ]; then echo there; fi"])
    if why:
        return why
    place = [] if out.strip() == "there" else [f"mv {q(part)} {q(there)}"]
    if place:
        why = step(["rsync", "-a", "-e", "ssh -o BatchMode=yes", f"{dest}/", f"{host}:{part}/"])[0]
        if why:
            return why
    # the host's login shell finds its psql: its own AGENT_TEAM_PSQL, as on a Mac whose Postgres is not linked
    script = " && ".join(["cd", *place, f'to="$HOME"/{q(there)}', *row('${AGENT_TEAM_PSQL:-psql}')])
    return step([*ssh, 'exec "$SHELL" -lc ' + q(script)])[0]


def cmd_publish(folder: str) -> int:
    """`team publish FOLDER`: announce a saved run again, after a publish that failed."""
    dest = Path(folder).absolute()
    if not (dest / "DONE").is_file():
        raise team.TeamError(f"{dest} is not a saved run (it has no DONE)")
    if not (proxy.value("AGENT_TEAM_SAVED_DB") or proxy.value("AGENT_TEAM_PUBLISH")):
        raise team.TeamError("nowhere to publish: set AGENT_TEAM_SAVED_DB or AGENT_TEAM_PUBLISH in the repo's .env")
    why = publish(dest)
    if why:
        raise team.TeamError(f"{dest.parent.name}/{dest.name} was not published: {why}")
    print(f"Published {dest.parent.name}/{dest.name}")
    return 0


def after_save(run: Path, dest: Path) -> None:
    """AGENT_TEAM_AFTER_SAVE, when set, with the saved folder last; the save stands whatever it does."""
    after = os.environ.get("AGENT_TEAM_AFTER_SAVE")
    if not after:
        return
    try:
        r = subprocess.run([*shlex.split(after), str(dest)], check=False, cwd="/", stdin=subprocess.DEVNULL)
    except (OSError, ValueError) as e:
        say(run, f"team end: AGENT_TEAM_AFTER_SAVE could not run: {e}")
        return
    if r.returncode != 0:
        say(run, f"team end: AGENT_TEAM_AFTER_SAVE exited {r.returncode}")


def keep(run: Path, st: Any, data: Any, left: list[str]) -> Path:
    """Save the run, checked, in its lane's folder, with DONE written last; the folder it went to.
    The copy is made in a folder of its own beside the saved runs and moved into place in one rename,
    which a folder already there refuses; a copy that does not get there is removed."""
    root = saved_root()
    old = os.umask(0o077)
    part = None
    try:
        root.mkdir(parents=True, exist_ok=True)
        part = Path(tempfile.mkdtemp(prefix=f".unchecked-{run.name}.", dir=root))
        sums, missing, lead, logs = save(run, part, st)
        if missing:
            (part / "missing-sessions").write_text("".join(f"{m}\n" for m in missing))
            sums["missing-sessions"] = hashlib.sha256((part / "missing-sessions").read_bytes()).hexdigest()
        name = saved_team(run, st)
        at = datetime.now().astimezone()
        leaf = f"{at:%Y-%m-%d-%H%M%S}-{lead[:8] if lead else run.name[-8:]}"
        for piece in (name, leaf):  # each one folder under the root, never a way out of it
            if not piece or Path(piece).name != piece or piece in (".", ".."):
                raise Kept(f"{piece!r} cannot name a folder of saved runs")
        try:
            roster = roster_of(data)
        except team.TeamError:
            roster = None
        agents = roster.agents if roster else []
        seats = [{"seat": a.tab, "cli": a.harness or None, "model": a.model or None, "sessions": logs.get(a.tab, [])}
                 for a in agents]  # fmt: skip
        seats += [{"seat": tab, "cli": None, "model": None, "sessions": s}
                  for tab, s in logs.items() if tab not in {a.tab for a in agents}]  # fmt: skip
        info = {
            "workflow": name, "lane": name, "run": run.name, "session": lead,
            "host": socket.gethostname().split(".")[0], "repo": data.get("dir") if isinstance(data, dict) else None,
            "store": {"team": st.team, "run": st.run_id} if getattr(st, "pg", False) else None,
            "started_at": started_at(st), "saved_at": at.isoformat(timespec="seconds"), "seats": seats,
            "not_closed": left,  # what was still open when this was copied: its logs may have gone on
            # the issue as copied, so the scrub has kept the store's address out of it
            "commits": commits.for_save(run), "issue": issue_of(part / (under_home(run) or Path("run"))),
        }  # fmt: skip
        (part / "run.json").write_text(json.dumps(info, indent=2) + "\n")
        sums["run.json"] = hashlib.sha256((part / "run.json").read_bytes()).hexdigest()
        (part / "files.sha256").write_text("".join(f"{s}  {r}\n" for r, s in sorted(sums.items())))
        checked(part, {**sums, "files.sha256": hashlib.sha256((part / "files.sha256").read_bytes()).hexdigest()})
        (part / "DONE").write_text(at.isoformat(timespec="seconds") + "\n")  # last: a reader takes only a run with it
        dest = root / name / leaf
        dest.parent.mkdir(exist_ok=True)
        try:
            part.rename(dest)  # two ends at once: the second finds the first's folder, never empty
        except OSError as e:
            raise Kept(f"{dest} is already there") if dest.exists() else e
        part = None
    finally:
        os.umask(old)
        if part is not None:
            shutil.rmtree(part, ignore_errors=True)
    print(f"Saved {name} in {dest}: {len(sums)} files, all checked"
          + (f"; {len(missing)} sessions had no file to copy (missing-sessions)" if missing else ""))  # fmt: skip
    return dest
