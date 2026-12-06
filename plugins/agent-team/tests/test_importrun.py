"""importrun.py: the Mac's newest file run moves into the team's Postgres whole, once, and the file
run is left as it was."""

from __future__ import annotations

import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
TEMPLATES = Path(__file__).resolve().parents[1] / "templates" / "team-run"
sys.path.insert(0, str(SCRIPTS))
import board
import importrun
import pg
import store
import team

ROSTER = {
    "run": "11-27-26-mac-a",
    "transport": "cmux",
    "workspace": "workspace:3",
    "workspace_title": "Mac Orchestra",
    "agents": {
        "orchestrator": {"tab_title": "orchestrator", "role": "orchestrator", "surface": "surface:1"},
        "agent1": {"tab_title": "agent1", "model": "opus", "surface": "surface:2"},
    },
}  # fmt: skip

LEDGER_ROW = {"round": 1, "dataset": "d1", "step": "build", "tab": "agent1",
              "started": "2026-11-27T10:00:00Z", "outcome": "pass"}  # fmt: skip


@pytest.fixture
def src(tmp_path, monkeypatch):
    """A file run as the Mac keeps it: tickets taken, put back, done and graded, a logbook, a
    ledger row and a message."""
    monkeypatch.delenv("TEAM_SEAT", raising=False)
    monkeypatch.delenv("TEAM_RUN", raising=False)
    monkeypatch.setenv("BOARD_LIVE", "0")
    r = tmp_path / "runs" / "11-27-26-mac-a"
    r.mkdir(parents=True)
    (r / "agents.json").write_text(json.dumps(ROSTER))
    shutil.copy(TEMPLATES / "logbook.md", r / "logbook.md")
    (r / "ledger.jsonl").write_text("")

    def bd(*argv):
        assert board.main(["--run", str(r), *argv]) == 0

    bd("add", "first", "--seat", "user")
    bd("add", "second", "--seat", "user")
    bd("take", "T1", "--seat", "agent1")
    bd("put", "T1", "ready for review", "--pr", "2911", "--seat", "agent1")
    bd("done", "T1", "merged", "--seat", "orchestrator")
    bd("grade", "T1", "A", "clean", "--seat", "user")
    for argv in (
        ["log", "agent1", "started", "T1: the first one"],
        ["log", "agent1", "PR open", "ready for review", "--pr", "2911"],
        ["ledger", json.dumps(LEDGER_ROW)],
    ):
        assert team.main(["--run", str(r), *argv]) == 0
    with (r / "messages.jsonl").open("a") as f:
        f.write(json.dumps({"ts": "2026-11-27T10:05:00Z", "from": "orchestrator", "to": "agent1",
                            "text": "take T1"}) + "\n")  # fmt: skip
    (r / "plans").mkdir()
    (r / "plans" / "T1.md").write_text("# T1 plan\n")
    (r / "team.toml").write_text('name = "mac"\n')
    return r


def count(dsn: str, table: str, run_id: str) -> int:
    got = pg.rows(dsn, f"select count(*) as c from {table} where run_id = :'r'", r=run_id)
    return int(got[0]["c"])


def new_run(tmp_path: Path, dsn: str) -> Path:
    r = tmp_path / "new"
    store.new_run(r, dsn, "mac", "new", tmp_path / "mac.lock").write_roster(ROSTER)
    return r


def snapshot(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_newest_file_run_picks_this_macs_newest_with_a_record(tmp_path):
    root = tmp_path / "runs"
    for name, mtime in (("11-18-26-mac", 1000), ("11-27-26-mac-a", 2000), ("11-27-26-macbookpro", 3000)):
        (root / name).mkdir(parents=True)
        (root / name / "tickets.jsonl").write_text("{}\n")
        os.utime(root / name / "tickets.jsonl", (mtime, mtime))
    (root / "11-28-26-mac").mkdir()  # newest, but holds no record
    (root / "notes.md").write_text("x")
    assert importrun.newest_file_run(root) == root / "11-27-26-mac-a"
    assert importrun.newest_file_run(root, tag="macbookpro") == root / "11-27-26-macbookpro"
    assert importrun.newest_file_run(tmp_path / "nowhere") is None


def test_only_the_mac_team_imports_the_file_runs_a_second_mac_team_shares_a_root_with(tmp_path):
    import orchestra

    root = tmp_path / "runs"
    (root / "11-27-26-mac").mkdir(parents=True)
    (root / "11-27-26-mac" / "tickets.jsonl").write_text("{}\n")
    assert orchestra.legacy_file_run(root, "mac") == root / "11-27-26-mac"
    assert orchestra.legacy_file_run(root, "mac-b") is None


def test_import_carries_tickets_grades_and_history(src, tmp_path, pg_dsn, capsys):
    got = importrun.import_file_run(src, pg_dsn, "mac")
    assert got == {"events": 6, "ledger": 1, "messages": 1, "logbook": 2, "skipped": 0}
    dst = new_run(tmp_path, pg_dsn)
    file_events, pg_events = board.read_events(src)[0], board.read_events(dst)[0]
    assert pg_events == file_events
    assert board.fold(pg_events) == board.fold(file_events)
    assert board.cards(pg_events, board.fold(pg_events)) == board.cards(file_events, board.fold(file_events))
    capsys.readouterr()
    assert team.main(["--run", str(dst), "logbook", "-n", "0"]) == 0
    assert capsys.readouterr().out.splitlines() == store.FileStore(src).log_rows(0)
    assert count(pg_dsn, "ledger", src.name) == 1 and count(pg_dsn, "messages", src.name) == 1
    (run,) = pg.rows(pg_dsn, "select id, team, scratch, started, roster from runs where id = :'r'", r=src.name)
    assert run["team"] == "mac" and run["scratch"] == str(src)
    assert run["roster"] == {k: v for k, v in ROSTER.items() if k != "agents"}
    first = datetime.fromisoformat(file_events[0]["ts"])
    assert datetime.fromisoformat(run["started"]) == first


def test_an_unparsed_logbook_row_is_kept_as_detail(src, pg_dsn):
    with (src / "logbook.md").open("a") as f:
        f.write("| garbage |\n")
    assert importrun.import_file_run(src, pg_dsn, "mac")["logbook"] == 3
    rows = pg.rows(pg_dsn, "select seat, event, detail from logbook where run_id = :'r' order by n", r=src.name)
    assert rows[-1] == {"seat": "import", "event": "unparsed", "detail": "| garbage |"}


def test_logbook_rows_take_the_year_of_the_first_event(src, pg_dsn):
    lines = (src / "tickets.jsonl").read_text().splitlines()
    first = json.loads(lines[0])
    first["ts"] = "2026-11-27T15:00:00+00:00"  # the run starts on a known day, whenever this runs
    (src / "tickets.jsonl").write_text("\n".join([json.dumps(first), *lines[1:]]) + "\n")
    with (src / "logbook.md").open("a") as f:
        f.write("| 11-28 01:05 | agent1 · PR 2911 | pushed | x |\n")
        f.write("| 01-02 09:30 | agent1 | started | after New Year |\n")
    importrun.import_file_run(src, pg_dsn, "mac")
    rows = pg.rows(pg_dsn, "select ts, seat, event, detail, pr from logbook where run_id = :'r' order by n",
                   r=src.name)  # fmt: skip
    pushed, new_year = rows[-2], rows[-1]
    when = datetime.fromisoformat(pushed["ts"]).astimezone()
    assert (when.year, when.month, when.day, when.hour, when.minute) == (2026, 11, 28, 1, 5)
    assert (pushed["seat"], pushed["event"], pushed["detail"], pushed["pr"]) == ("agent1", "pushed", "x", "2911")
    assert datetime.fromisoformat(new_year["ts"]).astimezone().year == 2027  # the run crossed New Year


def test_a_second_import_is_refused_and_changes_nothing(src, pg_dsn):
    importrun.import_file_run(src, pg_dsn, "mac")
    before = {t: count(pg_dsn, t, src.name) for t in ("events", "ledger", "messages", "logbook")}
    with pytest.raises(pg.PgError, match="already imported"):
        importrun.import_file_run(src, pg_dsn, "mac")
    assert {t: count(pg_dsn, t, src.name) for t in before} == before


def test_a_torn_line_is_counted_and_the_rest_imported(src, pg_dsn):
    with (src / "tickets.jsonl").open("a") as f:
        f.write('{"op": "add", "id": "T9", "ti')  # a writer stopped mid-record
    got = importrun.import_file_run(src, pg_dsn, "mac")
    assert got["events"] == 6 and got["skipped"] == 1


def test_the_import_leaves_the_file_run_untouched(src, pg_dsn):
    before = snapshot(src)
    importrun.import_file_run(src, pg_dsn, "mac")
    assert snapshot(src) == before


def test_carry_files_copies_plans_and_team_toml(src, tmp_path):
    dst = tmp_path / "dst"
    dst.mkdir()
    assert importrun.carry_files(src, dst) == ["plans", "team.toml"]
    assert (dst / "plans" / "T1.md").read_text() == "# T1 plan\n"
    assert (dst / "team.toml").read_text() == 'name = "mac"\n'
    bare = tmp_path / "bare"
    bare.mkdir()
    assert importrun.carry_files(bare, tmp_path / "dst2") == []
