"""Phase 6's map modules under Node: the keyframes' political layer (map/political.js, in
tests/js/map_political_test.mjs) and characters on a map (map/positions.js, in
tests/js/map_positions_test.mjs)."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent / "js"


def run_script(name):
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPTS / name)], capture_output=True, text=True, timeout=120)
    lines = out.stdout.strip().splitlines()
    assert out.returncode == 0 and lines and lines[-1] == "ok", out.stderr or out.stdout


def test_map_political_js():
    run_script("map_political_test.mjs")


def test_map_positions_js():
    run_script("map_positions_test.mjs")
