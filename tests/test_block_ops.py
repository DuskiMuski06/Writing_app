"""The block editor's body operations (app/static/js/blocks/ops.js) under Node:
their own checks pass, and every body they make is one the server keeps as it
is (app/validation.py clean_body): same rows, blocks and widths."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.validation import clean_body

SCRIPT = Path(__file__).resolve().parent / "js" / "blockops_test.mjs"


@pytest.fixture(scope="module")
def run():
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPT)], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_operations_own_checks_pass(run):
    assert run["ok"] is True
    assert len(run["bodies"]) >= 15


def test_the_server_keeps_every_body_they_make(run):
    for body in run["bodies"]:
        cleaned, error = clean_body(body)
        assert error is None, (error, body)
        assert [r["id"] for r in cleaned] == [r["id"] for r in body]
        for row, kept in zip(body, cleaned):
            assert [b["id"] for b in kept["blocks"]] == [b["id"] for b in row["blocks"]]
            assert kept["widths"] == pytest.approx(row["widths"], abs=1e-4)  # the server keeps 4 decimals
            for block, kept_block in zip(row["blocks"], kept["blocks"]):
                assert kept_block["kind"] == block["kind"]
                assert kept_block["title"] == block["title"]
