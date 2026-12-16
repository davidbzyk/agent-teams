#!/usr/bin/env python3
"""Start the issue lanes on this Mac: `cmux local-tmux start <seat>` for each seat, so cmux opens
one tab per seat in a lanes workspace. Run it from a terminal inside this Mac's cmux (an ssh shell
is refused):

  python3 lanes_up.py [--lineup FILE] [--dir DIR] [--runs-root ROOT] [--run NAME]
                      [--workspace TITLE] [--fresh] [--roster] [--dry-run]

For each seat (orchestrator, lane1, ..., watch, and board) it runs `cmux local-tmux start <seat>
--cwd <repo>` aimed at the lanes workspace (created when missing). cmux creates that local-tmux
session and opens a tab attached to it, or reuses the session and its tab when they already
exist; the tab is named after the seat. The seat's start line is typed only into a session that
was not running before. local-tmux sessions live on cmux's own tmux server, so they keep running
when a tab closes or cmux quits; running this again reopens the missing tabs. --fresh closes the
seats' sessions and the lanes workspace first, which ends those seats, and starts the lineup in a
new run folder (the old one is kept).

The record is the Postgres database the lineup's `store` names, as the Mac team's is (agent-team's
launch/mac --setup-db makes it); a lineup without one keeps its record in the run folder's files.
The run's roster has transport `tmux` on that server's socket, so `team send` reaches a seat by
its session name. --roster starts, types and closes nothing: it writes the roster for seats that
were started by hand (each a local-tmux session named after its seat), so the orchestrator knows
its team. The board session also serves the live board, with its comment boxes, on this Mac's
tailnet address (127.0.0.1 without Tailscale), so http://<this Mac>:8799/ opens it from your other
machines on the tailnet. A file run's is http://<this Mac>:8799/board.html.
--agent-team prints the agent-team plugin folder these lanes run on, and exits.

To watch the seats from another Mac, run this there, inside its cmux:

  python3 lanes_up.py --view-from mac1 [--workspace TITLE] [--dry-run]

It lists the seats running on mac1 over ssh and opens a workspace here (`Issue Lanes (mac1)`,
so lanes running on this Mac keep theirs) with a tab per running seat, each `ssh -t mac1 cmux
local-tmux attach <seat> --headless`, and the board page in the
board tab when mac1 serves it. It starts, types into and closes no seat, so closing these tabs
only detaches them; a rerun replaces the view, e.g. after this Mac restarts. Seats are started
on their own Mac, where they have its logins.

A lineup may set `sessions`, a prefix for its session names ("triage-" gives triage-orchestrator;
the tab stays `orchestrator`), and `board_port`, the port its board is served on. A second team
on the same Mac needs both, since every local-tmux session lives on the one server.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterable
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
LINEUP = HERE.parent / "lineups" / "lanes.json"


def agent_team() -> Path:
    """The agent-team plugin these lanes run on: $AGENT_TEAM_DIR when set, else the sibling
    plugin of a checkout (plugins/agent-team beside plugins/issue-lanes), else the newest
    agent-team in the same plugin cache (<marketplace>/agent-team/<version> beside
    <marketplace>/issue-lanes/<version>)."""
    found = os.environ.get("AGENT_TEAM_DIR")
    if found:
        return Path(found).expanduser().resolve()
    plugin = HERE.parent
    if (plugin.parent / "agent-team" / "scripts" / "orchestra.py").exists():
        return plugin.parent / "agent-team"
    cached = [p.parents[1] for p in plugin.parent.parent.glob("agent-team/*/scripts/orchestra.py")]
    if cached:
        return max(cached, key=lambda p: p.stat().st_mtime)
    sys.exit(
        "lanes_up.py: agent-team not found; install the agent-team plugin beside issue-lanes, "
        "or set AGENT_TEAM_DIR to its folder"
    )


AGENT_TEAM = agent_team()
sys.path.insert(0, str(AGENT_TEAM / "scripts"))
import orchestra
import store
import team

RUNS = os.environ.get("TEAM_RUNS_ROOT") or "~/.local/state/agent-team/lanes/runs"
CMUX_APP = "/Applications/cmux.app/Contents/Resources/bin/cmux"
# cmux opens a local-tmux tab next to the caller, which it reads from these
CALLER_ENV = ("CMUX_SURFACE_ID", "CMUX_PANEL_ID")
TAILSCALE = ("tailscale", "/Applications/Tailscale.app/Contents/MacOS/Tailscale")
BOARD_PORT = 8799
RECORDED = (
    "cli",
    "model",
    "reasoning",
    "model_window",
    "command",
)  # what a seat was started with
Error = orchestra.OrchestraError


def run_cmd(
    argv: list[str], env: dict[str, str] | None = None
) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            argv,
            capture_output=True,
            text=True,
            check=False,
            env={**(env or os.environ), "CMUX_QUIET": "1"},
        )
    except FileNotFoundError:
        raise Error(f"not found: {argv[0]}")


def why(r: subprocess.CompletedProcess) -> str:
    return (r.stderr or r.stdout).strip()[-200:]


def close_workspace(cm: list[str], ref: str) -> subprocess.CompletedProcess:
    """Close a workspace whose tabs still run (--force), unpinning it first: cmux refuses to close
    a pinned one, and unpinning one that is not pinned does nothing."""
    run_cmd([*cm, "workspace-action", "--action", "unpin", "--workspace", ref])
    return run_cmd([*cm, "close-workspace", "--workspace", ref, "--force"])


def cmux_cli() -> list[str] | None:
    found = os.environ.get("LANES_CMUX") or (
        CMUX_APP if Path(CMUX_APP).exists() else shutil.which("cmux")
    )
    return shlex.split(found) if found else None


def host_tag() -> str:
    """Ends a new run's name, so two Macs filing runs into one synced folder never collide."""
    name = os.environ.get("LANES_HOST") or socket.gethostname().split(".")[0]
    return team.safe_name(name.lower()) or "mac"


class Lanes:
    """The seats' local-tmux sessions, one per tab, named after the tab. A lineup's `sessions`
    prefix goes before each session name (the tab keeps the plain seat name), so two teams on one
    Mac, which share cmux's one tmux server, never take each other's `orchestrator` or `board`."""

    def __init__(self, cmux: list[str], tabs: list[str], prefix: str = ""):
        self.cmux, self.tabs, self.prefix = cmux, tabs, prefix
        self.socket: str | None = None
        self.dead: set[str] = set()  # tabs whose session's registry row outlived it

    def name(self, tab: str) -> str:
        return self.prefix + tab

    def sessions(self, also: Iterable[str] = ()) -> set[str]:
        """The tabs whose session is live, of the lineup's and `also`'s."""
        r = run_cmd([*self.cmux, "local-tmux", "list", "--json"])
        if r.returncode != 0:
            raise Error(f"cmux local-tmux list: {why(r)}")
        try:
            data = json.loads(r.stdout or "{}")
        except ValueError:
            raise Error(f"cmux local-tmux list gave no JSON: {r.stdout[:160]}")
        self.socket = data.get("socket_path") or self.socket
        rows = [s for s in data.get("sessions") or [] if isinstance(s, dict)]
        live = {str(s.get("session_name")) for s in rows if s.get("live")}
        dead = {str(s.get("session_name")) for s in rows if not s.get("live")} - live
        self.dead = {t for t in self.tabs if self.name(t) in dead}
        return {t for t in [*self.tabs, *also] if self.name(t) in live}

    def prune_dead(self) -> None:
        """A Mac restart leaves each seat's registry row behind with no session, and cmux
        then refuses to start that name again ("session identity changed"). `cleanup
        --prune` removes only rows whose session is gone, so no running seat is touched."""
        if not self.dead:
            return
        r = run_cmd([*self.cmux, "local-tmux", "cleanup", "--prune"])
        if r.returncode != 0:
            raise Error(f"cmux local-tmux cleanup --prune: {why(r)}")
        print(
            f"removed dead sessions left from before a restart: {', '.join(sorted(self.dead))}",
            file=sys.stderr,
        )
        self.dead = set()

    def start_argv(self, tab: str, cwd: Path) -> list[str]:
        return [*self.cmux, "local-tmux", "start", self.name(tab), "--cwd", str(cwd)]

    def start(self, tab: str, cwd: Path, workspace_id: str) -> None:
        """`cmux local-tmux start <tab>` in the lanes workspace: cmux opens (or reuses) the
        session's tab there, which is then named after the seat."""
        env = {k: v for k, v in os.environ.items() if k not in CALLER_ENV}
        env.update(CMUX_WORKSPACE_ID=workspace_id, CMUX_TAB_ID=workspace_id)
        r = run_cmd(self.start_argv(tab, cwd), env)
        if r.returncode != 0:
            raise Error(f"cmux local-tmux start {tab}: {why(r)}")
        found = re.search(r"\bsurface=(\S+)", r.stdout)
        if found:
            run_cmd([*self.cmux, "rename-tab", "--surface", found.group(1), tab])

    def close(self, tab: str) -> None:
        r = run_cmd([*self.cmux, "local-tmux", "close", self.name(tab)])
        if r.returncode != 0:
            raise Error(f"cmux local-tmux close {tab}: {why(r)}")

    def tmux(self) -> list[str]:
        exe = (
            os.environ.get("LANES_TMUX")
            or shutil.which("tmux")
            or "/opt/homebrew/bin/tmux"
        )
        return [*shlex.split(exe), "-S", str(self.socket)]

    def born(self, tab: str) -> str:
        """When the tab's session was created, which tells a restarted seat from one left
        running. Empty when tmux can't say."""
        if not self.socket:
            return ""
        fmt = "#{session_created}"
        target = f"={self.name(tab)}:"
        r = run_cmd([*self.tmux(), "display-message", "-p", "-t", target, fmt])
        return r.stdout.strip() if r.returncode == 0 else ""

    def type_line(self, tab: str, line: str) -> None:
        if not self.socket:
            raise Error("cmux local-tmux named no tmux socket")
        for keys in (["-l", "--", line], ["Enter"]):
            argv = [*self.tmux(), "send-keys", "-t", self.name(tab)]
            r = run_cmd([*argv, *keys])
            if r.returncode != 0:
                raise Error(f"tmux send-keys {tab}: {why(r)}")


def pick_run(root: Path, name: str | None, title: str, tag: str, opts: dict[str, Any]) -> Path:
    """The named run, else the newest run of this workspace's lanes unless its team ended, else a new
    one. One on files is found too when the lineup has a `store`, for the launcher to refuse."""
    if name:
        return root / team.safe_name(name)

    def going(run: Path | None) -> Path | None:
        return run if run and not orchestra.ended(run) else None

    if dsn := opts["store"]:
        return going(store.run_for_lanes(dsn, opts["team"], title, root)) or going(on_files(root, title)) or new_name(root, tag, opts)
    return going(on_files(root, title)) or new_name(root, tag, opts)


def recorded_on(opts: dict[str, Any], born: dict[str, Any]) -> set[Path]:
    """The runs whose rosters hold a running session (`born`: tab -> when it started, which tells it
    from an older session of that name). A seat is on one run at a time."""
    return {
        Path(r["scratch"]).resolve()
        for r in store.seat_runs(opts["store"], opts["team"])
        if born.get(r["tab"]) and (r["body"] or {}).get("tmux_session_created") == born[r["tab"]]
    }


def on_files(root: Path, title: str) -> Path | None:
    """The newest run of this workspace's lanes that keeps its roster in a file."""
    rosters = sorted(
        root.glob("*/agents.json"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    for p in rosters:
        try:
            data = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("lanes_workspace") == title:
            return p.parent
    return None


def new_name(root: Path, tag: str, opts: dict[str, Any]) -> Path:
    taken = store.run_ids(opts["store"]) if opts["store"] else frozenset()
    return orchestra.pick_run(root, None, None, tag, taken=taken)


def prepare_run(run: Path, raw: bytes, opts: dict[str, Any], workdir: Path | None = None) -> None:
    """The run's folder and what belongs in it; a new run of a lineup with a `store` is a Postgres
    run. With `workdir`, before any seat starts, where its repo starts (commits.py)."""
    if (dsn := opts["store"]) and not run.exists():
        lock = orchestra.teamrun.STATE / opts["team"] / "board.lock"
        store.new_run(run, dsn, opts["team"], run.name, lock, {"transport": "tmux", "run": run.name})
    orchestra.prepare_run(run, raw, opts["templates"], opts["paths"], workdir)


def cmux_tree(cm: list[str]) -> dict[str, Any]:
    t = run_cmd([*cm, "tree", "--all", "--json"])
    try:
        tree = json.loads(t.stdout) if t.returncode == 0 else None
    except ValueError:
        tree = None
    if not isinstance(tree, dict):
        raise Error(f"cmux is not reachable here (run this inside cmux): {why(t)}")
    return tree


def lanes_workspace(cm: list[str], title: str, cwd: Path) -> tuple[str, list[str]]:
    """The lanes workspace's id, made when missing, and the refs of the blank tab a new
    workspace comes with, to close once the seats' tabs are open."""
    ws = orchestra.find_workspace(cmux_tree(cm), title)
    blank: list[str] = []
    if not ws:
        r = run_cmd(
            [*cm, "workspace", "create", "--name", title, "--cwd", str(cwd),
             "--focus", "false"]
        )  # fmt: skip
        if r.returncode != 0:
            raise Error(f"cmux workspace create failed: {why(r)}")
        for _ in range(20):  # the tree lists a new workspace a moment after create
            ws = orchestra.find_workspace(cmux_tree(cm), title)
            if ws:
                break
            time.sleep(0.25)
        else:
            raise Error(f"cmux made no {title!r} workspace")
        blank = [str(s["ref"]) for s in orchestra.tabs_of(ws).values()]
    if not ws.get("id"):
        raise Error(f"cmux tree gave no id for the {title!r} workspace")
    return str(ws["id"]), blank


def tailnet() -> tuple[str, ...] | None:
    """This Mac's tailnet IPv4, the name other Macs reach it by and its `tailscale`, or None
    without Tailscale."""
    found = os.environ.get("LANES_TAILSCALE")
    for cand in [found] if found else TAILSCALE:
        exe = shutil.which(cand) or (cand if Path(cand).exists() else None)
        if not exe:
            continue
        r = subprocess.run(
            [exe, "status", "--json"], capture_output=True, text=True, check=False
        )
        try:
            me = json.loads(r.stdout)["Self"]
        except (ValueError, KeyError, TypeError):
            continue
        ips = [ip for ip in me.get("TailscaleIPs") or [] if "." in ip]
        if ips:
            return ips[0], (me.get("DNSName") or "").rstrip(".") or ips[0], exe
    return None


PORT = {"lineup": 0}  # a lineup's own `board_port`, set once it is read


def board_port() -> int:
    return int(os.environ.get("LANES_BOARD_PORT") or PORT["lineup"] or BOARD_PORT)


def team_settings(lineup: Path, raw: bytes) -> str:
    """The lineup's `sessions` prefix ("" without one); also notes its `board_port`."""
    data = json.loads(raw)
    data = data if isinstance(data, dict) else {}
    prefix, port = data.get("sessions", ""), data.get("board_port", 0)
    if not isinstance(prefix, str) or (
        prefix and not re.fullmatch(r"[A-Za-z][\w-]{0,15}", prefix)
    ):
        raise Error(f'{lineup}: `sessions` must be a short name such as "triage-"')
    if not isinstance(port, int) or isinstance(port, bool) or not 0 <= port < 65536:
        raise Error(f"{lineup}: `board_port` must be a port number")
    PORT["lineup"] = port
    return prefix


def board_line(run: Path, web: tuple[str, ...] | None, live: bool) -> str:
    """The board session's line: serve the board on the tailnet address only (so your other
    machines on the tailnet can open it; it ends with the session), then `board.py show` every
    15 s. A Postgres run's is the live board (`live`), served to this Mac alone without a tailnet;
    a file run's is its folder."""
    show = orchestra.remote_board_line(run, [sys.executable])
    port = str(board_port())
    if live:
        # it asks tailscale who posts a comment, and the app's is on nobody's PATH
        asks = ["env", f"BOARD_TAILSCALE={shlex.quote(web[2])}"] if web else []
        server = [sys.executable, str(AGENT_TEAM / "scripts" / "board_server.py"), "--run", str(run)]
        serve = [*asks, *server, "--bind", web[0] if web else "127.0.0.1", "--port", port]
    elif web:
        serve = [sys.executable, "-m", "http.server", port, "--bind", web[0], "--directory", str(run)]
    else:
        return show
    return f"{shlex.join(serve)} >/dev/null 2>&1 & {show}"


def board_page(web: tuple[str, ...] | None, live: bool) -> str | None:
    if live:
        return f"http://{web[1] if web else '127.0.0.1'}:{board_port()}/"
    return f"http://{web[1]}:{board_port()}/board.html" if web else None


def page_answers(page: str) -> bool:
    try:
        with urllib.request.urlopen(page, timeout=3) as r:
            return r.status == 200
    except (OSError, ValueError):
        return False


def roster(
    run: Path, lanes: Lanes, workdir: Path, title: str, seats: list[dict], have: set
) -> dict[str, Any]:
    return {
        "run": run.name,
        "transport": "tmux",
        "tmux_socket": lanes.socket,
        "lanes_workspace": title,
        "dir": str(workdir),
        "agents": {
            s["tab"]: {
                "tmux_target": lanes.name(s["tab"]),
                "tmux_session_created": lanes.born(s["tab"]),
                "role": s["role"],
                "cli": s["cli"],
                "model": s["model"],
                "reasoning": s["reasoning"],
                "model_window": s["model_window"],
                "command": s["command"],
            }
            for s in seats
            if s["tab"] in have
        },
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--lineup", default=str(LINEUP))
    p.add_argument(
        "--dir", default=os.getcwd(), help="the repo every seat starts in (default: here)"
    )
    p.add_argument("--runs-root", default=RUNS)
    p.add_argument("--run", help="the run folder's name (default: these lanes' run)")
    p.add_argument(
        "--workspace", help="the cmux workspace title (default: the lineup's)"
    )
    p.add_argument(
        "--fresh",
        action="store_true",
        help="close the seats' sessions first and start the lineup in a new run folder",
    )
    p.add_argument(
        "--roster",
        action="store_true",
        help="start nothing: write the run's roster from the seats already running",
    )
    p.add_argument(
        "--agent-team",
        action="store_true",
        help="print the agent-team plugin folder these lanes run on, and exit",
    )
    p.add_argument(
        "--view-from",
        metavar="HOST",
        help="start nothing: open tabs here attached over ssh to the seats running on HOST",
    )
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    if a.agent_team:
        print(AGENT_TEAM)
        return 0
    try:
        return view_from(a) if a.view_from else up(a)
    except (Error, team.TeamError, store.pg.PgError) as e:
        print(f"lanes_up: {e}", file=sys.stderr)
        return 2


def up(a: argparse.Namespace) -> int:
    lineup = Path(a.lineup).expanduser().resolve()
    raw, seats = orchestra.load_lineup(lineup)
    opts = orchestra.lineup_options(lineup, raw)
    title = a.workspace or opts["workspace"] or "Lanes"
    workdir = Path(a.dir).expanduser().resolve()
    if not workdir.is_dir():
        raise Error(f"--dir {workdir} is not a directory")
    missing = sorted({s["cli"] for s in seats if not shutil.which(s["cli"])})
    if missing:
        raise Error(f"not on PATH: {', '.join(missing)}")
    cm = cmux_cli()
    if not cm:
        raise Error(f"cmux not found (looked for {CMUX_APP} and cmux on PATH)")
    if a.roster and a.fresh:
        raise Error("--roster starts and closes nothing, so it can't be --fresh")
    # CMUX_SOCKET_PATH is set inside cmux; --roster starts nothing, so it runs anywhere
    if not (a.dry_run or a.roster) and not os.environ.get("CMUX_SOCKET_PATH"):
        raise Error(
            "run this in a terminal inside this Mac's cmux: cmux refuses a seat started "
            "from anywhere else, such as an ssh shell"
        )
    tabs = [s["tab"] for s in seats] + [orchestra.BOARD_TAB]
    lanes = Lanes(cm, tabs, team_settings(lineup, raw))
    root = Path(a.runs_root).expanduser().resolve()
    have = lanes.sessions()
    # the run first: --fresh ends no seat when the database doesn't answer or won't take the run
    if a.fresh and not a.run:
        run = new_name(root, host_tag(), opts)
    else:
        run = pick_run(root, a.run, title, host_tag(), opts)
    live = bool(opts["store"])
    taken = store.run_ids(opts["store"]) if live else set()  # the database answers before a seat is closed
    if live and run.exists() and not store.store_for(run).pg:
        raise Error(
            f"{run.name} keeps its record in files; --fresh without --run starts one on Postgres"
        )
    if live and not run.exists() and run.name in taken:
        raise Error(f"run {run.name} is already in the database; pass another --run")
    before = orchestra.roster_agents(run) if run.exists() else {}
    # a recorded seat the lineup no longer lists is still this team's session while it runs:
    # --fresh ends it with the rest, and a top-up names it
    left = lanes.sessions(before) - set(tabs)
    if a.fresh:
        if not a.dry_run:
            prepare_run(run, raw, opts, workdir)  # made, in the database too, before a seat is ended
            for tab in sorted(have | left):  # closing a session ends its seat
                lanes.close(tab)
            old = orchestra.find_workspace(cmux_tree(cm), title)
            if old:  # it held only the ended seats' tabs
                close_workspace(cm, str(old["ref"]))
        have, left = set(), set()
    web = tailnet()
    page = board_page(web, live)
    if (
        a.roster
    ):  # records what runs now: an older roster (other names, models) is replaced
        return write_hand_roster(
            a, run, raw, opts, lanes, workdir, title, seats, have, web
        )
    orchestra.refuse_changed_seats(before, seats, have | left)
    lines = {
        s["tab"]: orchestra.launch_line(s, run) for s in seats if s["tab"] not in have
    }
    if orchestra.BOARD_TAB not in have:
        lines[orchestra.BOARD_TAB] = board_line(run, web, live)
    # its roster would take their seats from the run they are on, which may be under another root;
    # seats no run records (their roster write failed) are this run's to record
    on = recorded_on(opts, {t: lanes.born(t) for t in have}) if live and have else set()
    if live and have and (not run.exists() or (on and on != {run.resolve()})):
        raise Error(
            f"{len(have)} seats are running on another run: --fresh ends them and starts every seat"
            f" on {run.name}, or pass that run's --run and --runs-root"
        )

    if a.dry_run:
        print(run)
        print(f"workspace {title!r}, every seat in {workdir}")
        if lanes.dead:
            print(f"  first removes dead sessions: {', '.join(sorted(lanes.dead))}")
        for tab in tabs:
            print(f"  {tab}: {shlex.join(lanes.start_argv(tab, workdir))}")
            print(
                f"      then types: {lines[tab]}" if tab in lines else "      running"
            )
        return 0

    prepare_run(run, raw, opts, workdir)
    lanes.prune_dead()
    ws_id, blank = lanes_workspace(cm, title, workdir)
    for tab in tabs:
        print(f"starting {tab}", file=sys.stderr, flush=True)  # about a second each
        lanes.start(tab, workdir, ws_id)
    for ref in blank:  # the empty tab a new workspace comes with
        run_cmd([*cm, "close-surface", "--surface", ref])
    now = lanes.sessions()
    typed = [tab for tab in lines if tab in now]
    if typed:
        time.sleep(float(os.environ.get("LANES_PAUSE") or 1.0))  # let new shells start
    for tab in typed:
        lanes.type_line(tab, lines[tab])
    kept = orchestra.write_roster(run, roster(run, lanes, workdir, title, seats, now))
    orchestra.refresh_board(run)
    orchestra.start_watch(run)
    print(run)
    print(
        f"workspace {title!r}: started {len(typed)}, {len(now) - len(typed)} were running"
    )
    if kept:
        print(f"roster changed: the old one is kept as {kept}")
    if page:
        print(f"board page{' from any Mac on the tailnet' if web else ''}: {page}")
    print(
        team.table(
            ["session", "state"], [[t, "live" if t in now else "MISSING"] for t in tabs]
        )
    )
    gone = [t for t in tabs if t not in now]
    if gone:
        print(f"no session: {', '.join(gone)}", file=sys.stderr)
        return 1
    return 0


def ssh_hostname(ssh: list[str], host: str) -> str:
    """The name ssh resolves HOST to (its tailnet name), for the board page's URL."""
    r = run_cmd([*ssh, "-G", host])
    found = (ln.split() for ln in r.stdout.splitlines())
    return next((f[1] for f in found if len(f) == 2 and f[0] == "hostname"), host)


def view_from(a: argparse.Namespace) -> int:
    """--view-from HOST: a workspace on this Mac with a tab per seat running on HOST, attached
    over ssh. No seat is started, typed into or closed."""
    if a.fresh or a.roster:
        raise Error("--view-from only attaches, so it can't be --fresh or --roster")
    lineup = Path(a.lineup).expanduser().resolve()
    raw, seats = orchestra.load_lineup(lineup)
    host = a.view_from
    # its own name, so a rerun replaces only the view, never lanes running on this Mac
    opts = orchestra.lineup_options(lineup, raw)
    title = a.workspace or f"{opts['workspace'] or 'Lanes'} ({host})"
    ssh = shlex.split(os.environ.get("LANES_SSH") or "ssh")
    remote = os.environ.get("LANES_REMOTE_CMUX") or CMUX_APP
    tabs = [s["tab"] for s in seats] + [orchestra.BOARD_TAB]
    lanes = Lanes([*ssh, "-o", "BatchMode=yes", host, remote], tabs, team_settings(lineup, raw))
    have = lanes.sessions()
    if not have:
        raise Error(
            f"no seat of this lineup is running on {host} ({', '.join(tabs)}): "
            "start them there first"
        )
    name = ssh_hostname(ssh, host)
    page = board_page((name, name), bool(opts["store"]))
    surfaces: list[dict[str, Any]] = []
    for tab in [t for t in tabs if t in have]:
        if tab == orchestra.BOARD_TAB and page_answers(page):
            surfaces.append({"type": "browser", "name": tab, "url": page})
            continue
        attach = shlex.join([remote, "local-tmux", "attach", lanes.name(tab), "--headless"])
        surfaces.append(
            {
                "type": "terminal",
                "name": tab,
                "command": shlex.join([*ssh, "-t", host, attach]),
                "focus": tab == "orchestrator",
            }
        )
    if a.dry_run:
        print(f"workspace {title!r} on this Mac, attached to {host}")
        for s in surfaces:
            print(f"  {s['name']}: {s.get('command') or s.get('url')}")
    else:
        cm = cmux_cli()
        if not cm:
            raise Error(f"cmux not found (looked for {CMUX_APP} and cmux on PATH)")
        old = orchestra.find_workspace(cmux_tree(cm), title)
        if old:  # an older view: its tabs only attach, so closing it ends no seat
            c = close_workspace(cm, str(old["ref"]))
            if c.returncode != 0:
                raise Error(f"could not replace the open {title!r} view: {why(c)}")
        layout = json.dumps({"pane": {"surfaces": surfaces}})
        r = run_cmd(
            [*cm, "workspace", "create", "--name", title, "--cwd", str(Path.home()),
             "--layout", layout, "--focus", "false"]
        )  # fmt: skip
        if r.returncode != 0:
            raise Error(f"cmux workspace create failed: {why(r)}")
        print(f"{'replaced' if old else 'opened'} {title!r}: a tab per seat running on {host}")
    gone = [t for t in tabs if t not in have]
    if gone:
        print(f"not running on {host}: {', '.join(gone)}", file=sys.stderr)
        return 1
    return 0


def write_hand_roster(
    a: argparse.Namespace,
    run: Path,
    raw: bytes,
    opts: dict[str, Any],
    lanes: Lanes,
    workdir: Path,
    title: str,
    seats: list[dict],
    have: set[str],
    web: tuple[str, ...] | None,
) -> int:
    """--roster: the run's roster for seats started by hand. No seat is started, typed into or
    closed."""
    tabs = [s["tab"] for s in seats] + [orchestra.BOARD_TAB]
    if not have:
        raise Error(
            f"no seat of this lineup is running here; each seat is a local-tmux session "
            f"named after it ({', '.join(lanes.name(t) for t in tabs)})"
        )
    if a.dry_run:
        print(run)
        print(f"roster would list: {' '.join(t for t in tabs if t in have)}")
        return 0
    before = orchestra.roster_agents(run)
    prepare_run(run, raw, opts)
    new = roster(run, lanes, workdir, title, seats, have)
    held = []
    for tab, seat in new["agents"].items():
        # A seat this run already recorded on this very session (same creation time) keeps its
        # recorded model: it was not restarted, so a lineup changed since does not describe it.
        old = before.get(tab)
        if (
            isinstance(old, dict)
            and old.get("tmux_session_created")
            and old.get("tmux_session_created") == seat["tmux_session_created"]
            and old.get("command")
            and (old.get("command"), old.get("model"))
            != (seat["command"], seat["model"])
        ):
            held.append(f"{tab} ({old.get('model')}, the lineup has {seat['model']})")
            seat.update({k: old.get(k) for k in RECORDED})
    kept = orchestra.write_roster(run, new)
    orchestra.refresh_board(run)
    print(run)
    print(f"roster: {' '.join(t for t in tabs if t in have)}")
    if held:
        print(f"kept the model each was started with: {', '.join(held)}")
        print(
            "  a seat takes the lineup's model when it is restarted (--fresh restarts all)"
        )
    gone = [t for t in tabs if t not in have]
    if gone:
        print(f"not running, so not in the roster: {' '.join(gone)}")
    if kept:
        print(f"roster changed: the old one is kept as {kept}")
    live = bool(opts["store"])
    page = board_page(web, live)
    if page and page_answers(page):
        print(f"board page{' from any Mac on the tailnet' if web else ''}: {page}")
    elif page:
        print("the board page isn't served yet; in the board tab, Ctrl-C, then run:")
        print(f"  {board_line(run, web, live)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
