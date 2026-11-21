"""The day and night look of painted terrain: app/map_data/looks.json, checked as
the server loads it, and drawn by map/terrain.js under Node (tests/js/map_look_test.mjs)."""
import shutil
import subprocess
from pathlib import Path

import pytest

from app import map_library

SCRIPTS = Path(__file__).resolve().parent / "js"


def test_the_look_loads_with_a_day_and_a_night():
    look = map_library.builtin_look()
    assert set(look["times"]) == {"day", "night"}
    ids = map_library.builtin_terrain_ids()
    night = look["times"]["night"]["terrains"]
    assert set(night) == ids, "every built-in terrain has a night of its own"
    assert all(3 <= len(shape["ramp"]) <= 6 for shape in night.values())
    for shape in look["times"]["day"]["terrains"].values():
        for motif in shape.get("motifs", []):
            assert all(name in look["sprites"] for name in motif["sprites"])
            assert 0 < motif["density"] <= 1 and motif["grid"] >= 2
    assert all(len(rows) <= map_library.MAX_SPRITE_SIDE and len(rows[0]) <= map_library.MAX_SPRITE_SIDE
               for rows in look["sprites"].values())


def test_the_look_draws_under_node():
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPTS / "map_look_test.mjs")], capture_output=True, text=True, timeout=120)
    lines = out.stdout.strip().splitlines()
    assert out.returncode == 0 and lines and lines[-1] == "ok", out.stderr or out.stdout
