"""importrun: move a run that keeps its record in files into the team's Postgres record.

The Mac's runs kept their record in the run folder (tickets.jsonl, logbook.md, ledger.jsonl,
messages.jsonl, agents.json). When the Mac first starts on Postgres, its newest file run is imported
whole, once, so the new run's board carries on with the same tickets, grades and history:

  newest_file_run(root, tag)   the folder named MM-DD-YY-<tag> or MM-DD-YY-<tag>-<letter> that holds
                               tickets.jsonl, newest by that file's change time
  import_file_run(src, dsn, team)
                               one transaction: a runs row (id = the folder's name), then every
                               event, ledger row, message and logbook row, in file order. A run id
                               that is already in the database is refused. The folder is only read.
  carry_files(src, dst)        copy plans/ and team.toml to the new run's folder

A logbook row is `| mm-dd HH:MM | seat[ · PR n] | event | detail |` in local time with no year; the
year is the one that puts the row nearest the run's first event (a run can cross New Year). A row
that does not parse is kept whole as the detail of a row by seat `import`, event `unparsed`. A line
of tickets.jsonl, ledger.jsonl or messages.jsonl that is not a JSON object (a writer stopped
mid-record) cannot be kept and is counted as skipped.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pg
import store

TIME_CELL = re.compile(r"^(\d\d)-(\d\d) (\d\d):(\d\d)$")
WHO_PR = re.compile(r"^(.+?) · PR (.+)$")


def newest_file_run(root: Path, tag: str = "mac") -> Path | None:
    name = re.compile(rf"^\d\d-\d\d-\d\d-{re.escape(tag)}(-[a-z])?$")
    try:
        found = [d for d in root.iterdir() if name.match(d.name) and (d / "tickets.jsonl").is_file()]
    except OSError:
        return None
    return max(found, key=lambda d: (d / "tickets.jsonl").stat().st_mtime, default=None)


def json_objects(lines: list[str]) -> tuple[list[dict[str, Any]], int]:
    """The lines that are JSON objects, in order, and how many other non-blank lines there were."""
    out, bad = [], 0
    for ln in lines:
        if not ln.strip():
            continue
        try:
            obj = json.loads(ln)
        except ValueError:
            bad += 1
            continue
        if isinstance(obj, dict):
            out.append(obj)
        else:
            bad += 1
    return out, bad


def row_time(cells: list[str], first: datetime) -> datetime | None:
    """The row's local time, in the year nearest the run's first event."""
    m = TIME_CELL.match(cells[0])
    if not m:
        return None
    month, day, hour, minute = map(int, m.groups())
    options = []
    for year in (first.year - 1, first.year, first.year + 1):
        try:
            options.append(datetime(year, month, day, hour, minute).astimezone())
        except ValueError:  # no such day (02-29 in another year, 13-01)
            continue
    return min(options, key=lambda t: abs(t - first), default=None)


def log_entries(src: Path, first: datetime) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    last = first
    for row in store.FileStore(src).log_rows(0):
        line = row.strip()
        cells = [c.strip() for c in line[1:-1].split("|")] if line.endswith("|") else []
        when = row_time(cells, first) if len(cells) >= 4 and cells[1] and cells[2] else None
        if when is None:
            out.append({"ts": last.isoformat(), "seat": "import", "event": "unparsed",
                        "detail": line, "pr": None})  # fmt: skip
            continue
        seat, pr = cells[1], None
        m = WHO_PR.match(seat)
        if m:
            seat, pr = m.group(1).strip(), m.group(2).strip()
        out.append({"ts": when.isoformat(), "seat": seat, "event": cells[2],
                    "detail": " | ".join(cells[3:]), "pr": pr})  # fmt: skip
        last = when
    return out


def import_file_run(src: Path, dsn: str, team: str) -> dict[str, int]:
    """Copy the file run at `src` into `team`'s Postgres record as run `src.name`; returns how many
    rows of each kind went in, and how many unreadable lines were skipped."""
    if src.name in store.run_ids(dsn):
        raise pg.PgError(f"run {src.name} is already imported (it is in the runs table)")
    fs = store.FileStore(src)
    events, bad_events = json_objects(fs.event_lines())
    ledger, bad_ledger = json_objects(
        [ln for _, ln in fs.ledger_lines()] if (src / "ledger.jsonl").is_file() else []
    )
    msgs_path = src / "messages.jsonl"
    messages, bad_msgs = json_objects(msgs_path.read_text().split("\n") if msgs_path.is_file() else [])
    try:
        first = datetime.fromisoformat(events[0]["ts"]).astimezone()
    except (IndexError, KeyError, TypeError, ValueError):
        first = datetime.fromtimestamp(src.stat().st_mtime, UTC).astimezone()
    logs = log_entries(src, first)
    roster = fs.roster_data()
    top = {k: v for k, v in roster.items() if k != "agents"} if isinstance(roster, dict) else {}

    def each(table: str, var: str) -> str:
        return (
            f"insert into {table} (team, run_id, body) select :'team', :'run', e.value "
            f"from jsonb_array_elements(:'{var}'::jsonb) with ordinality as e(value, i) order by e.i;\n"
        )

    pg.run(
        dsn,
        "insert into runs (id, team, scratch, started, roster) "
        "values (:'run', :'team', :'scratch', :'started'::timestamptz, :'top'::jsonb);\n"
        + each("events", "evs") + each("ledger", "led") + each("messages", "msgs")
        + "insert into logbook (team, run_id, ts, seat, event, detail, pr) "
        "select :'team', :'run', (l.r->>'ts')::timestamptz, l.r->>'seat', l.r->>'event', "
        "l.r->>'detail', l.r->>'pr' "
        "from jsonb_array_elements(:'logs'::jsonb) with ordinality as l(r, i) order by l.i;\n",
        run=src.name, team=team, scratch=str(src), started=first.isoformat(),
        top=json.dumps(top, ensure_ascii=False),
        evs=json.dumps(events, ensure_ascii=False),
        led=json.dumps(ledger, ensure_ascii=False),
        msgs=json.dumps(messages, ensure_ascii=False),
        logs=json.dumps(logs, ensure_ascii=False),
    )
    return {
        "events": len(events), "ledger": len(ledger), "messages": len(messages),
        "logbook": len(logs), "skipped": bad_events + bad_ledger + bad_msgs,
    }  # fmt: skip


def carry_files(src: Path, dst: Path) -> list[str]:
    """Copy the old run's plans/ and team.toml into the new run's folder; returns what was copied."""
    done = []
    if (src / "plans").is_dir():
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src / "plans", dst / "plans", dirs_exist_ok=True)
        done.append("plans")
    if (src / "team.toml").is_file():
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / "team.toml", dst / "team.toml")
        done.append("team.toml")
    return done
