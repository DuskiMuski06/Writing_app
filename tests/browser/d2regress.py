"""After moving svg() into dom.js: the workspace, the relations view and a canvas
still draw, with no page errors. Scratch server on 8765 (scratch data copy). Runs
in the frozen fixture world (tests/fixtures/regress_world.json), built for the run
and deleted at the end, so the link it adds lands nowhere else."""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixture_world  # noqa: E402

base = "http://127.0.0.1:8765"
c = httpx.Client(base_url=base)
world, _types = fixture_world.create(c)
cards = [d for d in c.get(f"/api/worlds/{world}/documents").json() if d["kind"] == "card"]
a = c.post(f"/api/worlds/{world}/cards", json={"type": cards and "character" or "character", "title": "Regress A"}).json() if len(cards) < 2 else None
cards = [d for d in c.get(f"/api/worlds/{world}/documents").json() if d["kind"] == "card"]
c.post(f"/api/worlds/{world}/cards/{cards[0]['id']}/links", json={"target_card_id": cards[1]["id"], "relation": "ally-of"})
canvas = c.post(f"/api/worlds/{world}/documents", json={"kind": "canvas", "title": "Regress canvas"}).json()
c.post(f"/api/worlds/{world}/documents/{canvas['id']}/items", json={"cards": [{"card_id": cards[0]["id"], "x": 0, "y": 0}, {"card_id": cards[1]["id"], "x": 300, "y": 0}]})
errors = []
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge"); page = b.new_page(viewport={"width": 1400, "height": 900})
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("dialog", lambda d: d.accept())
    page.goto(f"{base}/worlds/{world}"); page.wait_for_timeout(800)
    page.evaluate("worldbuilder.workspace.open('relations', 'world')"); page.wait_for_timeout(1200)
    # (The relations view paints its lines on a canvas now, and lists them: edgeSummary.)
    rel_lines = page.evaluate("worldbuilder.workspace.activePane.view.edgeSummary().length")
    page.evaluate(f"worldbuilder.workspace.open('canvas', '{canvas['id']}')"); page.wait_for_timeout(1200)
    cv_tiles = page.locator(".cv-tile").count(); cv_lines = page.locator(".cv-view .rel-line").count()
    b.close()
print("relations view lines:", rel_lines, "| canvas tiles:", cv_tiles, "canvas lines:", cv_lines)
print("errors:", errors)
fixture_world.delete(c, world)
