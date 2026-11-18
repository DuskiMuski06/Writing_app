"""Phase 7's map picture export under Node, in tests/js/map_export_test.mjs: the pure PNG part of map/export.js
(CRC, chunks, row filters, the strip writer decoded by the test's own reader, the sizes)."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent / "js"


def test_map_export_js():
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPTS / "map_export_test.mjs")], capture_output=True, text=True, timeout=120)
    lines = out.stdout.strip().splitlines()
    assert out.returncode == 0 and lines and lines[-1] == "ok", out.stderr or out.stdout
