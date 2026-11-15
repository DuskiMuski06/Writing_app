"""Terrain rendering (map/terrain.js) under Node: golden images of small fixture grids
(texture, edge blending, outlines, shorelines, unpainted cells, a level-1 downsample)
in tests/fixtures/map_render/, with the rules checked independently, in
tests/js/map_render_test.mjs. Regenerate the goldens with
`node tests/js/map_render_test.mjs --write` and look at them before committing."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent / "js"


def test_map_render():
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPTS / "map_render_test.mjs")], capture_output=True, text=True, timeout=120)
    lines = out.stdout.strip().splitlines()
    assert out.returncode == 0 and lines and lines[-1] == "ok", out.stderr or out.stdout
