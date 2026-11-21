"""cardtext.js and cardrefs.js under Node against their Python twins (app/cardtext.py,
app/cardrefs.py) on the same cards: every part, label and reference must match.
Also runs tests/js/cardtext_test.mjs (the helpers' own checks)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.cardrefs import references
from app.cardtext import card_text, places, text_parts
from app.models import Card, CardType

SCRIPT = Path(__file__).resolve().parent / "js" / "cardtext_test.mjs"
TITLES = {"c1": "zub"}


def need_node():
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")


def block(id, kind, data, title=""):
    return {"id": id, "kind": kind, "title": title, "show_title": bool(title), "title_size": 2, "collapsed": False, "data": data}


def row(id, *blocks):
    return {"id": id, "blocks": list(blocks), "widths": [round(1 / len(blocks), 3)] * len(blocks)}


def card(id, *rows, fields=None, custom=None):
    return {"id": id, "type": "t", "title": "plok", "body": list(rows), "fields": fields or {}, "custom_properties": custom or []}


CARDS = [
    card("a", row("r1", block("b1", "text", {"body": "zub"}, "plok"), ), row("r2", block("b2", "text", {"body": "vend"}))),
    card("b", row("r1", block("b1", "text", {"body": "zub"}), block("b2", "text", {"body": "plok"}, "vend"), block("b3", "note", {"body": "vend"}))),
    card("c", row("r1", block("b1", "stats", {"rows": [
        {"id": "s1", "label": "plok", "value": 3}, {"id": "s2", "label": "vend", "value": "zub"},
        {"id": "s3", "label": "zub", "value": 2.5}, {"id": "s4", "label": "", "value": 7},
        {"id": "s5", "label": "plok", "value": ""}, {"id": "s6", "label": "vend", "value": 3.0}], "max": 10}, "zub"))),
    card("d", row("r1", block("b1", "conversation", {"lines": [
        {"id": "l1", "speaker_name": "plok", "text": "zub"}, {"id": "l2", "speaker_card_id": "c1", "text": "vend"},
        {"id": "l3", "speaker_card_id": "gone", "text": "vend"}, {"id": "l4", "speaker_name": "plok", "text": ""}]}))),
    card("e", row("r1", block("b1", "media", {"images": [{"image_id": "i1", "caption": "zub"}, {"image_id": "i2", "caption": ""}]}, "plok")),
         row("r2", block("b2", "embed", {"url": "vend"}, "zub"), block("b3", "embed", {}))),
    card("f", row("r1", block("b1", "plokkind", {"body": "zub", "other": 1}, "vend"), block("b2", "plokkind", {}))),
    card("g"),
    card("h", row("r1", block("b1", "text", {})), row("r2", block("b2", "text", {"body": ""}, "zub"))),
    card("i", fields={"k": ["x", "", "y", "x"], "j": "x", "m": "plok"},
         custom=[{"id": "p1", "label": "zub", "kind": "card_refs", "value": ["z", "z", "w"]},
                 {"id": "p2", "label": "", "kind": "card_ref", "value": "q"},
                 {"id": "p3", "label": "vend", "kind": "text", "value": "x"},
                 {"id": "p4", "label": "plok", "kind": "card_refs", "value": []}]),
]
TYPES = [None] * 8 + [{"id": "t", "name": "vend", "fields": [
    {"key": "k", "label": "plok", "kind": "card_refs"}, {"key": "j", "label": "zub", "kind": "card_ref"},
    {"key": "m", "label": "vend", "kind": "text"}]}]


def test_helpers_own_checks():
    need_node()
    out = subprocess.run(["node", str(SCRIPT)], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0 and out.stdout.strip() == "ok", out.stderr or out.stdout


def test_js_and_python_helpers_agree(tmp_path):
    need_node()
    path = tmp_path / "cards.json"
    path.write_text(json.dumps({"cards": CARDS, "types": TYPES}), encoding="utf-8")
    out = subprocess.run(["node", str(SCRIPT), str(path)], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    js = json.loads(out.stdout)
    assert len(js) == len(CARDS)
    for raw, kind, got in zip(CARDS, TYPES, js):
        model = Card.model_validate(raw)
        ctype = CardType.model_validate(kind) if kind else None
        who = raw["id"]
        parts = [[p.block_id, p.slot, p.kind, p.label, p.text, p.heading] for p in text_parts(model, TITLES)]
        assert got["parts"] == parts, who
        assert got["places"] == [list(x) for x in places(model, TITLES)], who
        assert got["text"] == card_text(model, TITLES), who
        refs = [[r.row, r.key, r.label, r.target, r.custom, r.index] for r in references(model, ctype)]
        assert got["refs"] == refs, who
    assert any(c["refs"] for c in js) and any(c["parts"] for c in js)
