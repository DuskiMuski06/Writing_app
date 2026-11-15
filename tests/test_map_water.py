"""Phase 4's map modules under Node, in tests/js/map_water_test.mjs: hillshade, sea depth,
contours, the height-map view and downsampling (map/shading.js, map/terrain.js), river
cells, simplifying and the downhill tracer (map/rivers.js), the height brush
(map/elevation.js) and the model's clamped window and river plane (map/model.js)."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent / "js"


def test_map_water():
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPTS / "map_water_test.mjs")], capture_output=True, text=True, timeout=120)
    lines = out.stdout.strip().splitlines()
    assert out.returncode == 0 and lines and lines[-1] == "ok", out.stderr or out.stdout
