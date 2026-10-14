"""Custom card-type colours in Edge, against the scratch server on 8765 (a copy of
the data, never the real one). Uses the first card type of the frozen fixture world
(tests/fixtures/regress_world.json), built for the run and deleted at the end.
Placeholder values only."""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixture_world  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE)
world, _types = fixture_world.create(api)
type_ = api.get(f"/api/worlds/{world}/card-types").json()[0]
original_tone, original_color = type_["tone"], type_.get("color")
FORM = f"/worlds/{world}/types/{type_['id']}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def stored():
    return next(t for t in api.get(f"/api/worlds/{world}/card-types").json() if t["id"] == type_["id"])


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    page = browser.new_page(viewport={"width": 1300, "height": 900})
    page.goto(BASE + FORM)
    check("popover starts closed", page.locator("#custom-colour").is_hidden())
    page.click(".swatch.custom")
    check("Custom opens the popover", page.locator("#custom-colour").is_visible())
    check("aria-expanded follows", page.get_attribute("#tone-custom", "aria-expanded") == "true")

    page.fill("#colour-hex", "#12zz45")
    check("invalid hex shows an inline error", "six hex digits" in page.text_content("#colour-error"))
    page.click("form.type-form button[type=submit]")
    page.wait_for_timeout(400)
    check("invalid hex is not submitted", page.url.endswith(FORM) and stored().get("color") == original_color)

    page.fill("#colour-hex", "#F5F0E0")
    check("valid hex clears the error", page.text_content("#colour-error").strip() == "")
    check("hex and colour input stay in sync", page.input_value("#colour-wheel") == "#f5f0e0")
    page.fill("#colour-wheel", "#101010")
    check("colour input fills the hex field", page.input_value("#colour-hex") == "#101010")
    page.fill("#colour-hex", "#F5F0E0")
    chip = page.evaluate("getComputedStyle(document.querySelector('.colour-ground.is-main .colour-chip')).color")
    check("preview chip uses a derived text colour", chip not in ("", "rgb(245, 240, 224)"), chip)
    page.click("#colour-done")
    check("Done closes the popover", page.locator("#custom-colour").is_hidden())
    page.click("form.type-form button[type=submit]")
    page.wait_for_url("**/types?saved=type*")
    check("saved in lower case", stored().get("color") == "#f5f0e0", stored().get("color"))

    page.goto(BASE + FORM)
    check("reload: Custom is checked", page.is_checked("#tone-custom"))
    check("reload: the swatch shows the colour", "has-colour" in page.get_attribute(".swatch.custom", "class"))

    # The server never saves a bad hex either, even without the page's script.
    form = {"name": type_["name"], "icon": type_["icon"], "tone": "custom", "color": "#xyzxyz", "description": type_.get("description", "")}
    r = api.post(FORM, data=form)
    check("server rejects a bad hex with 422", r.status_code == 422 and "six hex digits" in r.text, r.status_code)

    # Keyboard: arrows onto Custom open it; Escape there closes it and keeps focus.
    page.focus('input[name="tone"][value="6"]')
    page.keyboard.press("ArrowRight")
    opened = page.locator("#custom-colour").is_visible()
    page.keyboard.press("Escape")
    check("arrow onto Custom opens it, Escape closes it", opened and page.locator("#custom-colour").is_hidden()
          and page.evaluate("document.activeElement.id") == "tone-custom")

    page.check('input[name="tone"][value="2"]')
    check("picking a tone closes the popover", page.locator("#custom-colour").is_hidden())
    page.click("form.type-form button[type=submit]")
    page.wait_for_url("**/types?saved=type*")
    s = stored()
    check("a quick tone clears the colour", s.get("color") is None and s["tone"] == 2, s)
    browser.close()

# Put the type back as it was.
t = stored()
api.put(f"/api/worlds/{world}/card-types/{type_['id']}", json={**{k: t[k] for k in ("name", "icon", "description", "fields")},
                                                              "tone": original_tone, "color": original_color})
fixture_world.delete(api, world)
print(f"{sum(results)}/{len(results)} passed")
