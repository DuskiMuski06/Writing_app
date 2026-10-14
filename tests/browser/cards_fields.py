"""Card fields through the session (the nested key): per-field merge with an outside
change to another field, a per-field conflict, and a refused select value set
aside by field while the other field saves. Scratch server on 8765. Runs in the
frozen fixture world (tests/fixtures/regress_world.json), built for the run and
deleted at the end."""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixture_world  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE)
world, _types = fixture_world.create(api)
card = api.post(f"/api/worlds/{world}/cards", json={"type": "character", "title": "Fields card"}).json()
cid = card["id"]
url = f"/api/worlds/{world}/cards/{cid}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def server():
    return api.get(url).json()["card"]


S = f"worldbuilder.store.sessions.get('{cid}')"
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('card', '{cid}')")
        page.wait_for_selector(".card-title-text")
        page.wait_for_function(f"{S}?.base")

        # Local edit to `species` (debounced) while the server changes `age`: merges.
        page.evaluate(f"{S}.edit('fields', {{species: 'zz'}}, 'test')")
        api.patch(url, json={"base_revision": server()["revision"], "fields": {"age": "99"}})
        page.wait_for_function(f"{S}.status === 'saved'", timeout=10000)
        fields = server()["fields"]
        check("fields: different field merges", fields.get("species") == "zz" and fields.get("age") == "99", str(fields))
        check("fields: merged value on screen", page.evaluate(f"{S}.value.fields.age") == "99")

        # Same field changed on both sides: conflict.
        page.evaluate(f"{S}.edit('fields', {{role: 'mine'}}, 'test')")
        api.patch(url, json={"base_revision": server()["revision"], "fields": {"role": "theirs"}})
        page.wait_for_function(f"{S}.status === 'conflict'", timeout=10000)
        check("fields: same field conflicts", True)
        page.evaluate(f"{S}.keepMine()")
        page.wait_for_function(f"{S}.status === 'saved'")
        check("fields: Keep mine", server()["fields"].get("role") == "mine")

        # A refused value is set aside by field; the other field saves.
        page.evaluate(f"{S}.edit('fields', {{status: 'not-an-option', species: 'yy'}}, 'test', {{immediate: true}})")
        page.wait_for_function(f"{S}.status === 'error'", timeout=10000)
        page.wait_for_timeout(800)
        check("fields: refused value set aside, other saved", server()["fields"].get("species") == "yy"
              and page.evaluate(f"{S}.fieldError('status')") != "", page.evaluate(f"{S}.fieldError('status')"))
        check("fields: sendable leaves the refused field out", page.evaluate(f"JSON.stringify({S}.sendable())") in ("{}",),
              page.evaluate(f"JSON.stringify({S}.sendable())"))
        check("no page errors", not errors, "; ".join(errors[:3]))
        browser.close()
finally:
    api.delete(url)
    fixture_world.delete(api, world)
print(f"\n{sum(results)} of {len(results)} passed")
