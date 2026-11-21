"""The frozen world in tests/fixtures/regress_world.json, built through the API as
a new world for one run and deleted after, so a check doesn't depend on what the
data folder holds that day (which world is listed first, its open panes, its
other documents)."""
import json
import uuid
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.schema_upgrade import section_row  # noqa: E402

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "regress_world.json"


def text_row(heading="", body="", id=None):
    """A card body row holding one text block (schema 3)."""
    block_id = id or uuid.uuid4().hex[:10]
    return {"id": "r" + block_id, "widths": [1.0], "blocks": [{
        "id": block_id, "kind": "text", "title": heading, "show_title": bool(heading),
        "title_size": 2, "collapsed": False, "data": {"body": body}}]}


def texts(card):
    """[(title, body)] of a card's text blocks, in order."""
    return [(b["title"], b["data"]["body"]) for r in card["body"] for b in r["blocks"] if b["kind"] == "text"]


def create(api):
    """The new world's id, and its card types' ids by name."""
    spec = json.loads(FIXTURE.read_text(encoding="utf-8"))
    world = api.post("/api/worlds", json=spec["world"])
    world.raise_for_status()
    world_id = world.json()["id"]
    types = {}
    for card_type in spec["card_types"]:
        made = api.post(f"/api/worlds/{world_id}/card-types", json=card_type)
        made.raise_for_status()
        types[card_type["name"]] = made.json()["id"]
    for card in spec["cards"]:
        card = dict(card)
        if "sections" in card:  # the frozen fixture predates card schema 3: the migration's own rule
            card["body"] = [section_row(section) for section in card.pop("sections")]
        api.post(f"/api/worlds/{world_id}/cards", json={**card, "type": types[card["type"]]}).raise_for_status()
    return world_id, types


def delete(api, world_id):
    api.delete(f"/api/worlds/{world_id}")
