"""The several-windows helpers (app/static/js/windowlayouts.js) under Node: the
timestamp of a saved window layout, which saved layout a window starts with, which
saved layouts are old enough to remove, the lowest free window number and a
window's name, in tests/js/windowlayouts_test.mjs."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent / "js"


def test_windowlayouts_module():
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPTS / "windowlayouts_test.mjs")], capture_output=True, text=True, timeout=120)
    lines = out.stdout.strip().splitlines()
    assert out.returncode == 0 and lines and lines[-1] == "ok", out.stderr or out.stdout
