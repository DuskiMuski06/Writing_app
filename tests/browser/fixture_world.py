"""The frozen world in tests/fixtures/regress_world.json, built through the API as
a new world for one run and deleted after, so a check doesn't depend on what the
data folder holds that day (which world is listed first, its open panes, its
other documents)."""
import json
from pathlib import Path

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "regress_world.json"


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
        api.post(f"/api/worlds/{world_id}/cards", json={**card, "type": types[card["type"]]}).raise_for_status()
    return world_id, types


def delete(api, world_id):
    api.delete(f"/api/worlds/{world_id}")
