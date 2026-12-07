"""Every lineup's `rungs`: one rung per seat, so the lanes a team starts are fixed, and the
names are the roster's `model_window`s, so a rung never names a seat the lineup lacks."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PLUGINS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLUGINS / "agent-team" / "scripts"))
import orchestra

LINEUPS = sorted(
    p
    for p in [*(PLUGINS / "agent-team" / "lineups").glob("*.json"), *(PLUGINS / "issue-lanes" / "lineups").glob("*.json")]
    if not p.stem.endswith("roster")
)
RUNGS = ["MAX", "HIGH", "MEDIUM", "LOW"]


@pytest.mark.parametrize("path", LINEUPS, ids=lambda p: p.stem)
def test_every_seat_sits_on_exactly_one_rung(path):
    _, seats = orchestra.load_lineup(path)
    rungs = json.loads(path.read_text())["rungs"]
    assert list(rungs) == RUNGS
    named = [name for rung in RUNGS for name in rungs[rung]]
    assert len(named) == len(set(named)), f"a seat on two rungs in {path.name}"
    windows = {s["model_window"] for s in seats if s["role"] != "orchestrator"}
    assert set(named) == windows
