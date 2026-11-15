"""The map's JS modules under Node: zoom and tile arithmetic (map/tiles.js), the
in-memory cells (map/model.js) and the editor coordination (map/session.js, with a
fake BroadcastChannel), in tests/js/map_test.mjs; the painting tools' geometry (map/tools.js), undo
(map/undo.js) and the model's editing methods, in tests/js/map_tools_test.mjs."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent / "js"


def test_map_modules():
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPTS / "map_test.mjs")], capture_output=True, text=True, timeout=120)
    lines = out.stdout.strip().splitlines()
    assert out.returncode == 0 and lines and lines[-1] == "ok", out.stderr or out.stdout


def test_map_tools():
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPTS / "map_tools_test.mjs")], capture_output=True, text=True, timeout=120)
    lines = out.stdout.strip().splitlines()
    assert out.returncode == 0 and lines and lines[-1] == "ok", out.stderr or out.stdout
