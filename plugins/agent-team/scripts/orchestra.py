#!/usr/bin/env python3
"""orchestra: start a team of coding agents as the tabs of one cmux workspace on this Mac.

  orchestra.py up --lineup FILE --runs-root DIR [--dir WORKDIR] [--run NAME] [--workspace TITLE]
                  [--ssh HOST] [--no-board] [--dry-run]
  orchestra.py roster --run RUN_DIR

The cmux port of the Linux server's starter (server/cmux-orchestra and
server/cmux-orchestra-start-agents). There, each agent runs in
its own tmux session and a cmux TUI shows the sessions as tabs, and messages are typed with tmux
send-keys. Here each agent is a tab of the cmux app itself, started through cmux's own claude,
codex, agy and grok wrappers (other CLIs, such as cursor-agent, run as they are), so Claude and Codex seats receive cmux agent messages.

The lineup has the server's roster shape, {"agents": {TAB: {"cli", "model", "reasoning", "model_window",
"command"}}} (a list of objects with tab_title works too). As on the server, every command must start
with its tab's cli, and here the cli must also be on PATH. A command writes the model as {model}
and the effort as {reasoning} (an agy seat puts {reasoning} in its model name), filled from the
seat's own fields, so `model` and `reasoning` are what runs; one that spells them out is refused. Exactly one tab is the orchestrator: the
tab named `orchestrator`, or the one with role orchestrator. It goes first.

up:
  - picks the run folder: --run NAME; else the run under --runs-root whose agents.json names the
    live workspace (by ref, or after a cmux restart by title, the newest); else the first free
    <mm-dd-yy>-<lineup>, <mm-dd-yy>-<lineup>-2, ... under --runs-root;
  - writes lineup.json (the lineup as launched; a different one is kept as lineup.<utc>.json), the
    team-run templates that are missing (an existing file is kept) and the board, so the board
    tab has a page to open. Each command is typed as the lineup writes it, so ~ and $VAR expand;
  - finds the workspace by title (default `Mac Orchestra`). When it is missing, up creates it with the
    orchestrator's tab, then adds one tab per other lineup entry and a `board` browser tab on
    RUN_DIR/board.html, one cmux call each. When it is
    there, up adds only the tabs it lacks, matched by title (as the server matches tmux sessions
    by name), and never touches a tab that exists;
  - starts each new tab in --dir (default: the current directory) with
    `export TEAM_SEAT=<tab> TEAM_RUN=<run dir> PATH=<plugin bin>:"$PATH"; <command>`, so a seat types
    `board` and `team` by name. The CLI runs in the tab's shell, not
    exec'd, so a CLI that exits leaves its tab and shell: up-arrow and Enter start it again;
  - reads the workspace back and writes RUN_DIR/agents.json, the roster team.py and board.py read:
    transport cmux, the workspace, and per tab its surface ref, role, cli, model, reasoning and
    command. A different roster already there is kept first as agents.<utc>.json.
  It prints RUN_DIR first, then each tab with its model and surface, and exits 1 when a tab is
  missing. --dry-run prints the run folder, the workspace and each tab's command, and changes
  nothing.

roster rewrites RUN_DIR/agents.json from the live workspace it names (surface refs change when cmux
restarts), keeping each tab's model and command from RUN_DIR/lineup.json.

Instead of `agents`, a lineup may name a `roster` file (relative to the lineup). Each machine has
its own (lineups/mac-roster.json, lineups/server-roster.json, issue-lanes' lanes-roster.json): an
`orchestrator` and a list of `seats`. The lineup's tabs are then `orchestrator` and <seat>1, <seat>2, ... (`seat` defaults to `agent`), one
per roster seat in order. `without` leaves seats out by model_window (a CLI this machine lacks),
`extra` adds tabs, {tab: model_window}, and `orchestrator` names the seat, by model_window, that is
the orchestrator in place of the roster's own. The run folder's lineup.json is written with the agents
filled in.

A lineup may also set `workspace` (its title; --workspace wins), `ssh` (a host; --ssh wins),
`templates` (a folder whose files replace the team-run templates of the same name, such as
brief.md) and `paths` ({name: path}, each filling {{name}} in the templates). The last two are
relative to the lineup file.

A lineup with a `store` (a Postgres DSN; lineups/mac.json names postgresql:///agent_team, made by
launch/mac --setup-db) keeps the team's record in that database, as the server does (store.py): the
team is the lineup's `lineup` name, and the run folder is only scratch (store.json, lineup.json,
msgs/, the templates). A live workspace's run is the file run whose agents.json names its ref (it
stays on files, with a note), else the team's Postgres run that names its ref or, after a cmux
restart, its title; otherwise up makes a new Postgres run, its name also skipping every run id
already in the database. The board tab opens the live board, a board_server.py on `board_bind`:`board_port`
(default 127.0.0.1:8797) that up starts (or restarts for this run) before the tab opens; there
the person can comment on tickets. $ORCHESTRA_BOARD_SERVER=0 starts no server. With --ssh the store is
not used: the host keeps its run in files.

--ssh HOST (or the lineup's `ssh`) puts the seats on another Mac in a `cmux ssh` workspace: no
tmux, and cmux keeps each remote shell alive across a disconnect. cmux delivers agent messages only
between surfaces of that one remote session (docs/agent-messages.md), so the orchestrator runs
there too. From this Mac, up creates the workspace with `cmux ssh HOST --name TITLE` (its first
shell becomes the first new tab), adds the other tabs with new-surface, and starts each with
`cd WORKDIR && export TEAM_SEAT=... TEAM_RUN=... PATH=...; <command>`. The run folder lives on HOST: up runs
this same script there over ssh (`files` picks and fills the run folder, `save-roster` writes
agents.json), so HOST must keep the plugins checkout at the same path as this Mac. The roster gets
`ssh: HOST` and surface ids, and the board tab is a terminal on HOST that runs `board.py show`
every 15 s. A CLI missing from HOST's login PATH is a warning, since the tabs' interactive shells
also read .zshrc. After a cmux restart, run up again from this Mac to refresh the roster: `roster` needs a
cmux tree listing, and HOST's tabs have only cmux-tui (team.py writes into a seat's terminal there by tab name). $ORCHESTRA_SSH (default `ssh -o BatchMode=yes -o
ConnectTimeout=10`), $ORCHESTRA_REMOTE_SHELL (default `zsh -lc`, so HOST's login PATH applies) and
$ORCHESTRA_REMOTE_PYTHON (default `python3`) are the commands used to reach it.

$ORCHESTRA_CMUX is the cmux command (default the app's own binary, $CMUX_BUNDLED_CLI_PATH, else
`cmux`). $ORCHESTRA_SETTLE is the seconds to wait for new tabs before reading them back (default 2,
three tries). Exit 0 ok, 1 a tab is missing, 2 bad input or a cmux failure.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board
import board_server
import commits
import pg
import proxy
import store
import team
import teamrun

TAB = re.compile(r"^[A-Za-z][\w.-]{0,31}$")
BOARD_TAB = "board"
RESULT = (
    "orchestra-result: "  # the line a remote step's JSON is on, past any shell banner
)
DEFAULT_WORKSPACE = "Mac Orchestra"
SURFACE_REF = re.compile(r"\bsurface:\d+\b")


class OrchestraError(Exception):
    """Bad input or a cmux failure: exit 2."""


def cmux(*args: str) -> str:
    base = team.cmux_base("ORCHESTRA_CMUX")
    try:
        r = subprocess.run(
            base + list(args),
            check=False,
            capture_output=True,
            text=True,
            env={**os.environ, "CMUX_QUIET": "1"},
        )
    except FileNotFoundError:
        raise OrchestraError(f"cmux not found: {base[0]}")
    if r.returncode != 0:
        raise OrchestraError(
            f"cmux {' '.join(args[:2])} failed: {(r.stderr or r.stdout).strip()[-300:]}"
        )
    return r.stdout


ROSTER_KEYS = ("roster", "seat", "without", "extra", "orchestrator", "orchestrator_env")
ENV_NAME = re.compile(r"^[A-Za-z_]\w*$")


def templated(where: Path, name: str, seat: Any) -> None:
    """A seat as written in a roster or lineup file must take its model and reasoning from its
    own fields: `{model}` in its command, `{reasoning}` in its command or its model. A command
    that spells them out instead would run what it says while the board records the fields."""
    if not isinstance(seat, dict):
        return
    command = str(seat.get("command") or "")
    model = str(seat.get("model") or "")
    missing = []
    if model and "{model}" not in command:
        missing.append("{model} in its command")
    if seat.get("reasoning") and "{reasoning}" not in command + model:
        missing.append("{reasoning} in its command or model")
    if missing:
        raise OrchestraError(
            f"{where}: {name} needs {' and '.join(missing)}, so its `model` and `reasoning`"
            " are what runs"
        )


def fill(seat: Any) -> Any:
    """The seat with `{reasoning}` filled into its model, then `{model}` and `{reasoning}` into
    its command. A seat with nothing to fill comes back unchanged."""
    if not isinstance(seat, dict):
        return seat
    reasoning = str(seat.get("reasoning") or "")
    out = dict(seat)
    if isinstance(seat.get("model"), str):
        out["model"] = seat["model"].replace("{reasoning}", reasoning)
    if isinstance(seat.get("command"), str):
        out["command"] = (
            seat["command"].replace("{model}", str(out.get("model") or ""))
            .replace("{reasoning}", reasoning)
        )
    return out


def from_roster(path: Path, data: dict[str, Any]) -> dict[str, Any]:
    """A lineup that names a `roster` file, with its `agents` filled in from that file: the
    roster's orchestrator, then <seat>1, <seat>2, ... for each of its seats in order, leaving out
    the `without` ones, then each `extra` tab. Seats are named by their model_window; the lineup's
    `orchestrator`, when set, is the roster seat of that name in place of the roster's orchestrator."""
    if "agents" in data:
        raise OrchestraError(f"{path}: give `roster` or `agents`, not both")
    ref = data["roster"]
    if not isinstance(ref, str) or not ref.strip():
        raise OrchestraError(f"{path}: `roster` must be a path")
    source = (path.parent / ref).expanduser().resolve()
    try:
        roster = json.loads(source.read_bytes())
    except OSError as e:
        raise OrchestraError(f"cannot read the roster {source}: {e.strerror}")
    except ValueError as e:
        raise OrchestraError(f"the roster {source} is not JSON: {e}")
    lead = roster.get("orchestrator") if isinstance(roster, dict) else None
    pool = roster.get("seats") if isinstance(roster, dict) else None
    if not isinstance(lead, dict) or not isinstance(pool, list):
        raise OrchestraError(
            f"{source}: needs an `orchestrator` object and a `seats` list"
        )
    by_name: dict[str, dict[str, Any]] = {}
    for s in pool:
        name = s.get("model_window") if isinstance(s, dict) else None
        if not isinstance(name, str) or not name or name in by_name:
            raise OrchestraError(
                f"{source}: every seat needs its own model_window, got {name!r}"
            )
        templated(source, name, s)
        by_name[name] = s
    templated(source, "the orchestrator", lead)
    prefix = data.get("seat", "agent")
    without = data.get("without") or []
    extra = data.get("extra") or {}
    lead_name = data.get("orchestrator")
    if not isinstance(prefix, str) or not isinstance(without, list):
        raise OrchestraError(f"{path}: `seat` is a name and `without` a list")
    if lead_name is not None and not isinstance(lead_name, str):
        raise OrchestraError(f"{path}: `orchestrator` names a roster seat")
    if not isinstance(extra, dict):
        raise OrchestraError(f"{path}: `extra` must map tab names to seat names")
    named = [*without, *extra.values(), *([lead_name] if lead_name is not None else [])]
    unknown = sorted({str(n) for n in named if n not in by_name})
    if unknown:
        raise OrchestraError(
            f"{path}: not in the roster: {', '.join(unknown)} (it has {', '.join(by_name)})"
        )
    kept = [s for name, s in by_name.items() if name not in without]
    agents = {"orchestrator": by_name[lead_name] if lead_name is not None else lead}
    agents |= {f"{prefix}{i}": s for i, s in enumerate(kept, 1)}
    for tab, name in extra.items():
        if tab in agents:
            raise OrchestraError(f"{path}: extra tab {tab} is already a seat")
        agents[tab] = by_name[name]
    if "orchestrator_env" in data:  # this lineup's orchestrator alone, as one roster row serves every seat
        agents["orchestrator"] = agents["orchestrator"] | {"env": data["orchestrator_env"]}
    return {k: v for k, v in data.items() if k not in ROSTER_KEYS} | {"agents": agents}


def load_lineup(path: Path, *, written: bool = True) -> tuple[bytes, list[dict[str, Any]]]:
    """The lineup's bytes as launched and its seats, orchestrator first. `written` is a lineup
    or roster file someone edits, so each seat must use {model} and {reasoning}; a run folder's
    lineup.json (written=False) already holds the filled commands."""
    try:
        raw = path.read_bytes()
        data = json.loads(raw)
    except OSError as e:
        raise OrchestraError(f"cannot read the lineup {path}: {e.strerror}")
    except ValueError as e:
        raise OrchestraError(f"the lineup {path} is not JSON: {e}")
    rewrite = False
    if isinstance(data, dict) and "roster" in data:
        data = from_roster(path, data)
        # the run folder keeps the lineup as launched, so it must not point back at the roster
        rewrite = True
    elif written:
        own = data.get("agents") if isinstance(data, dict) else data
        own_pairs = own.items() if isinstance(own, dict) else enumerate(own or [])
        for key, r in own_pairs:
            name = str(r.get("tab_title") or key) if isinstance(r, dict) else str(key)
            templated(path, name, r)
    agents = data.get("agents") if isinstance(data, dict) else data
    if isinstance(agents, dict):
        filled: Any = {k: fill(r) for k, r in agents.items()}
    elif isinstance(agents, list):
        filled = [fill(r) for r in agents]
    else:
        filled = agents
    if filled != agents:
        data = data | {"agents": filled} if isinstance(data, dict) else filled
        rewrite = True
    if rewrite:
        # the run folder records the commands that ran, with every {model} and {reasoning} filled
        raw = (json.dumps(data, indent=2) + "\n").encode()
    raws = data.get("agents") if isinstance(data, dict) else data
    if isinstance(raws, dict):
        pairs = list(raws.items())
    elif isinstance(raws, list):
        pairs = [(None, r) for r in raws]
    else:
        raise OrchestraError(f"{path}: no `agents` object or list")
    seats, seen = [], set()
    for key, r in pairs:
        if not isinstance(r, dict):
            raise OrchestraError(f"{path}: agent {key!r} is not an object")
        tab = str(r.get("tab_title") or key or "")
        if not TAB.match(tab) or tab == BOARD_TAB:
            raise OrchestraError(f"{path}: {tab!r} cannot be a tab name")
        if tab in seen:
            raise OrchestraError(f"{path}: tab {tab} appears twice")
        seen.add(tab)
        cli = str(r.get("cli") or "")
        try:
            argv = shlex.split(str(r.get("command") or ""))
        except ValueError as e:
            raise OrchestraError(f"{tab}: its command does not parse: {e}")
        if not argv or not cli or Path(argv[0]).name != cli:
            raise OrchestraError(f"{tab}: its command must start with its cli {cli!r}")
        command = str(r["command"]).strip()
        if "\n" in command or "\r" in command:
            raise OrchestraError(f"{tab}: its command must be one line")
        env = r.get("env", {})
        if not isinstance(env, dict) or not all(
            ENV_NAME.match(str(k)) and isinstance(v, str) for k, v in env.items()
        ):
            raise OrchestraError(f"{tab}: its env must map variable names to strings")
        role = (
            "orchestrator"
            if tab == "orchestrator" or r.get("role") == "orchestrator"
            else "agent"
        )
        seats.append(
            {
                "tab": tab,
                "role": role,
                "cli": cli,
                "model": r.get("model"),
                "reasoning": r.get("reasoning"),
                "model_window": r.get("model_window"),
                "command": command,  # typed as written, so ~ and $VAR still expand
                "env": env,
            }
        )
    leads = [s["tab"] for s in seats if s["role"] == "orchestrator"]
    if len(leads) != 1:
        raise OrchestraError(
            f"{path}: the lineup needs exactly one orchestrator, found {len(leads)}"
        )
    return raw, sorted(seats, key=lambda s: s["role"] != "orchestrator")


def lineup_options(path: Path, raw: bytes) -> dict[str, Any]:
    """The lineup's own settings beside its agents: workspace, ssh, templates, paths, the team
    (its `lineup` name, else the file's stem), and the Postgres `store` with its board server's
    `board_bind` and `board_port`."""
    data = json.loads(raw)
    data = data if isinstance(data, dict) else {}
    base = path.parent

    def text(key: str) -> str | None:
        v = data.get(key)
        if v is not None and (not isinstance(v, str) or not v.strip()):
            raise OrchestraError(f"{path}: `{key}` must be a non-empty string")
        return v.strip() if v else None

    templates = text("templates")
    paths = data.get("paths") or {}
    if not isinstance(paths, dict) or not all(
        isinstance(k, str) and re.fullmatch(r"\w+", k) and isinstance(v, str)
        for k, v in paths.items()
    ):
        raise OrchestraError(f"{path}: `paths` must map names to path strings")
    port = data.get("board_port", 8797)
    if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536:
        raise OrchestraError(f"{path}: `board_port` must be a port number")
    return {
        "workspace": text("workspace"),
        "ssh": text("ssh"),
        "templates": (base / templates).resolve() if templates else None,
        "paths": {k: str((base / v).resolve()) for k, v in paths.items()},
        "team": team.safe_name(text("lineup") or path.stem),
        "store": text("store"),
        "board_bind": text("board_bind") or "127.0.0.1",
        "board_port": port,
    }


def tree() -> dict[str, Any]:
    try:
        return json.loads(cmux("tree", "--all", "--json", "--id-format", "both"))
    except ValueError as e:
        raise OrchestraError(f"cmux tree --json is not JSON: {e}")


def find_workspace(t: dict[str, Any], title: str) -> dict[str, Any] | None:
    found = [
        w
        for win in t.get("windows") or []
        for w in win.get("workspaces") or []
        if w.get("title") == title
    ]
    if len(found) > 1:
        raise OrchestraError(
            f"{len(found)} workspaces are titled {title!r}; close or rename the extras"
        )
    return found[0] if found else None


CREATE_TRIES = 3  # cmux closed the socket before replying to a create (2026-12-10, 19:54 and 20:06)
CREATE_WAIT_S = 2.0  # how long cmux gets to show a workspace whose reply it dropped
DROPPED = "Socket closed before reply"


def create_workspace(title: str, workdir: Path, surfaces: list[dict[str, Any]]) -> None:
    """Make the workspace with the given tabs; when cmux drops the socket before its reply,
    look for the workspace first (only the reply may be lost) and ask again only when it is not
    there, so the last try's lost reply is looked for too."""
    for _ in range(CREATE_TRIES):
        try:
            cmux(
                "workspace", "create", "--name", title, "--cwd", str(workdir),
                "--layout", json.dumps({"pane": {"surfaces": surfaces}}), "--focus", "false",
            )  # fmt: skip
            return
        except OrchestraError as e:
            if DROPPED not in str(e):
                raise
            dropped = e
        print(f"orchestra: cmux dropped the create's socket; checking for {title!r}", file=sys.stderr)
        time.sleep(CREATE_WAIT_S)
        if find_workspace(tree(), title):
            return
    raise dropped


def stop_board(url: str, keep: int | None = None) -> None:
    """Stop the board server on url, unless it is process keep (one up found running and reused)."""
    try:
        found = board_server.probe(url)
    except board_server.ServerError:
        return
    if found and found["pid"] != keep:
        try:
            os.kill(found["pid"], signal.SIGTERM)
        except ProcessLookupError:
            pass


def tabs_of(ws: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """The workspace's surfaces by title (the first one when a title repeats), each with its pane."""
    out: dict[str, dict[str, Any]] = {}
    for p in (ws or {}).get("panes") or []:
        for s in p.get("surfaces") or []:
            out.setdefault(str(s.get("title") or ""), {**s, "pane": p.get("ref")})
    return out


def ended(run: Path) -> bool:
    """Whether the run's team ended (`team done`): a launch never picks it again, but starts a new run."""
    return board.ended_marker(run).exists()


def pick_run(
    root: Path,
    name: str | None,
    ws: dict[str, Any] | None,
    tag: str = "mac",
    *,
    dsn: str | None = None,
    team_name: str | None = None,
    taken: set[str] | frozenset[str] = frozenset(),
) -> Path:
    """A new run is named after its lineup (`team_name`), so its name says which team it is; with
    none, `tag` ends it: the host's name for seats on another Mac, so two Macs filing runs into one
    synced folder never pick the same name. With `dsn` (a store
    lineup) the live workspace's run is the team's Postgres run that names it (store.
    run_for_workspace), else a file run that names its ref and title: an older file run is never
    picked by title, and never over a Postgres run, since a ref cmux reused after a restart can
    match an old file run's roster. A new name skips `taken` (the run ids already in the
    database) as well as the folders under `root`."""
    if name:
        return root / team.safe_name(name)
    if ws:
        if dsn:
            found = store.run_for_workspace(
                dsn, team_name or tag, ws.get("ref"), ws.get("title"), ws.get("id")
            )
            if found and not ended(found):
                return found
        # the run whose roster names this workspace (by cmux's id for it, else its ref), else
        # (after a cmux restart changed the ref) the newest run with the live workspace's title
        rosters = sorted(
            root.glob("*/agents.json"), key=lambda p: p.stat().st_mtime, reverse=True
        )
        same_title = []
        for p in rosters:
            try:
                data = json.loads(p.read_text())
            except (OSError, ValueError):
                continue
            if ended(p.parent):
                continue
            if isinstance(data, dict) and data.get("workspace_title") == ws.get(
                "title"
            ):
                if store.names_workspace(data, ws):
                    return p.parent
                same_title.append(p.parent)
        if same_title and not dsn:
            return same_title[0]
    # a second run of one lineup in a day is -2, -3: a letter would read as another lineup's name
    stem = datetime.now().strftime("%m-%d-%y") + "-" + team.safe_name(team_name or tag)
    for suffix in ["", *(f"-{n}" for n in range(2, 28))]:
        if not (root / f"{stem}{suffix}").exists() and f"{stem}{suffix}" not in taken:
            return root / f"{stem}{suffix}"
    raise OrchestraError(f"every run name for today is taken under {root}; pass --run")


def named(command: str, run: str, tab: str) -> str:
    """A seat's command with its session named after the run: two runs use the same seat names, and
    a resume list shows both. Claude alone takes a name."""
    words = shlex.split(command)
    if not words or Path(words[0]).name != "claude" or {"-n", "--name"} & set(words):
        return command
    return f"{command} --name {shlex.quote(f'{run}-{tab}')}"


def program_end(command: str) -> int:
    """Where the command's first shell word ends, quotes included."""
    first = shlex.split(command)[0]
    for i in range(1, len(command) + 1):
        if i < len(command) and not command[i].isspace():
            continue
        try:
            if shlex.split(command[:i]) == [first]:
                return i
        except ValueError:  # cut inside a quote
            continue
    return len(command)


def guarded(command: str) -> str:
    """A seat's command with the plugin's hooks on it, for a CLI that loads no Claude Code plugin.
    Claude Code and Grok (`cursor-agent`) do, so theirs is left alone."""
    words = shlex.split(command)
    hooks = Path(__file__).resolve().parents[1] / "hooks"
    cli = Path(words[0]).name if words else ""
    if cli == "codex":
        return f"{shlex.quote(str(hooks / 'codex'))} {command}"
    if cli == "pi":  # after the program word: Pi takes all that follows a `--` as the prompt
        cut = program_end(command)
        return f"{command[:cut]} -e {shlex.quote(str(hooks / 'pi.ts'))}{command[cut:]}"
    if cli == "agy":
        return f"{command} --add-dir {shlex.quote(str(hooks / 'antigravity'))}"
    return command


def with_env(command: str, env: dict[str, str] | None) -> str:
    """`command` with the seat's own variables (its lineup `env`) set by `env` in front: a leading
    assignment would hide the CLI from `guarded`, which reads it from the first word."""
    if not env:
        return command
    return f"env {' '.join(shlex.quote(f'{k}={v}') for k, v in env.items())} {command}"


def proxied(command: str) -> str:
    """`command` through your own CLI API proxy (bin/proxied) when the repo's .env, or the file
    AGENT_TEAM_PROXY_ENV names, holds one (proxy.setting)."""
    found = proxy.setting(os.environ)
    if found is None:
        return command
    # named in the command: the terminal's shell the seat starts in need not have your launcher's env. With
    # up --ssh the host keeps the checkout at this same path, so the file named is its own, and its bin/proxied
    # starts the seat on its own login when that file holds no proxy
    wrapper = shlex.quote(str(Path(__file__).resolve().parents[1] / "bin" / "proxied"))
    return f"env AGENT_TEAM_PROXY_ENV={shlex.quote(str(found))} {wrapper} {command}"


def lean(command: str) -> str:
    """`command` started lean (bin/lean): the team plugin, Linear and the repo's own files alone."""
    return f"{shlex.quote(str(Path(__file__).resolve().parents[1] / 'bin' / 'lean'))} {command}"


def seat_command(command: str, run: str, tab: str, env: dict[str, str] | None = None) -> str:
    """A seat's command as a team run starts it."""
    return with_env(proxied(lean(guarded(named(command, run, tab)))), env)


def seat_env(tab: str, run: Path) -> str:
    """The export a seat's shell runs before its CLI: board.py and team.py read the seat and the run,
    and the plugin's bin on PATH lets the seat type `board` and `team` by name."""
    bin_ = shlex.quote(str(Path(__file__).resolve().parents[1] / "bin"))
    return f'export TEAM_SEAT={shlex.quote(tab)} TEAM_RUN={shlex.quote(str(run))} PATH={bin_}:"$PATH"'


def launch_line(seat: dict[str, Any], run: Path) -> str:
    command = seat_command(seat["command"], run.name, seat["tab"], seat.get("env"))
    return f"{seat_env(seat['tab'], run)}; {command}"


def prepare_run(
    run: Path,
    raw_lineup: bytes,
    templates: Path | None = None,
    paths: dict[str, str] | None = None,
    workdir: Path | None = None,
) -> None:
    """lineup.json, the templates that are missing, and the board. A Postgres run keeps its
    logbook and ledger in the database and has no board files, so it gets neither. With `workdir`,
    where its repo starts (commits.py), taken once, before any seat of the run starts."""
    run.mkdir(parents=True, exist_ok=True)
    if workdir is not None:
        commits.start(run, workdir)
    on_pg = store.store_for(run).pg
    old = run / "lineup.json"
    if old.exists() and old.read_bytes() != raw_lineup:
        old.rename(
            run / f"lineup.{team.utc_stamp()}.json"
        )  # the lineup this run had before
    old.write_bytes(raw_lineup)
    teamrun.make_saved(run, store.store_for(run))
    team.write_templates(run, templates, paths)
    if not on_pg:
        refresh_board(run)


def refresh_board(run: Path) -> None:
    """Rebuild the board views, unless board.md is an older run's hand-written board."""
    md = run / "board.md"
    if md.exists() and not board.generated(md):
        return
    with board.locked(run):
        board.render(run, board.read_events(run)[0])


def start_watch(run: Path) -> None:
    """Start the run's two watchers in the background: board.py's keeps agents.json and the board in
    step with the tabs that are open, and minder.py tells seats the mistakes the second AI called out.
    hooks/pr_queue.py watches the repo's PRs (start_minder). Each exits by itself when one is already
    on this run, or when another run has taken its workspace. $ORCHESTRA_WATCH=0 starts none."""
    in_background(run, "watch", "board.py", "--run", str(run), "watch")
    start_minder(run)


def start_minder(run: Path, repo: str | None = None) -> None:
    """The minder, and the PR queue's watcher with its ping to the orchestrator (of `repo`, else
    TEAM_REPO, else the run's repo)."""
    in_background(run, "minder", "minder.py", "--run", str(run))
    in_background(run, "pr_queue", "../hooks/pr_queue.py", "--run", str(run), *(["--repo", repo] if repo else []))


def in_background(run: Path, name: str, script: str, *args: str) -> None:
    """Run one of this folder's scripts on its own, as no seat, with its output in the run's locks/."""
    if os.environ.get("ORCHESTRA_WATCH") == "0":
        return
    (run / "locks").mkdir(parents=True, exist_ok=True)
    with (run / "locks" / f"{name}.log").open("a") as log:
        subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve().parent / script), *args],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            env={k: v for k, v in os.environ.items() if k not in ("TEAM_SEAT", "TEAM_RUN")},
            start_new_session=True,
        )


def roster_agents(run: Path) -> dict[str, Any]:
    """The tabs of the run's current roster (agents.json, or its seats in Postgres), or {}."""
    data = store.store_for(run).roster_data()
    before = data.get("agents") if isinstance(data, dict) else None
    return before if isinstance(before, dict) else {}


def refuse_changed_seats(
    before: dict[str, Any], seats: list[dict[str, Any]], have: dict[str, dict[str, Any]]
) -> None:
    """A tab left running keeps its model, so a lineup that changes it is refused: the roster
    and the report cards must name the model that actually runs. A recorded tab still running
    that the lineup no longer lists is named too, or it would run on outside the roster.
    `before` is the run's roster."""
    def what(seat: dict[str, Any]) -> str:
        model, reasoning = seat.get("model"), seat.get("reasoning")
        return f"{model} ({reasoning})" if model and reasoning else (model or seat.get("command"))

    def differ(old: dict[str, Any], new: dict[str, Any]) -> str:
        was, ask = what(old), what(new)
        if was == ask:
            # same fields, another command: a tab whose command spelled out a different effort
            # than its `reasoning`, before the launcher filled {reasoning} in
            was, ask = old.get("command"), new.get("command")
        return f"{new['tab']} runs {was!r}, the lineup asks for {ask!r}"

    changed = [
        differ(before[s["tab"]], s)
        for s in seats
        if s["tab"] in have
        and isinstance(before.get(s["tab"]), dict)
        and (before[s["tab"]].get("command"), before[s["tab"]].get("model"))
        != (s["command"], s["model"])
    ]
    listed = {s["tab"] for s in seats}
    changed += [
        f"{tab} runs {what(old)!r}, the lineup no longer has it"
        for tab, old in before.items()
        if tab in have and tab not in listed and isinstance(old, dict)
    ]
    if changed:
        raise OrchestraError(
            "; ".join(changed) + ". Close those tabs (the person's call), then run up again"
        )


def build_roster(
    run: Path,
    ws: dict[str, Any],
    seats: list[dict[str, Any]],
    workdir: Path,
    ssh: str | None = None,
) -> dict[str, Any]:
    """agents.json. For seats on another Mac each surface is its id, so this Mac can type into it;
    on that Mac, team.py finds each seat by tab name through cmux-tui."""
    tabs = tabs_of(ws)

    def handle(surf: dict[str, Any] | None) -> str | None:
        if not surf:
            return None
        return (surf.get("id") or surf.get("ref")) if ssh else surf.get("ref")

    agents = {}
    for s in seats:
        surf = tabs.get(s["tab"])
        if surf and surf.get("type") == "terminal":
            agents[s["tab"]] = {
                "tab_title": s["tab"],
                "role": s["role"],
                "surface": handle(surf),
                "cli": s["cli"],
                "model": s["model"],
                "reasoning": s["reasoning"],
                "model_window": s["model_window"],
                "command": s["command"],
            }
    return {
        "run": run.name,
        "transport": "cmux",
        **({"ssh": ssh} if ssh else {}),
        "workspace": ws.get("ref"),
        **({"workspace_id": ws["id"]} if ws.get("id") else {}),
        "workspace_title": ws.get("title"),
        "dir": str(workdir),
        "board_surface": handle(tabs.get(BOARD_TAB)),
        "agents": agents,
    }


def write_roster(run: Path, roster: dict[str, Any], keep: bool = True) -> str | None:
    """Write agents.json; a different one already there is kept as agents.<utc>.json first, unless
    keep is false (it is this up's own early record). A Postgres run's roster goes to its runs and
    seats rows (they keep each seat's history), and nothing is kept aside: returns None."""
    st = store.store_for(run)
    if st.pg:
        st.write_roster(roster)
        return None
    dst = run / "agents.json"
    text = json.dumps(roster, indent=2) + "\n"
    kept = None
    if keep and dst.exists() and dst.read_text() != text:
        backup = run / f"agents.{team.utc_stamp()}.json"
        n = 1
        while backup.exists():
            backup = run / f"agents.{team.utc_stamp()}-{n}.json"
            n += 1
        dst.rename(backup)
        kept = backup.name
    dst.write_text(text)
    return kept


class Remote:
    """The Mac the seats run on, over ssh. This same script runs there, from the same path, to
    read and write the run folder; the plugins checkout must sit at one path on both Macs."""

    MISSING = 97  # the remote shell's exit code when this script is not there

    def __init__(self, host: str):
        self.host = host
        self.ssh = shlex.split(
            os.environ.get("ORCHESTRA_SSH")
            or "ssh -o BatchMode=yes -o ConnectTimeout=10"
        )
        self.shell = os.environ.get("ORCHESTRA_REMOTE_SHELL") or "zsh -lc"
        self.python = shlex.split(
            os.environ.get("ORCHESTRA_REMOTE_PYTHON") or "python3"
        )
        self.script = Path(__file__).resolve()

    def result(self, *argv: str, stdin: str = "") -> dict[str, Any]:
        """The JSON the remote step printed on its RESULT line; a login shell's banner or other
        chatter on stdout is skipped."""
        out = self.orchestra(*argv, stdin=stdin)
        found = [ln[len(RESULT) :] for ln in out.splitlines() if ln.startswith(RESULT)]
        try:
            return json.loads(found[-1])
        except (IndexError, ValueError):
            raise OrchestraError(
                f"orchestra.py {argv[0]} on {self.host} printed no result: {out.strip()[-300:]}"
            )

    def orchestra(self, *argv: str, stdin: str = "") -> str:
        cmd = (
            f"test -f {shlex.quote(str(self.script))} || exit {self.MISSING}; "
            + shlex.join([*self.python, str(self.script), *argv])
        )
        try:
            r = subprocess.run(
                self.ssh + [self.host, f"{self.shell} {shlex.quote(cmd)}"],
                input=stdin,
                capture_output=True,
                text=True,
                check=False,
            )
        except FileNotFoundError:
            raise OrchestraError(f"ssh not found: {self.ssh[0]}")
        if r.returncode == self.MISSING:
            raise OrchestraError(
                f"{self.host} has no {self.script}: keep the plugins checkout at the same path "
                f"there ({self.script.parents[3]})"
            )
        if r.returncode != 0:
            tail = (r.stderr or r.stdout).strip()[-300:]
            where = "ssh" if r.returncode == 255 else f"orchestra.py {argv[0]}"
            raise OrchestraError(f"{where} on {self.host} failed: {tail}")
        return r.stdout


def cmd_files(args: argparse.Namespace) -> int:
    """Run on the seats' host by `up --ssh`: pick the run folder and report it (and, with
    --write, fill it). The lineup comes on stdin; prints one JSON object."""
    raw = sys.stdin.buffer.read()
    lineup_path = Path(args.lineup_path)
    opts = lineup_options(lineup_path, raw)
    root = Path(args.runs_root).expanduser().resolve()
    ws = (
        {"ref": args.workspace_ref, "title": args.workspace_title}
        if args.workspace_ref
        else None
    )
    run = pick_run(root, args.run, ws, args.tag)
    if args.write:
        prepare_run(run, raw, opts["templates"], opts["paths"], Path(args.dir).expanduser())
    print(
        RESULT
        + json.dumps(
            {
                "run": str(run),
                "before": roster_agents(run),
                "missing": [
                    c for c in args.clis.split(",") if c and not shutil.which(c)
                ],
                "dir_ok": Path(args.dir).expanduser().is_dir(),
            }
        )
    )
    return 0


def cmd_save_roster(args: argparse.Namespace) -> int:
    """Run on the seats' host by `up --ssh`: write agents.json from stdin, rebuild the board and
    watch the run's PRs."""
    run = Path(args.run).expanduser().resolve()
    try:
        roster = json.loads(sys.stdin.read())
    except ValueError as e:
        raise OrchestraError(f"the roster on stdin is not JSON: {e}")
    kept = write_roster(run, roster)
    refresh_board(run)
    start_minder(run, args.repo)
    print(RESULT + json.dumps({"kept": kept}))
    return 0


def remote_line(seat: dict[str, Any], run: Path, workdir: Path) -> str:
    return f"cd {shlex.quote(str(workdir))} && {launch_line(seat, run)}"


def remote_board_line(run: Path, python: list[str]) -> str:
    """The board tab on the seats' host: `board.py show` every 15 s (a file:// page on that Mac
    cannot open in this Mac's browser)."""
    show = shlex.join(
        [
            *python,
            str(Path(__file__).resolve().parent / "board.py"),
            "--run",
            str(run),
            "show",
        ]
    )
    return f"cd {shlex.quote(str(run))} && while :; do clear; {show}; sleep 15; done"


def up_remote(
    args: argparse.Namespace,
    raw: bytes,
    seats: list[dict[str, Any]],
    host: str,
    title: str,
    lineup_path: Path,
) -> int:
    if lineup_options(lineup_path, raw)["store"]:
        print(f"note: {host} keeps its run in files; the store is this Mac's database", file=sys.stderr)
    rem = Remote(host)
    # absolute but unresolved: the same path names the same folder on both Macs, and this
    # Mac's symlinks say nothing about the host's
    workdir = Path(os.path.abspath(Path(args.dir or os.getcwd()).expanduser()))
    root = Path(os.path.abspath(Path(args.runs_root).expanduser()))
    ws = find_workspace(tree(), title)
    have = tabs_of(ws)
    ask = [
        "files",
        "--runs-root",
        str(root),
        "--dir",
        str(workdir),
        "--lineup-path",
        str(lineup_path),
        "--workspace-title",
        title,
        "--clis",
        ",".join(sorted({s["cli"] for s in seats})),
        "--tag",
        host,
        *(["--workspace-ref", ws["ref"]] if ws else []),
        *(["--run", args.run] if args.run else []),
    ]
    info = rem.result(*ask, stdin=raw.decode())
    if info["missing"]:
        # a login shell skips .zshrc, where the tabs' interactive shells may still find it
        print(
            f"warning: not on {host}'s login PATH: {', '.join(info['missing'])};"
            " a tab whose CLI is missing stops at its shell",
            file=sys.stderr,
        )
    if not info["dir_ok"]:
        raise OrchestraError(f"--dir {workdir} is not a directory on {host}")
    run = Path(info["run"])
    refuse_changed_seats(info["before"], seats, have)
    new = [s for s in seats if s["tab"] not in have]
    want_board = not args.no_board and BOARD_TAB not in have

    if args.dry_run:
        print(run)
        how = f"add to {ws['ref']}" if ws else f"create with cmux ssh {host}"
        print(f"workspace: {title} ({how}) in {workdir} on {host}")
        for s in seats:
            print(
                f"  {s['tab']}: {'exists, left alone' if s['tab'] in have else remote_line(s, run, workdir)}"
            )
        if want_board:
            print(f"  {BOARD_TAB}: {remote_board_line(run, rem.python)}")
        return 0

    rem.result(*ask, "--run", run.name, "--write", stdin=raw.decode())
    lines = [(s["tab"], remote_line(s, run, workdir)) for s in new]
    if want_board:
        lines.append((BOARD_TAB, remote_board_line(run, rem.python)))
    if ws is None:
        # cmux ssh opens the workspace with one remote shell; the first new tab runs in it
        first_tab, first_line = lines.pop(0)
        cmux("ssh", host, "--name", title, "--no-focus", "--command", first_line)
        ws = read_back(title, [])
        shell = next(
            (s for s in tabs_of(ws).values() if s.get("type") == "terminal"), None
        )
        if not shell:
            raise OrchestraError(f"cmux ssh {host} opened no terminal in {title!r}")
        cmux(
            "rename-tab", "--workspace", ws["ref"], "--surface", shell["ref"], first_tab
        )
        note = f"created with cmux ssh {host}"
    else:
        note = f"existing {ws['ref']}"
    have = tabs_of(ws)
    pane = (have.get("orchestrator") or next(iter(have.values()), {})).get("pane")
    where = ["--workspace", ws["ref"], *(["--pane", pane] if pane else [])]
    made = []
    for name, line in lines:
        ref = new_remote_tab(title, where)
        # cmux refuses --command in a cmux ssh workspace, so the line is typed into the new shell
        cmux("send", "--surface", ref, "--", line)
        cmux("send-key", "--surface", ref, "enter")
        made.append((name, ref))
    if made:
        # the host's shell titles a tab after the command it starts, over any earlier name, so
        # the tabs are named once their commands run
        time.sleep(float(os.environ.get("ORCHESTRA_SETTLE") or 2) * 3)
    for name, ref in made:
        cmux("rename-tab", "--workspace", ws["ref"], "--surface", ref, name)
    ws = read_back(title, [s["tab"] for s in seats])
    roster = build_roster(run, ws, seats, workdir, ssh=host)
    repo = ["--repo", os.environ["TEAM_REPO"]] if os.environ.get("TEAM_REPO") else []
    saved = rem.result("save-roster", "--run", str(run), *repo, stdin=json.dumps(roster))
    return report(
        run,
        f"{title} ({note}, added {len(new) + int(want_board)} tabs) on {host}",
        workdir,
        roster,
        seats,
        saved.get("kept"),
        f"board: tab {BOARD_TAB} on {host} ({roster['board_surface'] or 'none'})",
    )


def surface_refs(title: str) -> set[str]:
    ws = find_workspace(tree(), title) or {}
    return {
        str(s.get("ref"))
        for p in ws.get("panes") or []
        for s in p.get("surfaces") or []
        if s.get("type") == "terminal"
    }


def new_remote_tab(title: str, where: list[str]) -> str:
    """A new shell tab in a cmux ssh workspace. cmux hands it to the host's tmux and it shows up
    a moment later without its ref in the reply, so it is the terminal that was not there before."""
    before = surface_refs(title)
    out = cmux("new-surface", *where, "--type", "terminal")
    named = SURFACE_REF.search(out)
    if named and named.group() not in before:
        return named.group()
    settle = float(os.environ.get("ORCHESTRA_SETTLE") or 2)
    for _ in range(10):
        fresh = sorted(surface_refs(title) - before)
        if fresh:
            return fresh[0]
        time.sleep(settle)
    raise OrchestraError(
        f"cmux new-surface opened no tab in {title!r}: {out.strip()[-200:]}"
    )


def report(
    run: Path,
    where: str,
    workdir: Path,
    roster: dict[str, Any],
    seats: list[dict[str, Any]],
    kept: str | None,
    board_line: str,
    notes: list[str] | None = None,
) -> int:
    print(run)
    print(f"workspace: {where} in {workdir}")
    for note in notes or []:
        print(note)
    if kept:
        print(f"roster changed: the old one is kept as {kept}")
    rows = [
        [
            s["tab"],
            str(s["model"] or "-"),
            (roster["agents"].get(s["tab"]) or {}).get("surface", "MISSING"),
        ]
        for s in seats
    ]
    print(team.table(["tab", "model", "surface"], rows))
    print(board_line)
    gone = [s["tab"] for s in seats if s["tab"] not in roster["agents"]]
    if gone:
        print(f"missing: {', '.join(gone)}", file=sys.stderr)
        return 1
    return 0


def read_back(title: str, want: list[str]) -> dict[str, Any]:
    """The workspace once every wanted tab shows, or after the last try."""
    settle = float(os.environ.get("ORCHESTRA_SETTLE") or 2)
    ws: dict[str, Any] | None = None
    for _ in range(3):
        time.sleep(settle)
        ws = find_workspace(tree(), title)
        if ws and all(t in tabs_of(ws) for t in want):
            break
    if not ws:
        raise OrchestraError(f"workspace {title!r} did not appear")
    return ws


def cmd_up(args: argparse.Namespace) -> int:
    lineup_path = Path(args.lineup).expanduser().resolve()
    raw, seats = load_lineup(lineup_path)
    opts = lineup_options(lineup_path, raw)
    title = args.workspace or opts["workspace"] or DEFAULT_WORKSPACE
    host = args.ssh or opts["ssh"]
    if host:
        return up_remote(args, raw, seats, host, title, lineup_path)
    missing_cli = sorted({s["cli"] for s in seats if not shutil.which(s["cli"])})
    if missing_cli:
        raise OrchestraError(f"not on PATH: {', '.join(missing_cli)}")
    workdir = Path(args.dir or os.getcwd()).expanduser().resolve()
    if not workdir.is_dir():
        raise OrchestraError(f"--dir {workdir} is not a directory")
    root = Path(args.runs_root).expanduser().resolve()
    ws = find_workspace(tree(), title)
    dsn, team_name = opts["store"], opts["team"]
    taken = store.run_ids(dsn) if dsn else frozenset()
    run = pick_run(root, args.run, ws, dsn=dsn, team_name=team_name, taken=taken)
    fresh = bool(dsn) and not run.exists()  # a new run of a store lineup: a Postgres run
    if fresh and run.name in taken:
        raise OrchestraError(f"run {run.name} is already in the database; pass another --run")
    on_pg = fresh or store.store_for(run).pg
    have = tabs_of(ws)
    refuse_changed_seats(roster_agents(run), seats, have)
    new = [s for s in seats if s["tab"] not in have]
    want_board = not args.no_board and BOARD_TAB not in have
    bind, port = opts["board_bind"], opts["board_port"]
    url = f"http://{bind}:{port}/" if on_pg else (run / "board.html").as_uri()
    if dsn and not on_pg:
        print(
            f"note: {run.name} keeps its record in files; a new {title} workspace starts on Postgres",
            file=sys.stderr,
        )
    running = [s["tab"] for s in seats if s["tab"] in have]
    if fresh and running:
        print(
            f"{len(running)} tabs of {title} were started for another run: they stay on it"
            " until they are closed and up runs again",
            file=sys.stderr,
        )

    if args.dry_run:
        print(run)
        print(
            f"workspace: {title} ({'add to ' + ws['ref'] if ws else 'create'}) in {workdir}"
        )
        if on_pg:
            print("record: " + ("new Postgres run" if fresh else "Postgres"))
        for s in seats:
            print(
                f"  {s['tab']}: {'exists, left alone' if s['tab'] in have else launch_line(s, run)}"
            )
        if want_board:
            print(f"  {BOARD_TAB}: browser on {url}")
        return 0

    notes: list[str] = []
    serve = on_pg and os.environ.get("ORCHESTRA_BOARD_SERVER") != "0"
    held = None
    if serve:  # a held port stops up here, before the new run
        held = board_server.check_port(bind, port)
    if fresh:
        store.new_run(
            run, dsn, team_name, run.name, teamrun.STATE / team_name / "board.lock",
            {"transport": "cmux", "run": run.name},
        )  # fmt: skip
    prepare_run(run, raw, opts["templates"], opts["paths"], workdir)
    if serve:
        url = board_server.ensure(run, bind, port)  # up before the board tab first loads
    if ws is None:
        # the workspace is made with one tab and every other tab is added in its own call: a create
        # carrying every tab lost its reply on most launches (2026-12-10)
        first = next((s for s in new if s["role"] == "orchestrator"), new[0])
        new = [s for s in new if s is not first]
        tab = {"type": "terminal", "name": first["tab"], "command": launch_line(first, run)}
        try:
            create_workspace(title, workdir, [tab | {"focus": True}])
        except OrchestraError:
            if serve:  # a failed launch leaves no board server it started holding the port
                stop_board(url, keep=held and held["pid"])
            raise
        ws = find_workspace(tree(), title) or read_back(title, [first["tab"]])
        # on record before the tabs settle, so no other run's watcher takes it by title
        write_roster(run, build_roster(run, ws, seats, workdir))
        have = tabs_of(ws)
        note = "created"
    else:
        note = f"existing {ws['ref']}"
    pane = (have.get("orchestrator") or next(iter(have.values()), {})).get("pane")
    where = ["--workspace", ws["ref"], *(["--pane", pane] if pane else [])]
    added = [
        (
            s["tab"],
            [
                "--type",
                "terminal",
                "--working-directory",
                str(workdir),
                "--command",
                launch_line(s, run),
            ],
        )
        for s in new
    ]
    if want_board:
        added.append((BOARD_TAB, ["--type", "browser", "--url", url]))
    for name, extra in added:
        out = cmux("new-surface", *where, *extra)
        ref = SURFACE_REF.search(out)
        if not ref:
            raise OrchestraError(
                f"cmux new-surface did not say which surface it made: {out.strip()[-200:]}"
            )
        try:
            cmux("rename-tab", "--workspace", ws["ref"], "--surface", ref.group(), name)
        except OrchestraError:
            # unnamed, it would not match its seat on a rerun, which would start the seat again
            try:
                cmux("close-surface", "--workspace", ws["ref"], "--surface", ref.group(), "--force")
            except OrchestraError as e:
                print(f"orchestra: close the unnamed tab {ref.group()} by hand: {e}", file=sys.stderr)
            raise
    if note != "created":
        note += f", added {len(added)} tabs" if added else ", nothing to add"
    ws = read_back(title, [s["tab"] for s in seats])
    roster = build_roster(run, ws, seats, workdir)
    kept = write_roster(run, roster, keep=note != "created")
    if not on_pg:
        refresh_board(run)
    start_watch(run)
    return report(
        run,
        f"{title} ({note})",
        workdir,
        roster,
        seats,
        kept,
        f"board: {url} (tab {BOARD_TAB}: {roster['board_surface'] or 'none'})",
        notes,
    )


def cmd_roster(args: argparse.Namespace) -> int:
    run = Path(args.run).expanduser().resolve()
    st = store.store_for(run)
    where = f"{run} (Postgres)" if st.pg else str(run / "agents.json")
    old = st.roster_data()
    if not isinstance(old, dict):
        raise OrchestraError(f"cannot read the roster of {where}")
    _, seats = load_lineup(run / "lineup.json", written=False)
    title = old.get("workspace_title") or DEFAULT_WORKSPACE
    ws = find_workspace(tree(), title)
    if ws is None:
        raise OrchestraError(f"workspace {title!r} is not open; start it with up")
    roster = build_roster(run, ws, seats, Path(old.get("dir") or os.getcwd()))
    kept = write_roster(run, roster)
    print(
        f"{where}: {len(roster['agents'])} tabs in {ws['ref']}{f' (old roster kept as {kept})' if kept else ''}"
    )
    gone = [s["tab"] for s in seats if s["tab"] not in roster["agents"]]
    if gone:
        print(f"missing: {', '.join(gone)}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="orchestra.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    up = sub.add_parser("up", help="start the lineup's tabs in a cmux workspace")
    up.add_argument("--lineup", required=True)
    up.add_argument("--runs-root", required=True)
    up.add_argument(
        "--dir", help="where the agents start (default: the current directory)"
    )
    up.add_argument("--run", help="run folder name (default: picked, see above)")
    up.add_argument(
        "--workspace",
        help=f"workspace title (default: the lineup's `workspace`, else {DEFAULT_WORKSPACE})",
    )
    up.add_argument(
        "--ssh", metavar="HOST", help="run the seats on HOST in a cmux ssh workspace"
    )
    up.add_argument("--no-board", action="store_true")
    up.add_argument("--dry-run", action="store_true")
    ro = sub.add_parser("roster", help="rewrite agents.json from the live workspace")
    ro.add_argument("--run", required=True)
    fi = sub.add_parser("files", help="(run by up --ssh on the seats' host)")
    fi.add_argument("--runs-root", required=True)
    fi.add_argument("--dir", required=True)
    fi.add_argument("--lineup-path", required=True)
    fi.add_argument("--workspace-title", required=True)
    fi.add_argument("--workspace-ref")
    fi.add_argument("--run")
    fi.add_argument("--clis", default="")
    fi.add_argument("--tag", default="mac")
    fi.add_argument("--write", action="store_true")
    sr = sub.add_parser("save-roster", help="(run by up --ssh on the seats' host)")
    sr.add_argument("--run", required=True)
    sr.add_argument("--repo", help="the repo whose PRs the run watches: TEAM_REPO on the Mac")
    args = p.parse_args(argv)
    commands = {
        "up": cmd_up,
        "roster": cmd_roster,
        "files": cmd_files,
        "save-roster": cmd_save_roster,
    }
    try:
        return commands[args.cmd](args)
    except (OrchestraError, team.TeamError, board.BoardError, pg.PgError, board_server.ServerError) as e:
        print(f"orchestra: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
