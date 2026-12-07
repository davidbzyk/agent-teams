"""Every lineup's `rungs`: each seat on one rung, or on XHIGH and HIGH both, where its launch effort
picks, so the lanes a team starts are fixed; and the names are the roster's `model_window`s, so a
rung never names a seat the lineup lacks."""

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
RUNGS = ["XHIGH", "HIGH", "MEDIUM", "LOW"]


@pytest.mark.parametrize("path", LINEUPS, ids=lambda p: p.stem)
def test_every_seat_sits_on_one_rung_or_on_both_top_rungs(path):
    _, seats = orchestra.load_lineup(path)
    rungs = json.loads(path.read_text())["rungs"]
    assert list(rungs) == RUNGS
    for name in {n for names in rungs.values() for n in names}:
        on = [r for r in RUNGS if name in rungs[r]]
        assert len(on) == 1 or on == ["XHIGH", "HIGH"], f"{name} on {on} in {path.name}"
    named = {n for names in rungs.values() for n in names}
    windows = {s["model_window"] for s in seats if s["role"] != "orchestrator"}
    assert named == windows
