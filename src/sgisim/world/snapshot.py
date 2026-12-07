"""Snapshots: a full WorldState as YAML or JSON (same shape as state in run logs)."""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from sgisim.world.state import WorldState


def load_snapshot(path: str | Path) -> WorldState:
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    data = json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)
    return WorldState.model_validate(data)


def dump_snapshot(state: WorldState, path: str | Path) -> None:
    path = Path(path)
    data = state.model_dump(mode="json")
    if path.suffix == ".json":
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    else:
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
