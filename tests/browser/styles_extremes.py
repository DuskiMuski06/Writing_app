"""A very light and a very dark custom type colour stay readable in every style.
Scratch server on 8765 only, never the real data, in a throwaway world of its own,
deleted at the end. Placeholder text only.
Usage: styles_extremes.py [screenshot dir]"""
import sys
import httpx
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE)
world = api.post("/api/worlds", json={"name": "Style extremes"}).json()["id"]
types = {t["id"]: t for t in api.get(f"/api/worlds/{world}/card-types").json()}
EXTREMES = {"faction": "#f5f0e0", "place": "#101010"}
faction = api.post(f"/api/worlds/{world}/cards", json={"type": "faction", "title": "Placeholder faction"}).json()["id"]
place = api.post(f"/api/worlds/{world}/cards", json={"type": "place", "title": "Placeholder place"}).json()["id"]
api.post(f"/api/worlds/{world}/cards/{faction}/links", json={"target_card_id": place, "relation": "ally-of"})
shots = sys.argv[1] if len(sys.argv) > 1 else None
results = []


def put(type_id, color):
    t = types[type_id]
    api.put(f"/api/worlds/{world}/card-types/{type_id}",
            json={**{k: t[k] for k in ("name", "icon", "description", "fields", "tone")}, "color": color}).raise_for_status()


MEASURE = r"""() => {
  const lum = (c) => { const v = c.map((x) => { x /= 255; return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]; };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  const probe = document.createElement("canvas").getContext("2d");
  const rgb = (value) => { probe.fillStyle = "#000"; probe.fillStyle = value; probe.fillRect(0, 0, 1, 1); return [...probe.getImageData(0, 0, 1, 1).data].slice(0, 3); };
  const grounds = getComputedStyle(document.documentElement).getPropertyValue("--tone-grounds").split(",").map((g) => rgb(g.trim()));
  const worst = (colour) => Math.min(...grounds.map((g) => ratio(rgb(colour), g)));
  const out = [];
  for (const [sel, target, prop] of [[".doc-thumb.is-icon", 3, "color"], [".rel-node-icon", 3, "color"], [".tab-icon", 3, "color"]]) {
    for (const el of document.querySelectorAll(sel)) {
      const tone = el.closest("[style*='--tone']")?.getAttribute("style") || "";
      out.push({ sel, target, tone: tone.match(/--type-([\w-]+)/)?.[1] || "", value: worst(getComputedStyle(el)[prop]) });
    }
  }
  // The type chip's label in Ember Tide is the type's readable text colour.
  const badge = document.querySelector(".type-badge");
  if (badge) out.push({ sel: ".type-badge label", target: 4.5, tone: "card", value: worst(getComputedStyle(badge).color) });
  return out;
}"""

try:
    put("faction", EXTREMES["faction"]); put("place", EXTREMES["place"])
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1400, "height": 860})
        for style in ("classic", "ember-tide", "mirage-dusk", "weathered-folio"):
            for view, kind, doc in (("card", "card", faction), ("graph", "relations", "world"), ("place", "card", place)):
                page.goto(f"{BASE}/worlds/{world}")
                page.wait_for_function("window.worldbuilder")
                page.evaluate(f"""() => {{ document.documentElement.dataset.style = {style!r};
                  document.dispatchEvent(new CustomEvent('stylechange')); worldbuilder.workspace.open({kind!r}, {doc!r}, {{focus: false}}); }}""")
                page.wait_for_timeout(700)
                rows = [r for r in page.evaluate(MEASURE) if r["tone"] in ("t-faction", "t-place", "card")]
                low = [r for r in rows if r["value"] < r["target"] - 0.005]
                ok = rows and not low
                results.append(bool(ok))
                print(("PASS " if ok else "FAIL ") + f"{style:16} {view:6} {len(rows)} coloured elements, worst "
                      + f"{min((r['value'] / r['target'] for r in rows), default=0):.2f}x target" + (f"  {low[:3]}" if low else ""))
                if shots:
                    page.screenshot(path=f"{shots}/extremes-{style}-{view}.png")
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"{sum(results)}/{len(results)} passed")
