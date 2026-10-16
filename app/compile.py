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
  *italic*, > quotes and lists stay Markdown; the printable page formats them
  (built here with every value escaped), each chapter starting on a new page.
"""

import html
import re
from typing import Any

from app import manuscript_links, plans
from app.models import Document, World
from app.storage import docs as doc_store, manuscript, snapshot, worlds

DEFAULT_BREAK = "* * *"
MAX_BREAK = 20
_BREAK = re.compile(r"^\s*(-{3,}|\*{3,})\s*$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^\s*[-*]\s+(.*)$")
_NUMBERED = re.compile(r"^\s*\d+[.)]\s+(.*)$")


class CompileError(Exception):
    status = 422


def options(titles: bool = True, scene_break: str = DEFAULT_BREAK, empty: bool = False) -> dict[str, Any]:
    marker = " ".join(str(scene_break or "").split())
    if len(marker) > MAX_BREAK:
        raise CompileError(f"A scene-break marker is at most {MAX_BREAK} characters.")
    return {"titles": bool(titles), "scene_break": marker or DEFAULT_BREAK, "empty": bool(empty)}


def chapters(world_id: str, doc: Document, include_empty: bool) -> list[dict[str, Any]]:
    """The plan's chapters in order, with their text flattened: [{label, text, words}]."""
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
        flat = manuscript_links.flatten(text.replace("\r\n", "\n").replace("\r", "\n"), label)
        out.append({"label": plans.chapter_label(chapter, n), "text": flat, "words": manuscript.words(text)})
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
            body = [opts["scene_break"] if _BREAK.match(line) else line for line in part["text"].split("\n")]
            lines += [*body, ""]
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


def _inline(text: str) -> str:
    """Escaped text with **bold** and *italic* / _italic_ as tags (added after escaping)."""
    out = _e(text)
    out = re.sub(r"\*\*([^*\n]+)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"(?<![\w*])\*([^*\s][^*\n]*)\*(?![\w*])", r"<em>\1</em>", out)
    return re.sub(r"(?<![\w_])_([^_\s][^_\n]*)_(?![\w_])", r"<em>\1</em>", out)


def _body(text: str, marker: str) -> str:
    out: list[str] = []
    listing = ""  # "ul" or "ol" while a list is open
    for line in text.split("\n"):
        heading, bullet, numbered = _HEADING.match(line), _BULLET.match(line), _NUMBERED.match(line)
        if (bullet or numbered) and not _BREAK.match(line):
            tag = "ul" if bullet else "ol"
            if listing != tag:
                if listing:
                    out.append(f"</{listing}>")
                out.append(f"<{tag}>")
                listing = tag
            out.append(f"<li>{_inline((bullet or numbered).group(1))}</li>")
            continue
        if listing:
            out.append(f"</{listing}>")
            listing = ""
        if _BREAK.match(line):
            out.append(f'<p class="pr-break" role="separator" aria-label="Scene break">{_e(marker)}</p>')
        elif heading:
            level = min(6, len(heading.group(1)) + 2)
            out.append(f"<h{level}>{_inline(heading.group(2))}</h{level}>")
        elif line.startswith(">"):
            out.append(f"<blockquote>{_inline(line[1:].lstrip())}</blockquote>")
        elif line.strip():
            out.append(f"<p>{_inline(line)}</p>")
    if listing:
        out.append(f"</{listing}>")
    return "".join(out)


def print_page(world_id: str, plan_id: str, opts: dict[str, Any]) -> tuple[World, str, str]:
    """(world, title, body HTML) for printing the manuscript: each chapter on a new page."""
    world, doc = _plan(world_id, plan_id)
    parts = chapters(world_id, doc, opts["empty"])
    out = [f'<header class="pr-head"><p class="pr-world">{_e(world.name)}</p><h1>{_e(doc.title)}</h1></header>']
    if not parts:
        out.append('<p class="pr-meta">No chapter of this plan has written text yet.</p>')
    for part in parts:
        out.append('<section class="pr-ms-chapter">' + (f"<h2>{_e(part['label'])}</h2>" if opts["titles"] else "")
                   + _body(part["text"], opts["scene_break"]) + "</section>")
    return world, f"{doc.title}: manuscript", "\n".join(out)


def summary(world_id: str, plan_id: str) -> dict[str, Any]:
    """What a compile would hold: chapters with text, and words."""
    _, doc = _plan(world_id, plan_id)
    parts = chapters(world_id, doc, False)
    return {"chapters": len(parts), "words": sum(p["words"] for p in parts), "total": len(doc.data.get("chapters", []))}
