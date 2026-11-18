"""Card-type icons: the Python and JS lists and the sprite agree, and the type form's
icon picker saves the same `icon` string the old text box did, keeping an old value
that isn't in the list."""
import re
from pathlib import Path

from app.card_types import TYPE_ICONS

ROOT = Path(__file__).resolve().parents[1]
DOM_JS = (ROOT / "app/static/js/dom.js").read_text(encoding="utf-8")
SPRITE = (ROOT / "app/templates/partials/icons.html").read_text(encoding="utf-8")
NEW = ["leaf", "paw", "users", "castle", "mountain", "sword", "scroll", "flask", "hourglass", "sun", "ship", "coins"]


def test_python_and_js_lists_match_and_every_icon_is_drawn():
    js = re.search(r"export const TYPE_ICONS = \[([^\]]*)\];", DOM_JS).group(1)
    assert re.findall(r'"([^"]+)"', js) == TYPE_ICONS
    for name in TYPE_ICONS:
        assert f'<symbol id="i-{name}" ' in SPRITE, name
    assert len(set(TYPE_ICONS)) == len(TYPE_ICONS)
    assert all(name in TYPE_ICONS for name in NEW)


def test_new_icons_follow_the_sprites_drawing_rules():
    """24px grid, outline only, in the text colour, at the sprite's stroke width."""
    for name in NEW:
        symbol = re.search(rf'<symbol id="i-{name}" [^>]*>(.*?)</symbol>', SPRITE).group(0)
        head = symbol[:symbol.index(">")]
        assert 'viewBox="0 0 24 24"' in head and 'fill="none"' in head and 'stroke="currentColor"' in head, name
        assert 'stroke-width="1.75"' in head and 'stroke-linecap="round"' in head and 'stroke-linejoin="round"' in head, name
        assert "#" not in symbol and "fill=\"currentColor\"" not in symbol and "<style" not in symbol, name


def test_built_in_types_keep_their_icons(client, world):
    icons = {t["id"]: t["icon"] for t in client.get(f"/api/worlds/{world['id']}/card-types").json()}
    assert {icons[k] for k in ("character", "place", "item", "faction")} == {"user", "map-pin", "gem", "shield"}


def _form(name, icon):
    return {"name": name, "icon": icon, "description": "", "tone": "0", "color": ""}


def _saved(client, world, name):
    return next(t for t in client.get(f"/api/worlds/{world['id']}/card-types").json() if t["name"] == name)


def _checked(page):
    """The value of the icon radio that the page renders as chosen."""
    for tag in re.findall(r'<input type="radio" name="icon"[^>]*>', page):
        if re.search(r"\schecked\b", tag):
            return re.search(r'value="([^"]*)"', tag).group(1)
    return None


def test_picker_offers_none_and_every_icon_and_saves_the_name(client, world):
    page = client.get(f"/worlds/{world['id']}/types/new").text
    values = re.findall(r'<input type="radio" name="icon" value="([^"]*)"', page)
    assert values == [""] + TYPE_ICONS          # None first, no custom entry for a new type
    assert _checked(page) == ""
    assert 'title="Map pin"' in page and 'title="Hourglass"' in page   # the name as a tooltip

    # hourglass: the longest name (9), longer than the 8 characters icons were once cut to
    assert client.post(f"/worlds/{world['id']}/types", data=_form("Iconform", "hourglass"), follow_redirects=False).status_code == 303
    saved = _saved(client, world, "Iconform")
    assert saved["icon"] == "hourglass"
    assert _checked(client.get(f"/worlds/{world['id']}/types/{saved['id']}").text) == "hourglass"
    assert max(map(len, TYPE_ICONS)) <= 16


def test_an_old_icon_outside_the_list_is_kept_as_a_custom_choice(client, world):
    client.post(f"/worlds/{world['id']}/types", data=_form("Oldicon", "Ω"), follow_redirects=False)
    saved = _saved(client, world, "Oldicon")
    page = client.get(f"/worlds/{world['id']}/types/{saved['id']}").text
    assert _checked(page) == "Ω" and 'title="Custom: Ω"' in page
    # Saving the form as it stands keeps it.
    client.post(f"/worlds/{world['id']}/types/{saved['id']}", data=_form("Oldicon", "Ω"), follow_redirects=False)
    assert _saved(client, world, "Oldicon")["icon"] == "Ω"
    # Choosing None clears it.
    client.post(f"/worlds/{world['id']}/types/{saved['id']}", data=_form("Oldicon", ""), follow_redirects=False)
    assert _saved(client, world, "Oldicon")["icon"] == ""
