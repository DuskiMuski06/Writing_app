"""Phase 5's map modules under Node, in tests/js/map_overlays_test.mjs: overlay layers and
their geometry (map/overlays.js) and the scale, units and travel times (map/scale.js)."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent / "js"


def test_map_overlays_js():
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPTS / "map_overlays_test.mjs")], capture_output=True, text=True, timeout=120)
    lines = out.stdout.strip().splitlines()
    assert out.returncode == 0 and lines and lines[-1] == "ok", out.stderr or out.stdout
