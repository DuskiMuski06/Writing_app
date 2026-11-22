"""The pane layout model (app/static/js/panelayout.js) under Node: finding, taking
and placing items in the column layout, swapping, the one-step walk and its
dry run, the stack placement CSS, the minimum-height check and the v1 to v2
layout migration, in tests/js/panelayout_test.mjs."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent / "js"


def test_panelayout_module():
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPTS / "panelayout_test.mjs")], capture_output=True, text=True, timeout=120)
    lines = out.stdout.strip().splitlines()
    assert out.returncode == 0 and lines and lines[-1] == "ok", out.stderr or out.stdout
