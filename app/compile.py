"""Compiling a plan's manuscript (M5): the written text of its chapters, in plan
order, as one Markdown file or one printable page. Read-only.

- Chapters come in the plan's order; those with no text are left out unless
  asked for (then they show their title only).
- Chapter titles ("Chapter 3: The Crossing") are optional.
- A line holding only --- or *** (a scene break) is written as the chosen marker
  ("* * *" unless another is given), on its own.
- Links are flattened (manuscript_links.flatten): [[Name|shown]] reads "shown",
  [[Name]] "Name", [[#tag]] "tag", an id form its card's or chapter's name.
- Everything else is the text as typed: in Markdown, # headings, **bold**,
  *italic*, > quotes and lists stay Markdown, and ++underline++, which Markdown
  doesn't have, is written <u>...</u>; the printable page formats them
  (app/manuscript_format.py, built here with every value escaped), each chapter
  starting on a new page.
"""

import html
from typing import Any

from app import manuscript_format as fmt, manuscript_links, plans
from app.models import Document, World
from app.storage import docs as doc_store, manuscript, snapshot, worlds

DEFAULT_BREAK = "* * *"
MAX_BREAK = 20


class CompileError(Exception):
    status = 422


def options(titles: bool = True, scene_break: str = DEFAULT_BREAK, empty: bool = False) -> dict[str, Any]:
    marker = " ".join(str(scene_break or "").split())
    if len(marker) > MAX_BREAK:
        raise CompileError(f"A scene-break marker is at most {MAX_BREAK} characters.")
    return {"titles": bool(titles), "scene_break": marker or DEFAULT_BREAK, "empty": bool(empty)}


def chapters(world_id: str, doc: Document, include_empty: bool) -> list[dict[str, Any]]:
    """The plan's chapters in order: [{label, text (as typed, line endings normalised),
    words (a link's raw text -> what it reads as), count}]."""
    cards = {c.id: c.title for c in snapshot.cards(world_id)}
    chapter_list = doc.data.get("chapters", [])
    labels = {c.get("id", ""): plans.chapter_label(c, n) for n, c in enumerate(chapter_list)}

    def label(kind: str, item_id: str) -> str:
        return cards.get(item_id, "") if kind == "card" else labels.get(item_id, "") if kind == "chapter" else ""

    out = []
    for n, chapter in enumerate(chapter_list):
        stored = manuscript.get(world_id, doc.id, chapter.get("id", ""))
        text = stored.text if stored else ""
        if not text.strip() and not include_empty:
            continue
        out.append({"label": plans.chapter_label(chapter, n), "text": text.replace("\r\n", "\n").replace("\r", "\n"),
                    "words": lambda raw: manuscript_links.flatten(raw, label), "count": manuscript.words(text)})
    return out


def _plan(world_id: str, plan_id: str) -> tuple[World, Document]:
    world = worlds.get_world(world_id)
    doc = doc_store.get_doc(world_id, plan_id)
    if doc.kind != "plan":
        raise CompileError("Only a story plan's manuscript is compiled.")
    return world, doc


def markdown_for(world_id: str, doc: Document, opts: dict[str, Any]) -> str | None:
    """The compiled Markdown, or None when no chapter has text (and empty ones aren't asked for)."""
    parts = chapters(world_id, doc, opts["empty"])
    if not any(p["text"].strip() for p in parts):
        return None
    lines = [f"# {doc.title}", ""]
    for part in parts:
        if opts["titles"]:
            lines += [f"## {part['label']}", ""]
        if part["text"].strip():  # a chapter with no text adds its title only (or nothing)
            lines += [*fmt.markdown_text(part["text"], part["words"], opts["scene_break"]), ""]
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
            out.append(_e(words(node["raw"])))
        else:
            tag = _TAGS[node["k"]]
            out.append(f"<{tag}>{_inline(node['kids'], words)}</{tag}>")
    return "".join(out)


def _attrs(layout: dict[str, Any] | None, base: str = "") -> str:
    """A line's or a passage's layout, as classes. A passage's alignment and first-line
    indent pass to its lines by inheritance, so a line's own wins; indents add."""
    names = [base]
    if layout:
        names += [f"pr-align-{layout['align']}" if layout.get("align") else "", "pr-first" if layout.get("first") else "",
                  f"pr-indent-{layout['indent']}" if layout.get("indent") else ""]
    joined = " ".join(n for n in names if n)
    return f' class="{joined}"' if joined else ""


def _draw(blocks: list[dict[str, Any]], marker: str, words) -> str:
    out: list[str] = []
    for block in blocks:
        layout = block.get("layout")
        if block["k"] == "break":
            out.append(f'<p class="pr-break" role="separator" aria-label="Scene break">{_e(marker)}</p>')
        elif block["k"] == "passage":
            out.append(f"<div{_attrs(layout, 'pr-passage')}>{_draw(block['blocks'], marker, words)}</div>")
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
            out.append(f"<p{_attrs(layout)}>{_inline(block['kids'], words)}</p>")
    return "".join(out)


def _body(text: str, marker: str, words=manuscript_links.flatten) -> str:
    return _draw(fmt.parse_blocks(text), marker, words)


def print_page(world_id: str, plan_id: str, opts: dict[str, Any]) -> tuple[World, str, str]:
    """(world, title, body HTML) for printing the manuscript: each chapter on a new page."""
    world, doc = _plan(world_id, plan_id)
    parts = chapters(world_id, doc, opts["empty"])
    out = [f'<header class="pr-head"><p class="pr-world">{_e(world.name)}</p><h1>{_e(doc.title)}</h1></header>']
    if not parts:
        out.append('<p class="pr-meta">No chapter of this plan has written text yet.</p>')
    for part in parts:
        out.append('<section class="pr-ms-chapter">' + (f"<h2>{_e(part['label'])}</h2>" if opts["titles"] else "")
                   + _body(part["text"], opts["scene_break"], part["words"]) + "</section>")
    return world, f"{doc.title}: manuscript", "\n".join(out)


def summary(world_id: str, plan_id: str) -> dict[str, Any]:
    """What a compile would hold: chapters with text, and words."""
    _, doc = _plan(world_id, plan_id)
    parts = chapters(world_id, doc, False)
    return {"chapters": len(parts), "words": sum(p["count"] for p in parts), "total": len(doc.data.get("chapters", []))}
