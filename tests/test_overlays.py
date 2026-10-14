"""S5: the timeline overlays' logic (app/static/js/overlays.js) under Node:
location items and bands (known and assumed), the overlap rules (touching,
same-day, coarse and approximate dates), before birth and after death, the
readout's words, and which dismissals can go. The checks are in
tests/js/overlays_test.mjs."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent / "js" / "overlays_test.mjs"


def test_overlay_logic():
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPT)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and out.stdout.strip() == "ok", out.stderr or out.stdout
