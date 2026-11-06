"""The manuscript's index (M4): every chapter's text kept in memory with the card
names and the [[links]] in it, for backlinks ("Written in chapters" on a card,
"Linked from" on a chapter), Ctrl+K's "Chapters" and renames.

Card names are found as the writing page marks them (static/js/mentionmarks.js
with exactCase, static/js/marks.js): titles and aliases of cards with "Find
mentions" on, only as spelled on the card (the user's M0 answer, option (b)),
whole words, the longest first, at least mentions.MIN_LENGTH characters, never
inside a link. The text is matched as stored, never normalised, so positions are
the page's. Links follow manuscript_links.py (the same rules as links.js); an
explicit link reaches any card, "Find mentions" on or off.

Kept separate from app/mentions.py, whose index scans every plan's notes again
whenever a document is saved: here a quick sweep of the manuscript folder's file
times finds what changed and only those chapters are read again, and a save
re-indexes its own chapter at once (chapter_saved). New card names rescan every
chapter's text from memory; plans and tags only change what links reach, which
is worked out when asked.

Positions sent to the page are UTF-16 code units (what the browser counts).
"""

import json
import os
import re
import threading
import time
import unicodedata
import uuid
from dataclasses import dataclass, field
from typing import Any, Iterable

from app import manuscript_format, manuscript_links, plans, textmatch
from app.mentions import MIN_LENGTH, _WORDCHAR, _trie_pattern
from app.storage import changes, docs as doc_store, history, manuscript, paths, snapshot

ROWS_PER_CHAPTER = 20   # snippets sent per chapter (the count is always complete)
UNDO_KEPT = 20          # link updates that can still be undone, per world
UNDO_SECONDS = 3600     # and for how long
SWEEP_EVERY = 1.0       # seconds between sweeps of the manuscript folder when the app wrote nothing


# --- card names, as spelled ---

def _spelled(name: Any) -> str:
    return unicodedata.normalize("NFC", manuscript_links._trim(str(name or "")))


class ExactMatcher:
    """The names of tracked cards, matched only as spelled on the card."""

    def __init__(self, cards: Iterable[Any]):
        self.names: dict[str, set[str]] = {}
        for card in cards:
            if not card.track_mentions:
                continue
            for name in [card.title, *card.aliases]:
                spelled = _spelled(name)
                if len(spelled.lower()) >= MIN_LENGTH:
                    self.names.setdefault(spelled, set()).add(card.id)
        self.signature = tuple(sorted((k, tuple(sorted(v))) for k, v in self.names.items()))
        core = _trie_pattern(self.names)
        self.regex = re.compile(f"(?<!{_WORDCHAR})(?:{core})(?!{_WORDCHAR})") if core else None

    def find(self, text: str) -> list[tuple[int, int, str]]:
        """[(start, end, name)] outside links, in order."""
        if not self.regex or not text:
            return []
        found = []
        for m in self.regex.finditer(text):
            if m.group(0) in self.names and not inside_link(text, m.start()):
                found.append((m.start(), m.end(), m.group(0)))
        return found


def inside_link(text: str, index: int) -> bool:
    """Whether `index` falls inside a [[link]] on its line: an opening "[[" before
    it with no "]]" between, and a "]]" after it (static/js/marks.js, insideLink)."""
    start = text.rfind("\n", 0, index) + 1
    end = text.find("\n", index)
    end = len(text) if end < 0 else end
    opened = text.rfind("[[", start, index)
    if opened < 0:
        return False
    if text.rfind("]]", start, index) > opened:
        return False
    return text.find("]]", index, end) >= 0


# --- chapters ---

@dataclass(slots=True)
class Chapter:
    plan_id: str
    chapter_id: str
    stamp: Any
    text: str
    revision: int
    updated_at: str
    folded: str = ""
    names: list[tuple[int, int, str]] = field(default_factory=list)
    links: list[manuscript_links.Link] = field(default_factory=list)


def _u16(text: str, index: int) -> int:
    return index if text.isascii() else textmatch.utf16(text, index)


class ManuscriptIndex:
    def __init__(self, world_id: str):
        self.world_id = world_id
        self.key: Any = None
        self.swept = 0.0  # when the manuscript folder was last swept (monotonic seconds)
        self.chapters: dict[tuple[str, str], Chapter] = {}
        self.matcher: ExactMatcher | None = None
        self.cards: list[Any] = []
        self.cards_version: Any = None
        self.docs_key: Any = None
        self.plans: dict[str, dict[str, Any]] = {}     # plan id -> {title, chapters: [(id, title)], notes}
        self.resolvers: dict[str, manuscript_links.LinkResolver] = {}
        self.undo: dict[str, dict[str, Any]] = {}

    # --- keeping up ---

    def _files(self) -> dict[tuple[str, str], tuple[int, int]]:
        root = paths.manuscript_dir(self.world_id)
        found: dict[tuple[str, str], tuple[int, int]] = {}
        if not root.is_dir():
            return found
        with os.scandir(root) as plans_dir:
            for plan in plans_dir:
                if not plan.is_dir():
                    continue
                with os.scandir(plan.path) as files:
                    for entry in files:
                        if entry.name.endswith(".json") and entry.is_file():
                            stat = entry.stat()
                            found[(plan.name, entry.name[:-5])] = (stat.st_mtime_ns, stat.st_size)
        return found

    def refresh(self) -> None:
        w = self.world_id
        quick = (changes.generation(w), snapshot.version(w), changes.folder_stamp(paths.documents_dir(w)),
                 changes.stamp(paths.world_file(w)))
        # The manuscript folder is swept at most once a second: the app's own writes
        # (counted by the generation) sweep it at once, and its saves index their
        # chapter directly; a change made outside the app is seen within a second.
        now = time.monotonic()
        if self.key is not None and quick == self.key[:4] and now - self.swept < SWEEP_EVERY:
            return
        files = self._files()
        self.swept = now
        key = (*quick, tuple(sorted(files.items())))
        if key == self.key:
            return
        cards_version = snapshot.version(w)
        rescan = False
        if cards_version != self.cards_version or self.matcher is None:
            self.cards = snapshot.cards(w)
            matcher = ExactMatcher(self.cards)
            rescan = self.matcher is None or matcher.signature != self.matcher.signature
            self.matcher = matcher if rescan else self.matcher
            self.cards_version = cards_version
            self.resolvers = {}
        docs_key = key[2]
        if docs_key != self.docs_key:
            self.plans = {}
            for doc in doc_store.all_docs(w):
                if doc.kind != "plan":
                    continue
                self.plans[doc.id] = {
                    "title": doc.title,
                    "chapters": [(c.get("id", ""), c.get("title") or "") for c in doc.data.get("chapters", [])],
                    "notes": [item for item in plans.writing(doc.data) if "[[" in item["note"]],
                }
            self.docs_key = docs_key
            self.resolvers = {}

        fresh: dict[tuple[str, str], Chapter] = {}
        for where, stamp in files.items():
            old = self.chapters.get(where)
            if old is not None and old.stamp == stamp:
                if rescan:
                    old.names = self.matcher.find(old.text)
                fresh[where] = old
                continue
            chapter = self._read(*where, stamp)
            if chapter is not None:
                fresh[where] = chapter
        self.chapters = fresh
        self.key = key

    def _read(self, plan_id: str, chapter_id: str, stamp: Any) -> Chapter | None:
        try:
            data = json.loads(paths.chapter_text_file(self.world_id, plan_id, chapter_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None  # being written, or damaged: the next sweep tries again
        return self._entry(plan_id, chapter_id, stamp, data)

    def _entry(self, plan_id: str, chapter_id: str, stamp: Any, data: dict[str, Any]) -> Chapter:
        # Offsets are unchanged: only the words of line markers and fences are blanked.
        text = manuscript_format.mask_layout(str(data.get("text") or ""))
        return Chapter(plan_id, chapter_id, stamp, text, int(data.get("revision") or 0), str(data.get("updated_at") or ""),
                       folded=textmatch.fold(text), names=self.matcher.find(text) if self.matcher else [],
                       links=manuscript_links.parse_links(text))

    def saved(self, plan_id: str, chapter_id: str, data: dict[str, Any]) -> None:
        """A chapter just saved: index it now (its file's new stamp with it)."""
        if self.matcher is None:
            return  # nothing built yet: the first question builds everything
        stamp = changes.stamp(paths.chapter_text_file(self.world_id, plan_id, chapter_id))
        self.chapters[(plan_id, chapter_id)] = self._entry(plan_id, chapter_id, stamp, data)

    # --- what links reach ---

    def resolver(self, plan_id: str) -> manuscript_links.LinkResolver:
        if plan_id not in self.resolvers:
            plan = self.plans.get(plan_id, {"chapters": []})
            tags = [tag for card in self.cards for tag in card.tags]
            self.resolvers[plan_id] = manuscript_links.LinkResolver(
                self.cards, [{"id": i, "title": t} for i, t in plan["chapters"]], tags)
        return self.resolvers[plan_id]

    def label(self, plan_id: str, chapter_id: str) -> str:
        for c, (cid, title) in enumerate(self.plans.get(plan_id, {}).get("chapters", [])):
            if cid == chapter_id:
                return f"Chapter {c + 1}: {title}" if title else f"Chapter {c + 1}"
        return "A chapter no longer in its plan"

    def order(self, chapter: Chapter) -> tuple:
        plan = self.plans.get(chapter.plan_id)
        ids = [cid for cid, _ in plan["chapters"]] if plan else []
        return ((plan or {}).get("title", "").casefold(), chapter.plan_id,
                ids.index(chapter.chapter_id) if chapter.chapter_id in ids else len(ids))

    def listed(self) -> list[Chapter]:
        """Chapters still in a plan, in plan and chapter order."""
        alive = [c for c in self.chapters.values()
                 if c.plan_id in self.plans and any(cid == c.chapter_id for cid, _ in self.plans[c.plan_id]["chapters"])]
        return sorted(alive, key=self.order)

    # --- answers ---

    def _row(self, text: str, start: int, end: int, via: str) -> dict[str, Any]:
        piece = manuscript_format.plain_snippet(textmatch.snippet(text, start, end), textmatch.utf16)
        at = _u16(text, start)
        return {"via": via, "at": at, "length": _u16(text, end) - at, "snippet": piece["text"], "ranges": piece["ranges"]}

    def for_card(self, card_id: str) -> dict[str, Any]:
        """Where chapters name or link to this card: by chapter, with counts and snippets."""
        out = []
        total = 0
        for chapter in self.listed():
            resolver = self.resolver(chapter.plan_id)
            spans = [(s, e, "name") for s, e, name in chapter.names if card_id in self.matcher.names.get(name, ())]
            for link in chapter.links:
                found = resolver.resolve(link)
                if found["state"] == "ok" and found["targets"][0] == {"kind": "card", "id": card_id}:
                    spans.append((link.start, link.end, "link"))
            if not spans:
                continue
            spans.sort()
            links = sum(1 for *_, via in spans if via == "link")
            total += len(spans)
            out.append({
                "plan_id": chapter.plan_id, "plan_title": self.plans[chapter.plan_id]["title"],
                "chapter_id": chapter.chapter_id, "chapter_label": self.label(chapter.plan_id, chapter.chapter_id),
                "count": len(spans), "links": links, "names": len(spans) - links,
                "rows": [self._row(chapter.text, s, e, via) for s, e, via in spans[:ROWS_PER_CHAPTER]],
            })
        return {"card_id": card_id, "chapters": out, "count": total}

    def plan_cards(self, plan_id: str) -> dict[str, dict[str, dict[str, Any]]]:
        """For each chapter of the plan: the cards its text names or links to, with
        how many times and where first ({chapter: {card: {count, links, names, at, length}}})."""
        out: dict[str, dict[str, dict[str, Any]]] = {}
        resolver = self.resolver(plan_id)
        for chapter in self.listed():
            if chapter.plan_id != plan_id:
                continue
            found: dict[str, dict[str, Any]] = {}

            def add(card_id: str, start: int, end: int, via: str) -> None:
                row = found.setdefault(card_id, {"count": 0, "links": 0, "names": 0, "start": start, "end": end})
                row["count"] += 1
                row["links" if via == "link" else "names"] += 1
                if start < row["start"]:
                    row["start"], row["end"] = start, end

            for start, end, name in chapter.names:
                for card_id in self.matcher.names.get(name, ()):
                    add(card_id, start, end, "name")
            for link in chapter.links:
                hit = resolver.resolve(link)
                if hit["state"] == "ok" and hit["targets"][0]["kind"] == "card":
                    add(hit["targets"][0]["id"], link.start, link.end, "link")
            for row in found.values():
                start, end = row.pop("start"), row.pop("end")
                row["at"] = _u16(chapter.text, start)
                row["length"] = _u16(chapter.text, end) - row["at"]
            if found:
                out[chapter.chapter_id] = found
        return out

    def linked_from(self, plan_id: str, chapter_id: str) -> dict[str, Any]:
        """The plan's chapters whose [[links]] reach this chapter, and planner notes
        that link to it."""
        target = {"kind": "chapter", "id": chapter_id}
        resolver = self.resolver(plan_id)
        chapters = []
        for chapter in self.listed():
            if chapter.plan_id != plan_id or chapter.chapter_id == chapter_id:
                continue
            spans = [(l.start, l.end) for l in chapter.links
                     if (f := resolver.resolve(l))["state"] == "ok" and f["targets"][0] == target]
            if spans:
                chapters.append({"chapter_id": chapter.chapter_id, "chapter_label": self.label(plan_id, chapter.chapter_id),
                                 "count": len(spans), "rows": [self._row(chapter.text, s, e, "link") for s, e in spans[:ROWS_PER_CHAPTER]]})
        notes = []
        for item in self.plans.get(plan_id, {}).get("notes", []):
            spans = [(l.start, l.end) for l in manuscript_links.parse_links(item["note"])
                     if (f := resolver.resolve(l))["state"] == "ok" and f["targets"][0] == target]
            if spans:
                s, e = spans[0]
                piece = textmatch.snippet(item["note"], s, e)
                notes.append({"target": item["target"], "id": item["id"], "label": item["label"], "count": len(spans),
                              "snippet": piece["text"], "ranges": piece["ranges"]})
        return {"chapters": chapters, "notes": notes}

    def search(self, terms: list[str]) -> list[dict[str, Any]]:
        """Chapters with every folded term in their label or text: title matches
        first, then the most recently written."""
        hits = []
        for chapter in self.listed():
            label = self.label(chapter.plan_id, chapter.chapter_id)
            flabel = textmatch.fold(label)
            if not all(t in flabel or t in chapter.folded for t in terms):
                continue
            in_title = all(t in flabel for t in terms)
            hit: dict[str, Any] = {
                "kind": "chapter", "id": chapter.chapter_id, "doc_id": chapter.plan_id, "title": label,
                "subtitle": self.plans[chapter.plan_id]["title"],
                "tier": "title" if in_title else "text", "field": "Title" if in_title else "Text", "snippet": None,
                "updated": chapter.updated_at,
            }
            hits.append((0 if in_title else 1, hit))
        hits.sort(key=lambda item: item[1]["updated"], reverse=True)
        hits.sort(key=lambda item: item[0])
        return [hit for _, hit in hits]

    def finish(self, hit: dict[str, Any], terms: list[str]) -> dict[str, Any]:
        """A search hit made ready to show: its title's matches, a snippet and where
        the first match is. Only the hits shown pay for it."""
        hit["title_ranges"] = textmatch.all_ranges(hit["title"], terms)
        chapter = self.chapters.get((hit["doc_id"], hit["id"]))
        span = _first(chapter, terms) if chapter else None
        if span:
            piece = manuscript_format.plain_snippet(textmatch.snippet(chapter.text, *span), textmatch.utf16)
            piece["ranges"] = textmatch.all_ranges(piece["text"], terms)
            at = _u16(chapter.text, span[0])
            hit.update(snippet=piece, field="Text", at=at, length=_u16(chapter.text, span[1]) - at)
        return hit

    # --- renames ---

    def _lost(self, kind: str, target_id: str, before: dict[str, Any], plan_id: str = "") -> list[tuple[Chapter, list[manuscript_links.Link]]]:
        """Links that reached the target under its old names and don't now."""
        out = []
        target = {"kind": kind, "id": target_id}
        olds: dict[str, manuscript_links.LinkResolver] = {}  # one per plan: 2,000 cards each
        for chapter in self.listed():
            if kind == "chapter" and chapter.plan_id != plan_id:
                continue
            if not any(not link.id and link.kind in ("any", kind) for link in chapter.links):
                continue
            if chapter.plan_id not in olds:
                olds[chapter.plan_id] = self._was(kind, target_id, before, chapter.plan_id)
            was = olds[chapter.plan_id]
            now = self.resolver(chapter.plan_id)
            lost = [link for link in chapter.links
                    if not link.id and link.kind in ("any", kind)
                    and (w := was.resolve(link))["state"] == "ok" and w["targets"][0] == target
                    and not ((n := now.resolve(link))["state"] == "ok" and n["targets"][0] == target)]
            if lost:
                out.append((chapter, lost))
        return out

    def _was(self, kind: str, target_id: str, before: dict[str, Any], plan_id: str) -> manuscript_links.LinkResolver:
        plan = self.plans.get(plan_id, {"chapters": []})
        cards = [{"id": c.id, "title": c.title, "aliases": c.aliases} for c in self.cards]
        chapters = [{"id": i, "title": t} for i, t in plan["chapters"]]
        if kind == "card":
            cards = [{**c, "title": before.get("title", c["title"]), "aliases": before.get("aliases", c["aliases"])}
                     if c["id"] == target_id else c for c in cards]
        else:
            chapters = [{**c, "title": before.get("title", c["title"])} if c["id"] == target_id else c for c in chapters]
        return manuscript_links.LinkResolver(cards, chapters, [tag for card in self.cards for tag in card.tags])

    def renamed(self, kind: str, target_id: str, before: dict[str, Any], plan_id: str = "") -> dict[str, Any]:
        lost = self._lost(kind, target_id, before, plan_id)
        return {"chapters": len(lost), "links": sum(len(links) for _, links in lost),
                "names": sorted({link.name for _, links in lost for link in links})}


def _first(chapter: Chapter, terms: list[str]) -> tuple[int, int] | None:
    """The first occurrence of any term in the chapter's text, in the text's own positions."""
    best = None
    for term in terms:
        at = chapter.folded.find(term)
        if at >= 0 and (best is None or at < best[0]):
            best = (at, term)
    if best is None:
        return None
    at, term = best
    text = chapter.text
    if text.isascii():
        return at, at + len(term)
    # Folding keeps most characters one for one: look near the same place first.
    left = max(0, at - 200)
    window = text[left:at + len(term) + 200]
    span = textmatch.find(window, term)
    if span:
        return left + span[0], left + span[1]
    return textmatch.find(text, term)


# --- one index per world ---

_indexes: dict[str, ManuscriptIndex] = {}
_locks: dict[str, threading.RLock] = {}
_guard = threading.Lock()


def _get(world_id: str) -> tuple[ManuscriptIndex, threading.RLock]:
    with _guard:
        return _indexes.setdefault(world_id, ManuscriptIndex(world_id)), _locks.setdefault(world_id, threading.RLock())


def index_for(world_id: str) -> ManuscriptIndex:
    """The world's manuscript index, brought up to date."""
    index, lock = _get(world_id)
    with lock:
        index.refresh()
    return index


def chapter_saved(world_id: str, plan_id: str, chapter_id: str, data: dict[str, Any]) -> float:
    """Re-index one chapter after its save; the time it took, in ms."""
    started = time.perf_counter()
    index, lock = _get(world_id)
    with lock:
        index.saved(plan_id, chapter_id, data)
    return (time.perf_counter() - started) * 1000


def written_in(world_id: str, card_id: str) -> dict[str, Any]:
    index, lock = _get(world_id)
    with lock:
        index.refresh()
        return index.for_card(card_id)


def linked_from(world_id: str, plan_id: str, chapter_id: str) -> dict[str, Any]:
    index, lock = _get(world_id)
    with lock:
        index.refresh()
        return index.linked_from(plan_id, chapter_id)


def plan_cards(world_id: str, plan_id: str) -> dict[str, dict[str, dict[str, Any]]]:
    index, lock = _get(world_id)
    with lock:
        index.refresh()
        return index.plan_cards(plan_id)


def search(world_id: str, terms: list[str]) -> list[dict[str, Any]]:
    index, lock = _get(world_id)
    with lock:
        index.refresh()
        return index.search(terms)


def finish(world_id: str, hit: dict[str, Any], terms: list[str]) -> dict[str, Any]:
    index, lock = _get(world_id)
    with lock:
        return index.finish(hit, terms)


def renamed(world_id: str, kind: str, target_id: str, before: dict[str, Any], plan_id: str = "") -> dict[str, Any]:
    index, lock = _get(world_id)
    with lock:
        index.refresh()
        return index.renamed(kind, target_id, before, plan_id)


def relink(world_id: str, kind: str, target_id: str, before: dict[str, Any], plan_id: str = "") -> dict[str, Any]:
    """Point the links that the rename left behind at the target again, keeping
    each link's words (its shown text, or the old name). Each chapter is kept in
    its version history first; the answer carries an undo token."""
    index, lock = _get(world_id)
    with lock:
        index.refresh()
        lost = index._lost(kind, target_id, before, plan_id)
    changed, undo, links = [], [], 0
    olds: dict[str, manuscript_links.LinkResolver] = {}  # the old names, one resolver per plan
    for chapter, _ in lost:
        with manuscript.chapter_lock(world_id, chapter.plan_id, chapter.chapter_id):
            current = manuscript.get(world_id, chapter.plan_id, chapter.chapter_id)
            if current is None:
                continue
            with lock:
                index.refresh()
                now = index.resolver(chapter.plan_id)
                if chapter.plan_id not in olds:
                    olds[chapter.plan_id] = index._was(kind, target_id, before, chapter.plan_id)
                was = olds[chapter.plan_id]
            target = {"kind": kind, "id": target_id}
            count = 0

            def rewrite(match: re.Match) -> str:
                nonlocal count
                link = manuscript_links.parse_inner(match.group(1))
                if (link is None or link.id or link.kind not in ("any", kind)
                        or not ((w := was.resolve(link))["state"] == "ok" and w["targets"][0] == target)
                        or ((n := now.resolve(link))["state"] == "ok" and n["targets"][0] == target)):
                    return match.group(0)
                count += 1
                return now.link_to(kind, target_id, words=link.shown or link.name)

            text = manuscript_links.LINK.sub(rewrite, current.text)
            if not count:
                continue
            if kind == "card":
                new_title = next((c.title for c in index.cards if c.id == target_id), "")
            else:
                new_title = dict(index.plans.get(chapter.plan_id, {}).get("chapters", [])).get(target_id, "")
            history.keep(world_id, "chapter", manuscript.key(chapter.plan_id, chapter.chapter_id),
                         current.model_dump(mode="json"), note=f"Before updating links to “{new_title}”")
            saved = manuscript.save(world_id, chapter.plan_id, chapter.chapter_id, text, current.revision)
            data = saved.model_dump(mode="json")
            chapter_saved(world_id, chapter.plan_id, chapter.chapter_id, data)
            changed.append({**data, "exists": True, "words": manuscript.words(text)})
            undo.append({"plan_id": chapter.plan_id, "chapter_id": chapter.chapter_id, "revision": saved.revision, "text": current.text})
            links += count
    token = ""
    if undo:
        token = uuid.uuid4().hex
        with lock:
            now_s = time.time()
            index.undo = {k: v for k, v in index.undo.items() if now_s - v["at"] < UNDO_SECONDS}
            while len(index.undo) >= UNDO_KEPT:
                index.undo.pop(next(iter(index.undo)))
            index.undo[token] = {"at": now_s, "items": undo}
    return {"changed": changed, "chapters": len(changed), "links": links, "undo": token}


class UndoGone(Exception):
    status = 410


def undo_relink(world_id: str, token: str) -> dict[str, Any]:
    """Put back each chapter a link update changed, unless it changed again since
    (then its earlier text stays in its version history, and it's counted)."""
    index, lock = _get(world_id)
    with lock:
        record = index.undo.pop(token, None)
    if record is None:
        raise UndoGone("That update can't be undone any more. Each chapter's earlier text is in its version history.")
    changed, skipped = [], 0
    for item in record["items"]:
        with manuscript.chapter_lock(world_id, item["plan_id"], item["chapter_id"]):
            current = manuscript.get(world_id, item["plan_id"], item["chapter_id"])
            if current is None or current.revision != item["revision"]:
                skipped += 1
                continue
            saved = manuscript.save(world_id, item["plan_id"], item["chapter_id"], item["text"], current.revision)
            data = saved.model_dump(mode="json")
            chapter_saved(world_id, item["plan_id"], item["chapter_id"], data)
            changed.append({**data, "exists": True, "words": manuscript.words(item["text"])})
    return {"changed": changed, "skipped": skipped}


def reset() -> None:
    with _guard:
        _indexes.clear()
        _locks.clear()
