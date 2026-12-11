"""store: where a run's record lives, behind one interface that board.py and team.py use.

A run is a folder (RUN_DIR, TEAM_RUN). Without a store.json in it, the record is the folder's own
files, as it always was (FileStore): tickets.jsonl, agents.json, messages.jsonl, logbook.md,
ledger.jsonl, and the board views. With one, the record is a Postgres database shared by every run
of the same team (PgStore), and the folder is only scratch: store.json, lineup.json, brief.md, and
msgs/ for long messages that seats read as files. store.json is

    {"store": "<postgres dsn>", "team": "<lineup name>", "run": "<run id>", "lock": "<path>"}

and `lock` is one file for the whole team, so seats of any run take turns writing the board.
Events, ledger rows and messages keep their file shapes as JSON bodies, so callers parse both
stores the same way.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import pg

STORE_FILE = "store.json"


def log_row(when: datetime, seat: str, pr: str | int | None, event: str, detail: str) -> str:
    """One logbook row as logbook.md holds it."""

    def cell(s: str) -> str:
        return s.replace("|", "/").strip()

    who = f"{seat} · PR {pr}" if pr else seat
    return f"| {when.strftime('%m-%d %H:%M')} | {cell(who)} | {cell(event)} | {cell(detail)} |"


def write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text)
    tmp.replace(path)


def torn_tail(path: Path) -> bool:
    """Whether the file's last byte is not a newline (a writer stopped mid-record)."""
    try:
        with path.open("rb") as f:
            f.seek(-1, os.SEEK_END)
            return f.read(1) != b"\n"
    except OSError:  # missing or empty
        return False


def append_lines(path: Path, records: list[Any], sync: bool = False) -> None:
    with path.open("a") as f:
        if torn_tail(path):  # a writer died mid-line: keep its fragment on a line of its own
            f.write("\n")
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        f.flush()
        if sync:
            os.fsync(f.fileno())


class FileStore:
    """The run folder's own files."""

    pg = False
    writes_views = True
    run_id = None  # the folder holds one run's events, so none is marked

    def __init__(self, run: Path):
        self.run = run

    def lock_path(self) -> Path:
        return self.run / "locks" / "board.lock"

    def event_lines(self) -> list[str]:
        path = self.run / "tickets.jsonl"
        if not path.exists():
            return []
        return path.read_text().split("\n")  # not splitlines(): U+2028 can sit inside a record

    def append_events(self, events: list[dict[str, Any]]) -> None:
        append_lines(self.run / "tickets.jsonl", events, sync=True)

    def roster_data(self) -> Any:
        """agents.json as parsed JSON; None when missing or unreadable."""
        try:
            return json.loads((self.run / "agents.json").read_bytes())  # bytes: a BOM is read, as team reads it
        except (OSError, ValueError):
            return None

    def other_workspaces(self) -> dict[str, list[tuple[Path, float]]]:
        """The cmux workspace ids that the rosters of the runs beside this one recorded, each with
        the folders of the runs that recorded it and when each took it (see `took_workspace`)."""
        out: dict[str, list[tuple[Path, float]]] = {}
        for path in self.run.parent.glob("*/agents.json"):
            if path.parent.name == self.run.name:
                continue
            try:
                wid = json.loads(path.read_text()).get("workspace_id")
                took = path.stat().st_mtime
            except (OSError, ValueError, AttributeError):  # unreadable, or not an object
                continue
            if wid:
                out.setdefault(wid, []).append((path.parent, took))
        return out

    def took_workspace(self) -> float:
        """When this run last took its workspace: the launch that wrote its roster, in epoch
        seconds; 0 when it has none."""
        try:
            return (self.run / "agents.json").stat().st_mtime
        except OSError:
            return 0.0

    def append_message(self, entry: dict[str, Any]) -> None:
        with (self.run / "messages.jsonl").open("a") as f:
            f.write(json.dumps(entry) + "\n")

    def ledger_lines(self) -> list[tuple[str, str]]:
        """(label for errors, JSON text) per ledger line."""
        path = self.run / "ledger.jsonl"
        lines = path.read_text().splitlines()
        return [(f"{path.name} line {i}", ln) for i, ln in enumerate(lines, 1)]

    def append_ledger(self, row: dict[str, Any]) -> None:
        append_lines(self.run / "ledger.jsonl", [row])

    def add_session(self, seat: str, session: str, transcript: str = "") -> None:
        """A CLI session the seat started and the file its CLI saves it in, a line of sessions.jsonl;
        a resumed one keeps its first line, and a later line gives it its file if that one had none."""
        if any(r["seat"] == seat and r["session_id"] == session and (r["transcript"] or not transcript)
               for r in self.sessions()):  # fmt: skip
            return
        append_lines(self.run / "sessions.jsonl", [{
            "seat": seat, "session_id": session, "transcript": transcript,
            "started": datetime.now().astimezone().isoformat(),
        }])

    def sessions(self) -> list[dict[str, Any]]:
        """This run's CLI sessions, oldest first: seat, session_id, transcript, started."""
        try:
            lines = (self.run / "sessions.jsonl").read_text(errors="replace").split("\n")  # a torn write spoils one line
        except OSError:
            return []
        got: dict[tuple[str, str], dict[str, Any]] = {}
        for ln in lines:
            try:
                r = json.loads(ln)
                key = (str(r["seat"]), str(r["session_id"]))
            except (ValueError, TypeError, KeyError):  # a torn or foreign line
                continue
            first = got.setdefault(key, {"seat": key[0], "session_id": key[1], "transcript": "",
                                          "started": r.get("started")})  # fmt: skip
            first["transcript"] = first["transcript"] or str(r.get("transcript") or "")
        return list(got.values())

    def log_rows(self, n: int) -> list[str]:
        try:
            lines = (self.run / "logbook.md").read_text().splitlines()
        except OSError:
            return []
        header = re.compile(r"^\|\s*(when|time)\s*\|", re.IGNORECASE)  # the table's header row
        rows = [ln for ln in lines if ln.startswith("| ") and not header.match(ln)]
        rows = [ln for ln in rows if not set(ln.replace("|", "").strip()) <= {"-", " "}]
        return rows[-n:] if n else rows


class PgStore:
    """The team's Postgres database; the run folder is scratch."""

    pg = True
    writes_views = False

    def __init__(self, run: Path, dsn: str, team: str, run_id: str, lock: Path):
        self.run, self.dsn, self.team, self.run_id, self.lock = run, dsn, team, run_id, lock

    def _rows(self, sql: str, **values: Any) -> list[dict[str, Any]]:
        return pg.rows(self.dsn, sql, team=self.team, run=self.run_id, **values)

    def _run(self, sql: str, **values: Any) -> None:
        pg.run(self.dsn, sql, team=self.team, run=self.run_id, **values)

    def lock_path(self) -> Path:
        return self.lock

    def event_lines(self) -> list[str]:
        """The team's events, every run's, each with the `run_id` it was recorded in."""
        got = self._rows("select body, run_id from events where team = :'team' order by n")
        return [json.dumps({**r["body"], "run_id": r["run_id"]}, ensure_ascii=False) for r in got]

    def append_events(self, events: list[dict[str, Any]]) -> None:
        self._run(
            "insert into events (team, run_id, body) "
            "select :'team', :'run', e.value "
            "from jsonb_array_elements(:'evs'::jsonb) with ordinality as e(value, i) order by e.i;",
            evs=json.dumps(events, ensure_ascii=False),
        )

    def roster_data(self) -> dict[str, Any] | None:
        got = self._rows(
            "select r.roster, coalesce((select json_agg(json_build_object('tab', s.tab, "
            "'body', s.body) order by s.ord, s.tab) from seats s "
            "where s.team = r.team and s.run_id = r.id), '[]') as seats "
            "from runs r where r.id = :'run'"
        )
        if not got:
            return None
        top = got[0]["roster"] if isinstance(got[0]["roster"], dict) else {}
        return {**top, "agents": {s["tab"]: s["body"] for s in got[0]["seats"]}}

    def write_roster(self, data: dict[str, Any]) -> None:
        """Make the run's seats and roster top level match `data` (agents.json's shape). A seat of
        this run that `data` no longer lists leaves the run (its row and history stay)."""
        agents = data.get("agents") or {}
        if isinstance(agents, list):
            agents = {str(a.get("tab_title")): a for a in agents if isinstance(a, dict)}
        seats = [{"tab": t, "ord": i, "body": a} for i, (t, a) in enumerate(agents.items())]
        top = {k: v for k, v in data.items() if k != "agents"}
        self._run(
            "update runs set roster = :'top'::jsonb where id = :'run';\n"
            "update seats set run_id = null where team = :'team' and run_id = :'run' "
            "and not (tab = any (select jsonb_array_elements_text(:'tabs'::jsonb)));\n"
            "insert into seats (team, tab, run_id, ord, body) "
            "select :'team', s->>'tab', :'run', (s->>'ord')::int, s->'body' "
            "from jsonb_array_elements(:'seats'::jsonb) s "
            "on conflict (team, tab) do update set "
            "started = case when seats.run_id is distinct from excluded.run_id "
            "then now() else seats.started end, "
            "run_id = excluded.run_id, ord = excluded.ord, body = excluded.body, last_seen = now();",
            top=json.dumps(top, ensure_ascii=False),
            tabs=json.dumps(list(agents)),
            seats=json.dumps(seats, ensure_ascii=False),
        )

    # when a run took its workspace: its start, or a later launch that brought a seat into it
    TOOK = (
        "extract(epoch from greatest(r.started, "
        "(select max(s.started) from seats s where s.run_id = r.id)))"
    )

    def other_workspaces(self) -> dict[str, list[tuple[Path, float]]]:
        """The cmux workspace ids that the other runs of this team recorded, each with the scratch
        folders of the runs that recorded it and when each took it (see `took_workspace`)."""
        got = self._rows(
            f"select r.roster->>'workspace_id' as wid, r.scratch, {self.TOOK} as took from runs r "
            "where r.team = :'team' and r.id <> :'run' and r.roster->>'workspace_id' is not null"
        )
        out: dict[str, list[tuple[Path, float]]] = {}
        for r in got:
            out.setdefault(r["wid"], []).append((Path(r["scratch"]), float(r["took"])))
        return out

    def took_workspace(self) -> float:
        """When this run last took its workspace: its start, or the latest launch that brought one
        of its seats in, in epoch seconds."""
        got = self._rows(f"select {self.TOOK} as took from runs r where r.id = :'run'")
        return float(got[0]["took"]) if got else 0.0

    def append_message(self, entry: dict[str, Any]) -> None:
        self._run(
            "insert into messages (team, run_id, body) values (:'team', :'run', :'b'::jsonb);",
            b=json.dumps(entry, ensure_ascii=False),
        )

    def ledger_lines(self) -> list[tuple[str, str]]:
        got = self._rows("select n, body from ledger where team = :'team' order by n")
        return [(f"ledger row {r['n']}", json.dumps(r["body"], ensure_ascii=False)) for r in got]

    def append_ledger(self, row: dict[str, Any]) -> None:
        self._run(
            "insert into ledger (team, run_id, body) values (:'team', :'run', :'b'::jsonb);",
            b=json.dumps(row, ensure_ascii=False),
        )

    def append_log(self, seat: str, event: str, detail: str, pr: str | None) -> None:
        self._run(
            "insert into logbook (team, run_id, seat, event, detail, pr) "
            "values (:'team', :'run', :'seat', :'event', :'detail', nullif(:'pr', ''));",
            seat=seat, event=event, detail=detail, pr=pr or "",
        )

    def log_rows(self, n: int) -> list[str]:
        got = self._rows(
            "select * from (select n, ts, seat, event, detail, pr from logbook "
            "where team = :'team' order by n desc limit nullif(:'n', '0')::int) t order by n",
            n=str(n),
        )
        return [
            log_row(datetime.fromisoformat(r["ts"]).astimezone(), r["seat"], r["pr"],
                    r["event"], r["detail"])
            for r in got
        ]

    def add_session(self, seat: str, session: str, transcript: str = "") -> None:
        """A CLI session the seat started, and the file its CLI saves it in; a resumed one keeps its row
        in the run, and gets its file if that row had none; a later run that resumes it has its own."""
        self._run(
            "insert into sessions (team, run_id, seat, session_id, transcript) "
            "values (:'team', :'run', :'seat', :'sid', :'file') "
            "on conflict (team, run_id, seat, session_id) do update set transcript = excluded.transcript "
            "where sessions.transcript = '';",
            seat=seat, sid=session, file=transcript,
        )

    def sessions(self) -> list[dict[str, Any]]:
        """This run's CLI sessions, oldest first: seat, session_id, transcript, started."""
        return self._rows(
            "select seat, session_id, transcript, started from sessions "
            "where team = :'team' and run_id = :'run' order by started, seat"
        )

    def append_comment(self, ticket: str, by: str, body: str) -> None:
        self._run(
            "insert into comments (team, run_id, ticket, by, body) "
            "values (:'team', :'run', :'ticket', :'by', :'body');",
            ticket=ticket, by=by, body=body,
        )

    def comments(self, ticket: str | None = None) -> list[dict[str, Any]]:
        """The team's comments, oldest first: one ticket's when named. Each has n, ts (ISO text),
        by, ticket and body."""
        return self._rows(
            "select n, ts, by, ticket, body from comments where team = :'team' "
            "and (:'ticket' = '' or ticket = :'ticket') order by n",
            ticket=ticket or "",
        )


def store_for(run: Path) -> FileStore | PgStore:
    cfg = run / STORE_FILE
    if not cfg.is_file():
        return FileStore(run)
    try:
        data = json.loads(cfg.read_text())
        return PgStore(run, data["store"], data["team"], data["run"], Path(data["lock"]))
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise pg.PgError(f"{cfg} is not a usable store file ({e})")


def new_run(scratch: Path, dsn: str, team: str, run_id: str, lock: Path,
            roster_top: dict[str, Any] | None = None) -> PgStore:
    """Make a Postgres-backed run: its `runs` row, then its scratch folder, store.json and msgs/. The
    row comes first, so a run the database would not take leaves no folder to be mistaken for one."""
    if scratch.exists():
        raise FileExistsError(f"{scratch} already exists")
    lock.parent.mkdir(parents=True, exist_ok=True)
    s = PgStore(scratch, dsn, team, run_id, lock)
    s._run(
        "insert into runs (id, team, scratch, roster) values (:'run', :'team', :'scratch', :'top'::jsonb);",
        scratch=str(scratch), top=json.dumps(roster_top or {}),
    )
    made = False
    try:
        scratch.mkdir(parents=True)  # fails if another process made it meanwhile, which is then not ours
        made = True
        (scratch / "msgs").mkdir()
        write_atomic(scratch / STORE_FILE, json.dumps(
            {"store": dsn, "team": team, "run": run_id, "lock": str(lock)}, indent=2) + "\n")
    except OSError:  # undone, row and folder, so the id is free and a retry starts clean
        s._run("delete from runs where id = :'run';")
        if made:
            shutil.rmtree(scratch, ignore_errors=True)
        raise
    return s


def run_ids(dsn: str) -> set[str]:
    """Every run id in the database, of any team: an id is the runs table's key."""
    return {r["id"] for r in pg.rows(dsn, "select id from runs")}


def run_for_lanes(dsn: str, team: str, title: str, root: Path) -> Path | None:
    """The scratch folder of the team's newest run of the lanes workspace with this title, under
    `root`. Only a folder that still holds its store.json counts."""
    got = pg.rows(
        dsn,
        "select scratch from runs where team = :'team' and roster->>'lanes_workspace' = :'title' "
        "order by started desc, id desc",
        team=team, title=title,
    )
    runs = (Path(r["scratch"]) for r in got)
    return next((p for p in runs if p.parent == root and (p / STORE_FILE).is_file()), None)


def seat_runs(dsn: str, team: str) -> list[dict[str, Any]]:
    """Each of the team's seats on a run: its tab, the run's scratch folder and the seat's agents.json
    entry. A seat is on one run at a time."""
    return pg.rows(
        dsn,
        "select s.tab, r.scratch, s.body from seats s join runs r on r.team = s.team and r.id = s.run_id "
        "where s.team = :'team'",
        team=team,
    )


def team_has_runs(dsn: str, team: str) -> bool:
    return bool(pg.rows(dsn, "select 1 as x from runs where team = :'team' limit 1", team=team))


def names_workspace(roster: dict[str, Any], ws: dict[str, Any]) -> bool:
    """Whether a roster names this live workspace: by cmux's id for it when both have one (a ref
    is handed out again after a cmux restart, the id is not), else by its ref."""
    if roster.get("workspace_id") and ws.get("id"):
        return roster["workspace_id"] == ws["id"]
    return bool(ws.get("ref")) and roster.get("workspace") == ws.get("ref")


def run_for_workspace(
    dsn: str, team: str, ref: str | None, title: str | None, wid: str | None = None
) -> Path | None:
    """The scratch folder of the team's run whose roster names this workspace (`wid` is cmux's id
    for it): the run that recorded that id, renamed or not; else by title, the one that names its
    ref (as names_workspace: only when the ids cannot be compared) before the newest. The ref
    alone counts only for a roster that recorded no title, as in live_tabs: after a restart the
    ref can name another workspace. Only a folder that still holds its store.json counts."""
    got = pg.rows(
        dsn,
        "select scratch from runs where team = :'team' "
        "and (roster->>'workspace_id' = nullif(:'wid', '') "
        "or roster->>'workspace_title' = nullif(:'title', '') "
        "or (roster->>'workspace' = nullif(:'ref', '') "
        "and coalesce(roster->>'workspace_title', '') = '')) "
        "order by coalesce(roster->>'workspace_id' = nullif(:'wid', ''), false) desc, "
        "coalesce((:'wid' = '' or coalesce(roster->>'workspace_id', '') = '') "
        "and roster->>'workspace' = nullif(:'ref', ''), false) desc, "
        "started desc, id desc",
        team=team, ref=ref or "", title=title or "", wid=wid or "",
    )
    for r in got:
        folder = Path(r["scratch"])
        if (folder / STORE_FILE).is_file():
            return folder
    return None
