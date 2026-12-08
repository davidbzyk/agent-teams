"""roles: which skills the seat on a ticket reads, from skills/roles.toml."""

from __future__ import annotations

import tomllib
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "skills"


def skills(cls: str | None) -> list[str]:
    """The skill folders, under SKILLS, for a ticket of step class `cls`: everyone's, then its
    worker's (a builder's when the class names none)."""
    data = tomllib.loads((SKILLS / "roles.toml").read_text())
    workers = data["workers"]
    return workers["everyone"] + workers[data["classes"].get(cls, "builder")]
