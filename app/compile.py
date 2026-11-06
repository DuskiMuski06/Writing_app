"""Compiling a plan's manuscript (M5): the written text of its chapters, in plan
order, as one Markdown file or one printable page. Read-only.

- Chapters come in the plan's order; those with no text are left out unless
  asked for (then they show their title only).
- Chapter titles ("Chapter 3: The Crossing") are optional.
- A line holding only --- or *** (a scene break) is written as the chosen marker
  ("* * *" unless another is given), on its own.
- A plan may have a scene-break ornament (its data's `ornament`, a card's picture by
  reference): print draws it, and the world export does; the single .md file has
  nowhere to put a picture, so it keeps the text marker.
- Links are flattened (manuscript_links.flatten): [[Name|shown]] reads "shown",
  [[Name]] "Name", [[#tag]] "tag", an id form its card's or chapter's name.
- Everything else is the text as typed: in Markdown, # headings, **bold**,
  *italic*, > quotes and lists stay Markdown, and ++underline++, which Markdown
  doesn't have, is written <u>...</u>; the printable page formats them
  (app/manuscript_format.py, built here with every value escaped), each chapter
  starting on a new page.
"""

import html
import json
from typing import Any
from urllib.parse import quote

from app import manuscript_format as fmt, manuscript_links, plans
from app.models import Document, World
from app.storage import docs as doc_store, manuscript, paths, snapshot, worlds

DEFAULT_BREAK = "* * *"
MAX_BREAK = 20


class CompileError(Exception):
    status = 422


def options(titles: bool = True, scene_break: str = DEFAULT_BREAK, empty: bool = False, ornament: bool = True) -> dict[str, Any]:
    marker = " ".join(str(scene_break or "").split())
    if len(marker) > MAX_BREAK:
        raise CompileError(f"A scene-break marker is at most {MAX_BREAK} characters.")
    return {"titles": bool(titles), "scene_break": marker or DEFAULT_BREAK, "empty": bool(empty), "ornament": bool(ornament)}


def ornament_of(world_id: str, doc: Document) -> dict[str, Any] | None:
    """The plan's scene-break ornament as it can be drawn, or None: none chosen, or its
    card or picture isn't there (then it's the text marker, never an error)."""
    chosen = (doc.data or {}).get("ornament")
    if not chosen:
        return None
    card = next((c for c in snapshot.cards(world_id) if c.id == chosen.get("card_id")), None)
    image = next((i for i in card.images if i.id == chosen.get("image_id")), None) if card else None
    if not image or not paths.image_file(world_id, card.id, image.file).is_file():
        return None
    scale = max(1, min(4, int(chosen.get("scale") or 1)))
    return {"card_id": card.id, "image_id": image.id, "scale": scale,
            "url": f"/worlds/{quote(world_id)}/cards/{quote(card.id)}/images/{quote(image.id)}",
            "width": image.width * scale, "height": image.height * scale}


class _Words:
    """A link's raw text -> what it reads as; and a script's language id -> its name."""

    def __init__(self, label, titles: dict[str, str], smart: bool = False, language: str = ""):
        self.label = label
        self.titles = titles
        self.language = language
        # What fmt reads to know the chapter has smart punctuation on: None when it hasn't.
        self.smart = (lambda nodes: fmt.smart_nodes(nodes, language, self)) if smart else None

    def __call__(self, raw: str) -> str:
        return manuscript_links.flatten(raw, self.label)

    def title(self, language_id: str) -> str:
        return self.titles.get(language_id, "")


def _language_titles(world_id: str) -> dict[str, str]:
    return {d.id: d.title for d in doc_store.all_docs(world_id) if d.kind == "language"}


def chapters(world_id: str, doc: Document, include_empty: bool) -> list[dict[str, Any]]:
    """The plan's chapters in order: [{label, text (as typed, line endings normalised),
    words (a link's raw text -> what it reads as), count}]."""
    cards = {c.id: c.title for c in snapshot.cards(world_id)}
    chapter_list = doc.data.get("chapters", [])
    labels = {c.get("id", ""): plans.chapter_label(c, n) for n, c in enumerate(chapter_list)}
    titles = _language_titles(world_id)
    default_language = worlds.get_world(world_id).manuscript_language or ""

    def label(kind: str, item_id: str) -> str:
        return cards.get(item_id, "") if kind == "card" else labels.get(item_id, "") if kind == "chapter" else ""

    out = []
    for n, chapter in enumerate(chapter_list):
        stored = manuscript.get(world_id, doc.id, chapter.get("id", ""))
        text = stored.text if stored else ""
        if not text.strip() and not include_empty:
            continue
        out.append({"label": plans.chapter_label(chapter, n), "text": text.replace("\r\n", "\n").replace("\r", "\n"),
                    "words": _Words(label, titles, bool(stored and stored.smart_punctuation), (stored.language if stored else "") or default_language),
                    "count": manuscript.words(text), "drop_cap": bool(stored.drop_cap) if stored else False})
    return out


def _plan(world_id: str, plan_id: str) -> tuple[World, Document]:
    world = worlds.get_world(world_id)
    doc = doc_store.get_doc(world_id, plan_id)
    if doc.kind != "plan":
        raise CompileError("Only a story plan's manuscript is compiled.")
    return world, doc


def markdown_for(world_id: str, doc: Document, opts: dict[str, Any], image_path=None) -> str | None:
    """The compiled Markdown, or None when no chapter has text (and empty ones aren't asked for).
    `image_path(card id, image id)`: where a card's picture is, relative to this file, or
    None: only the world export, which holds the pictures, passes it."""
    parts = chapters(world_id, doc, opts["empty"])
    scene = opts["scene_break"]
    scene_apart = False
    ornament = ornament_of(world_id, doc) if image_path and opts["ornament"] else None
    relative = image_path(ornament["card_id"], ornament["image_id"]) if ornament else None
    if relative:
        size = f' width="{ornament["width"]}"' if ornament["width"] else ""
        scene = f'<img src="{quote(relative)}" alt="Scene break"{size} style="image-rendering:pixelated">'
        scene_apart = True
    if not any(p["text"].strip() for p in parts):
        return None
    lines = [f"# {doc.title}", ""]
    for part in parts:
        if opts["titles"]:
            lines += [f"## {part['label']}", ""]
        if part["text"].strip():  # a chapter with no text adds its title only (or nothing)
            lines += [*fmt.markdown_text(part["text"], part["words"], scene, scene_apart), ""]
    return "\n".join(lines).rstrip() + "\n"


def markdown(world_id: str, plan_id: str, opts: dict[str, Any]) -> tuple[str, str]:
    """(file name, Markdown) of the plan's manuscript."""
    from app.export import safe_name
    _, doc = _plan(world_id, plan_id)
    text = markdown_for(world_id, doc, opts)
    if text is None:
        raise CompileError("No chapter of this plan has written text yet.")
    return f"{safe_name(doc.title)} manuscript.md", text


# --- the printable page ---

def _e(text: Any) -> str:
    return html.escape(str(text or ""), quote=True)


_TAGS = {"b": "strong", "i": "em", "u": "u"}


def _inline(nodes: list, words) -> str:
    """Inline formatting as tags, every piece of text escaped."""
    out = []
    for node in nodes:
        if isinstance(node, str):
            out.append(_e(node))
        elif node["k"] == "link":
            out.append(_e(node.get("text", words(node["raw"]))))
        elif node["k"] == "script":
            out.append(f'<span class="pr-script" data-language="{_e(node["language"])}" data-letters="{_e(node["letters"])}">{_e(node["letters"])}</span>')
        else:
            tag = _TAGS[node["k"]]
            out.append(f"<{tag}>{_inline(node['kids'], words)}</{tag}>")
    return "".join(out)


def _attrs(layout: dict[str, Any] | None, *base: str) -> str:
    """A line's or a passage's layout, as classes. A passage's alignment and first-line
    indent pass to its lines by inheritance, so a line's own wins; indents add."""
    names = list(base)
    if layout:
        names += [f"pr-{layout['block']}" if layout.get("block") else "", f"pr-align-{layout['align']}" if layout.get("align") else "",
                  "pr-first" if layout.get("first") else "", f"pr-indent-{layout['indent']}" if layout.get("indent") else ""]
    joined = " ".join(n for n in names if n)
    return f' class="{joined}"' if joined else ""


def _scene_break(marker: str, ornament: dict[str, Any] | None) -> str:
    if not ornament:
        return f'<p class="pr-break" role="separator" aria-label="Scene break">{_e(marker)}</p>'
    size = f' width="{ornament["width"]}" height="{ornament["height"]}"' if ornament["width"] and ornament["height"] else ""
    return f'<p class="pr-break" role="separator" aria-label="Scene break"><img class="pr-ornament" src="{_e(ornament["url"])}" alt=""{size}></p>'


def _draw(blocks: list[dict[str, Any]], marker: str, words, ornament: dict[str, Any] | None, drop: Any = None) -> str:
    out: list[str] = []
    for block in blocks:
        layout = block.get("layout")
        if block["k"] == "break":
            out.append(_scene_break(marker, ornament))
        elif block["k"] == "pagebreak":
            out.append('<div class="pr-pagebreak"></div>')
        elif block["k"] == "passage" and "lines" in block:
            lines = []
            for line in block["lines"]:
                if line.get("k") == "break":
                    lines.append(_scene_break(marker, ornament))
                elif line.get("k") == "pagebreak":
                    lines.append('<div class="pr-pagebreak"></div>')
                else:
                    lines.append(f"<p{_attrs(line.get('layout'), 'pr-verse-line')}>{_inline(line['kids'], words)}</p>")
            out.append(f"<div{_attrs(layout, 'pr-passage')}>{''.join(lines)}</div>")
        elif block["k"] == "passage":
            by = f'<p class="pr-by">— {_inline(block["by"], words)}</p>' if "by" in block else ""
            out.append(f"<div{_attrs(layout, 'pr-passage')}>{_draw(block['blocks'], marker, words, ornament, drop)}{by}</div>")
        elif block["k"] == "h":
            level = min(6, block["level"] + 2)
            out.append(f"<h{level}{_attrs(layout)}>{_inline(block['kids'], words)}</h{level}>")
        elif block["k"] == "list":
            tag = "ol" if block["ordered"] else "ul"
            items = "".join(f"<li{_attrs(item.get('layout'))}>{_inline(item['kids'], words)}</li>" for item in block["items"])
            out.append(f"<{tag}>{items}</{tag}>")
        elif block["k"] == "quote":
            out.append(f"<blockquote{_attrs(layout)}>{_inline(block['kids'], words)}</blockquote>")
        else:
            base = "pr-dropcap" if block is drop else ""
            out.append(f"<p{_attrs(layout, base)}>{_inline(block['kids'], words)}</p>")
    return "".join(out)


def _body(text: str, marker: str, words=manuscript_links.flatten, drop_cap: bool = False, ornament: dict[str, Any] | None = None) -> str:
    blocks = fmt.parse_blocks(text)
    if getattr(words, "smart", None):
        blocks = fmt.smart_blocks(blocks, words.language, words)
    # Each chapter starts on a new page already: a last page break would print a blank one.
    while blocks and blocks[-1]["k"] == "pagebreak":
        blocks.pop()
    return _draw(blocks, marker, words, ornament, fmt.first_paragraph(blocks) if drop_cap else None)


def _script_page_parts(world_id: str, parts: list[dict[str, Any]]) -> list[str]:
    """The glyphs are drawn in JS: what a printed page needs for that, only if it has script
    spans, so every other page stays as it was. `<` is escaped: a font's letter map may hold anything."""
    used = set()
    for part in parts:
        used |= fmt.scripts_used(part["text"])
    if not used:
        return []
    languages = []
    for doc in doc_store.all_docs(world_id):
        if doc.kind == "language" and doc.id in used:
            data = doc.data or {}
            languages.append({"id": doc.id, "title": doc.title, "data": {key: data.get(key) for key in ("script", "letter_maps", "fused_pairs", "font")}})
    payload = json.dumps({"world": world_id, "languages": languages}, ensure_ascii=True).replace("<", "\\u003c")
    return [f'<script type="application/json" id="pr-languages">{payload}</script>',
            '<script type="module" src="/static/js/manuscript/printscripts.js"></script>']


def print_page(world_id: str, plan_id: str, opts: dict[str, Any]) -> tuple[World, str, str]:
    """(world, title, body HTML) for printing the manuscript: each chapter on a new page."""
    world, doc = _plan(world_id, plan_id)
    parts = chapters(world_id, doc, opts["empty"])
    ornament = ornament_of(world_id, doc) if opts["ornament"] else None
    out = [f'<header class="pr-head"><p class="pr-world">{_e(world.name)}</p><h1>{_e(doc.title)}</h1></header>']
    if not parts:
        out.append('<p class="pr-meta">No chapter of this plan has written text yet.</p>')
    for part in parts:
        out.append('<section class="pr-ms-chapter">' + (f"<h2>{_e(part['label'])}</h2>" if opts["titles"] else "")
                   + _body(part["text"], opts["scene_break"], part["words"], part["drop_cap"], ornament) + "</section>")
    out += _script_page_parts(world_id, parts)
    return world, f"{doc.title}: manuscript", "\n".join(out)


def summary(world_id: str, plan_id: str) -> dict[str, Any]:
    """What a compile would hold: chapters with text, and words."""
    _, doc = _plan(world_id, plan_id)
    parts = chapters(world_id, doc, False)
    answer = {"chapters": len(parts), "words": sum(p["count"] for p in parts), "total": len(doc.data.get("chapters", []))}
    if (doc.data or {}).get("ornament"):
        answer["ornament"] = {"set": True, "found": ornament_of(world_id, doc) is not None}
    return answer
