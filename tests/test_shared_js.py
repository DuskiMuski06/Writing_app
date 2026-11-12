"""Shared JS modules under Node: the spatial grid (app/static/js/spatialgrid.js),
the byte-budget LRU cache (lrucache.js) and the worker pool (workerpool.js, with a
fake Worker), in tests/js/shared_test.mjs; and, in tests/js/perf_test.mjs, the
virtual list's arithmetic (virtuallist.js), the graph layout giving the same
positions in one go, in steps and in its worker (graphlayout.js,
workers/graphlayout.js), and the graph's line clipping (kinds/relations.js)."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent / "js"


def run(script):
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPTS / script)], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0 and out.stdout.strip() == "ok", out.stderr or out.stdout


def test_shared_modules():
    run("shared_test.mjs")


def test_virtual_list_layout_worker_and_clipping():
    run("perf_test.mjs")
