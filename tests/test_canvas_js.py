"""The canvas's undo history, drawing-order and copying arithmetic
(app/static/js/kinds/canvasops.js, §25) under Node, in tests/js/canvasops_test.mjs."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent / "js"


def test_canvas_history_order_and_copying():
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPTS / "canvasops_test.mjs")], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0 and out.stdout.strip() == "ok", out.stderr or out.stdout


def test_canvas_snapping_aligning_and_arranging():
    """§25 P4: app/static/js/kinds/canvaslayout.js, in tests/js/canvaslayout_test.mjs."""
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPTS / "canvaslayout_test.mjs")], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0 and out.stdout.strip() == "ok", out.stderr or out.stdout


def test_note_formatting_model():
    """§25 P5: app/static/js/kinds/canvasrich.js, in tests/js/canvasrich_test.mjs."""
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPTS / "canvasrich_test.mjs")], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "ok"
