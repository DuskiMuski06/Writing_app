"""World styles and custom card-type colours: data, API, pages, and the tone maths.

The contrast-adjust function is tested as shipped: js/tones.js runs under Node
(skipped where Node isn't installed), against each style's values in theme.css.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from app import schema_upgrade
from app.models import CardType, World

ROOT = Path(__file__).resolve().parents[1]
THEME = (ROOT / "app/static/css/theme.css").read_text(encoding="utf-8")
TONES_JS = (ROOT / "app/static/js/tones.js").as_uri()


# --- World.style ---

def test_style_accepts_the_listed_ids_only():
    for style in schema_upgrade.STYLES:
        assert World(id="w", name="W", style=style).style == style
    for bad in ("", "Classic", "neon", "ember tide"):
        with pytest.raises(ValidationError):
            World(id="w", name="W", style=bad)


def test_worlds_saved_before_styles_read_as_classic():
    old = {"id": "w", "name": "W", "relation_types": [], "calendar": schema_upgrade.DEFAULT_CALENDAR, "templates": []}
    assert schema_upgrade.world_needs_upgrade(old)
    assert World.model_validate(old).style == "classic"
    assert not schema_upgrade.world_needs_upgrade({**old, "style": "classic"})


def test_new_worlds_start_in_ember_tide(client):
    world = client.post("/api/worlds", json={"name": "Zub"}).json()
    assert world["style"] == schema_upgrade.NEW_WORLD_STYLE == "ember-tide"


def test_style_round_trip_through_the_api(client, world):
    url = f"/api/worlds/{world['id']}"
    saved = client.patch(url, json={"style": "weathered-folio"})
    assert saved.status_code == 200 and saved.json()["style"] == "weathered-folio"
    assert client.get(url).json()["style"] == "weathered-folio"
    assert client.get(f"{url}/workspace").json()["style"] == "weathered-folio"
    assert client.patch(url, json={"style": "plok"}).status_code == 422
    assert client.get(url).json()["style"] == "weathered-folio"
    # Other settings leave the style alone.
    assert client.patch(url, json={"name": "Plok"}).json()["style"] == "weathered-folio"


def test_world_pages_carry_the_style_and_others_stay_classic(client, world):
    client.patch(f"/api/worlds/{world['id']}", json={"style": "mirage-dusk"})
    for path in ("", "/types", "/types/new", "/calendar", "/relation-types"):
        page = client.get(f"/worlds/{world['id']}{path}").text
        assert '<html lang="en" data-style="mirage-dusk">' in page, path
    assert '<html lang="en">' in client.get("/worlds/no-such-world").text


def test_no_worlds_page_is_classic(client):
    assert '<html lang="en">' in client.get("/").text


# --- CardType.color ---

def test_color_is_validated_and_stored_lower_case():
    assert CardType(id="t", name="T", color="#A1B2C3").color == "#a1b2c3"
    assert CardType(id="t", name="T", color=None).color is None
    assert CardType(id="t", name="T", color="").color is None
    for bad in ("a1b2c3", "#abc", "#12345g", "red", "#a1b2c3ff", " #a1b2c3"):
        with pytest.raises(ValidationError):
            CardType(id="t", name="T", color=bad)


def test_schema1_colours_still_become_tones_but_custom_colours_stay():
    def stored(card_type):
        return World.model_validate({"id": "w", "name": "W", "card_types": [card_type]}).card_types[0]
    old = stored({"id": "faction", "name": "F", "color": "#e06c75"})   # schema 1: a colour, no tone
    assert old.tone == 6 and old.color is None
    custom = stored({"id": "faction", "name": "F", "tone": 2, "color": "#e06c75"})
    assert custom.tone == 2 and custom.color == "#e06c75"
    assert CardType(id="t", name="T", color="#E06C75").color == "#e06c75"   # built in code, tone left default"
    assert not schema_upgrade.world_needs_upgrade(
        {"relation_types": [], "calendar": {}, "style": "classic", "templates": [],
         "card_types": [{"id": "x", "tone": 1, "color": "#000000", "parent": ""}]})


def type_body(**extra):
    return {"name": "Testtype", "icon": "star", "tone": 3, "fields": [], **extra}


def test_color_round_trip_through_the_api(client, world):
    base = f"/api/worlds/{world['id']}/card-types"
    created = client.post(base, json=type_body(color="#ABCDEF"))
    assert created.status_code == 201, created.text
    type_id = created.json()["id"]
    assert created.json()["color"] == "#abcdef"
    payload = client.get(f"/api/worlds/{world['id']}/workspace").json()
    assert next(t for t in payload["card_types"] if t["id"] == type_id)["color"] == "#abcdef"
    # A quick tone clears it.
    cleared = client.put(f"{base}/{type_id}", json=type_body(tone=4, color=None)).json()
    assert cleared["color"] is None and cleared["tone"] == 4
    assert client.put(f"{base}/{type_id}", json=type_body(color="#zzzzzz")).status_code == 422
    assert client.post(base, json=type_body(name="Other", color="blue")).status_code == 422


def test_color_round_trip_through_the_form(client, world):
    form = {"name": "Formtype", "icon": "star", "description": "", "tone": "custom", "color": "#ABCDEF"}
    response = client.post(f"/worlds/{world['id']}/types", data=form, follow_redirects=False)
    assert response.status_code == 303
    saved = next(t for t in client.get(f"/api/worlds/{world['id']}/card-types").json() if t["name"] == "Formtype")
    assert saved["color"] == "#abcdef"
    page = client.get(f"/worlds/{world['id']}/types/{saved['id']}").text
    assert 'value="custom" id="tone-custom"' in page and "checked" in page.split('id="tone-custom"')[1].split(">")[0]

    # A bad hex comes back with an inline error and the typed value; nothing is saved.
    bad = client.post(f"/worlds/{world['id']}/types/{saved['id']}", data={**form, "color": "#12zz45"})
    assert bad.status_code == 422 and "six hex digits" in bad.text and 'value="#12zz45"' in bad.text
    assert client.get(f"/api/worlds/{world['id']}/card-types").json()[-1]["color"] == "#abcdef"

    # Picking a tone (or Auto) clears the colour, whatever the hidden field still holds.
    client.post(f"/worlds/{world['id']}/types/{saved['id']}", data={**form, "tone": "5"}, follow_redirects=False)
    again = next(t for t in client.get(f"/api/worlds/{world['id']}/card-types").json() if t["id"] == saved["id"])
    assert again["color"] is None and again["tone"] == 5


def test_type_form_names_the_current_styles_tones(client, world):
    client.patch(f"/api/worlds/{world['id']}", json={"style": "weathered-folio"})
    page = client.get(f"/worlds/{world['id']}/types/new").text
    assert 'title="Oxblood"' in page and 'title="Amber"' not in page


# --- the contrast-adjust function (js/tones.js under Node) ---

def style_block(style):
    if style == "classic":
        start = THEME.index(':root, [data-style-preview="classic"] {')
    else:
        start = THEME.index(f':root[data-style="{style}"], [data-style-preview="{style}"] {{')
    return THEME[start:THEME.index("\n}", start)]


def var(block, name):
    return re.search(rf"\n\s*{name}:\s*([^;]+);", block).group(1).strip()


def style_inputs(style):
    """Text, grounds and start mix for a style, as tones.js reads them in the page."""
    block = style_block(style)
    return {
        "text": var(block, "--text"),
        "grounds": [g.strip() for g in var(block, "--tone-grounds").split(",")],
        "start": int(var(block, "--tone-mix-start")),
    }


def mix_hex(a, b, weight):
    pa, pb = [[int(h[i:i + 2], 16) for i in (1, 3, 5)] for h in (a, b)]
    return "#" + "".join(f"{round(x * weight + y * (1 - weight)):02x}" for x, y in zip(pa, pb))


def node(script):
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    code = f"import * as t from {json.dumps(TONES_JS)};\n{script}"
    out = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_colour_parsing_and_contrast():
    result = node("""console.log(JSON.stringify({
      hex: t.parseColor("#A1B2C3"), rgb: t.parseColor("rgb(1, 2, 3)"), rgba: t.parseColor("rgba(4, 5, 6, 0.5)"),
      srgb: t.parseColor("color(srgb 1 0.5 0)"), bw: t.contrast([0, 0, 0], [255, 255, 255]),
      same: t.contrast([90, 90, 90], [90, 90, 90]), mid: t.mix([0, 0, 0], [200, 100, 50], 25) }));""")
    assert result["hex"] == [161, 178, 195] and result["rgb"] == [1, 2, 3] and result["rgba"] == [4, 5, 6]
    assert result["srgb"] == [255, 127.5, 0]
    assert abs(result["bw"] - 21) < 1e-9 and result["same"] == 1
    assert result["mid"] == [150, 75, 37.5]


def test_readable_weight_is_the_largest_passing_step():
    result = node("""
      const text = [244, 241, 234], grounds = [[13, 18, 28], [59, 46, 33]];
      const out = {};
      for (const [name, raw] of Object.entries({ light: [245, 240, 224], dark: [16, 16, 16], amber: [245, 185, 66] })) {
        for (const target of [t.TARGET_UI, t.TARGET_TEXT]) {
          const w = t.readableWeight(raw, text, grounds, 100, target);
          const worst = (weight) => Math.min(...grounds.map((g) => t.contrast(t.mix(raw, text, weight), g)));
          out[`${name}-${target}`] = { w, at: worst(w), above: w < 100 ? worst(w + t.STEP) : null };
        }
      }
      console.log(JSON.stringify(out));""")
    for key, r in result.items():
        target = float(key.split("-")[1])
        assert r["w"] % 5 == 0 and 0 <= r["w"] <= 100, key
        assert r["at"] >= target, key                                # it passes
        assert r["above"] is None or r["above"] < target, key        # and one step more of the colour wouldn't
    assert result["amber-3"]["w"] == 100      # already readable: left as it is
    assert result["dark-3"]["w"] < 100        # too dark on navy glass: mixed toward the text


def test_classic_tones_keep_their_old_mix():
    """In Classic every quick tone's icon variant is the 75% mix it always used."""
    classic = style_inputs("classic")
    accent, accent2, accent3, text, bg = "#CD9320", "#D0C867", "#665B7C", "#ECE5D8", "#1D1A1C"
    tones = [accent, accent2, accent3, mix_hex(accent, text, .55), mix_hex(accent2, bg, .6), mix_hex(accent3, text, .55)]
    weights = node(f"""
      const g = {json.dumps(classic["grounds"])}.map(t.parseColor), text = t.parseColor({json.dumps(classic["text"])});
      console.log(JSON.stringify({json.dumps(tones)}.map((raw) => t.readableWeight(t.parseColor(raw), text, g, {classic["start"]}, t.TARGET_UI))));""")
    assert weights == [75] * 6


@pytest.mark.parametrize("style", ["classic", "ember-tide", "mirage-dusk", "weathered-folio", "clearing", "firefly-hollow"])
def test_extreme_custom_colours_read_in_every_style(style):
    inputs = style_inputs(style)
    result = node(f"""
      const g = {json.dumps(inputs["grounds"])}.map(t.parseColor), text = t.parseColor({json.dumps(inputs["text"])});
      const out = [];
      for (const raw of ["#f5f0e0", "#101010"]) for (const target of [t.TARGET_UI, t.TARGET_TEXT]) {{
        const w = t.readableWeight(t.parseColor(raw), text, g, {inputs["start"]}, target);
        out.push(Math.min(...g.map((ground) => t.contrast(t.mix(t.parseColor(raw), text, w), ground))) / target);
      }}
      console.log(JSON.stringify(out));""")
    assert all(r >= 1 for r in result), result

# --- the contrast values approved in P4 ---

def _block(style):
    """A style's own block in theme.css."""
    start = THEME.index(f':root[data-style="{style}"], [data-style-preview="{style}"] {{')
    return THEME[start:THEME.index("}", start)]


@pytest.mark.parametrize("style, faint, border", [
    ("ember-tide", "rgba(240,238,232,.61)", "rgba(220,235,255,.4)"),
    ("mirage-dusk", "rgba(248,234,210,.63)", "rgba(255,226,190,.41)"),
    ("clearing", "rgba(241,245,233,.61)", "rgba(220,250,205,.52)"),
    ("firefly-hollow", "rgba(237,243,233,.57)", "rgba(200,255,230,.38)"),
])
def test_the_glass_styles_keep_their_approved_contrast_values(style, faint, border):
    block = _block(style)
    assert f"--text-faint: {faint};" in block and f"--hairline-strong: {border};" in block
    assert "--text-disabled: var(--text-faint);" in block  # disabled text follows, by the user's choice


def test_the_forest_styles_keep_their_raised_values_and_per_area_roles():
    """Clearing's sidebar, both styles' edges: raised from the preview until they passed
    (theme.css header). Clearing gives the rail and sidebar their own marks; Firefly
    Hollow keeps the defaults except its sheen."""
    clearing, firefly = _block("clearing"), _block("firefly-hollow")
    for line in ("--side: rgba(18,44,22,.72);", "--edge: rgba(190,225,180,.45);", "--rail-on: #A8E56C;",
                 "--rail-on-ink: #0F2408;", "--side-select: #B0E868;", "--side-select-soft: rgba(176,232,104,.2);",
                 "--side-label: rgba(232,250,204,.84);", "--tab-mark: var(--accent);", "--select: var(--accent-2);"):
        assert line in clearing, line
    assert "--edge: rgba(170,240,210,.38);" in firefly
    assert "--side-sheen: linear-gradient(0deg, rgba(95,232,204,.09), transparent 40%);" in firefly
    for name in ("--rail-on:", "--side-select:", "--side-label:", "--tab-mark:"):
        assert name not in firefly, name


def test_per_area_defaults_are_declared_on_every_preview_too():
    """A var() in a custom property resolves where it is declared: on :root alone, a
    picker sample would show the page's style instead of its own."""
    assert ":root, [data-style-preview] {\n  --rail-on: var(--accent);" in THEME


def test_weathered_folio_and_classic_keep_their_approved_contrast_values():
    assert "--text-faint: #483621;" in _block("weathered-folio")
    assert "--hairline-strong: #5A4224;" in _block("weathered-folio")  # already past 3:1; not changed
    classic = THEME[THEME.index(':root, [data-style-preview="classic"] {'):]
    assert "--hairline-strong: #767E8B;" in classic[:classic.index("}")]


def test_every_placeholder_takes_the_token_not_the_browsers_grey():
    assert "::placeholder { color: var(--text-faint); opacity: 1; }" in THEME

