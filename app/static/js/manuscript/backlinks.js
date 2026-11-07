// A chapter's backlinks in its side panel (manuscript, M4).
//
// "Mentions here": the cards this chapter names, by count, from the page itself
// (so it follows the text as typed): "Linked" for [[links]] that reach a card,
// "By name" for card names marked in the text (marks.js, only as spelled). Each
// card has Previous and Next, which select its uses in the text in turn, and
// Open, which opens the card beside.
//
// "Linked from": the plan's other chapters whose links reach this one, and planner
// notes that link to it (GET …/linked-from, app/manuscript_index.py): a snippet
// opens that chapter at the link, a note opens the planner at its chapter or scene.
import { api, urls } from "../api.js";
import { emphasised, h, icon, iconButton, toneStyle, typeIcon, uid } from "../dom.js";
import { cardNames } from "../mentionmarks.js";
import { parseLinks } from "./links.js";
import { rangeFor, readText } from "./text.js";

const plural = (n, one, many = `${one}s`) => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const LINKED_DELAY = 600;  // ms after another chapter or the plan is saved

export class MentionsHere {
  // view: the chapter's view; links: its ChapterLinks (what links reach).
  constructor(view, links) {
    this.view = view;
    this.links = links;
    const headingId = uid("ms-mentions-");
    this.summary = h("p", { class: "ms-links-summary" });
    this.linked = h("ul", { class: "ms-mentions-list" });
    this.named = h("ul", { class: "ms-mentions-list" });
    this.linkedHead = h("h4", { class: "ms-side-sub" }, "Linked");
    this.namedHead = h("h4", { class: "ms-side-sub" }, "By name");
    this.el = h("section", { class: "ms-mentions", "aria-labelledby": headingId },
      h("h3", { class: "ms-side-title", id: headingId }, "Mentions here"), this.summary,
      this.linkedHead, this.linked, this.namedHead, this.named);
  }

  get store() {
    return this.view.ctx.store;
  }

  // Card id -> uses, for links (from the text) and names (the marks the page shows).
  counts(text) {
    const linked = new Map();
    for (const link of parseLinks(text)) {
      const found = this.links.resolver.resolve(link);
      if (found.state === "ok" && found.targets[0].kind === "card") linked.set(found.targets[0].id, (linked.get(found.targets[0].id) || 0) + 1);
    }
    const named = new Map();
    for (const mark of cardNames.editors.get(this.view.editor)?.ranges || []) {
      for (const id of mark.cards) named.set(id, (named.get(id) || 0) + 1);
    }
    return { linked, named };
  }

  render(text) {
    const { linked, named } = this.counts(text);
    const title = (id) => this.store.getDoc("card", id)?.title || "A card";
    const sorted = (map) => [...map].filter(([id]) => this.store.getDoc("card", id))
      .sort((a, b) => b[1] - a[1] || title(a[0]).localeCompare(title(b[0])));
    const linkedRows = sorted(linked);
    const namedRows = sorted(named);
    const drawn = JSON.stringify([linkedRows, namedRows, [...linked.keys(), ...named.keys()].map(title), cardNames.enabled]);
    if (drawn === this.drawn) return;
    this.drawn = drawn;
    const cards = new Set([...linked.keys(), ...named.keys()]).size;
    this.summary.textContent = cards
      ? `${plural(cards, "card")}: ${plural(linkedRows.reduce((s, [, n]) => s + n, 0), "link")}, `
        + `${namedRows.reduce((s, [, n]) => s + n, 0).toLocaleString()} by name`
      : "No card is linked or named here yet.";
    this.linkedHead.hidden = !linkedRows.length;
    this.namedHead.hidden = !namedRows.length && cardNames.enabled;
    this.linked.replaceChildren(...linkedRows.map(([id, n]) => this.row(id, n, "link")));
    this.named.replaceChildren(...(cardNames.enabled
      ? namedRows.map(([id, n]) => this.row(id, n, "name"))
      : [h("li", { class: "ms-scene-none" }, "Card names aren't marked in writing (world menu), so none are counted here.")]));
  }

  row(id, count, via) {
    const doc = this.store.getDoc("card", id);
    const type = this.store.cardType(doc?.type);
    const name = doc?.title || "A card";
    const what = via === "link" ? "link to" : "use of the name";
    const prev = iconButton("arrow-up", `Previous ${what} ${name}`);
    const next = iconButton("arrow-down", `Next ${what} ${name}`);
    const open = iconButton("columns", `Open ${name} beside`);
    prev.addEventListener("click", () => this.jump(id, via, -1));
    next.addEventListener("click", () => this.jump(id, via, 1));
    open.addEventListener("click", () => this.view.ctx.open("card", id, { beside: true, focus: true }));
    return h("li", { class: "ms-mention-row", dataset: { card: id } },
      h("span", { class: "tone-icon", style: toneStyle(type) }, typeIcon(type, "icon small")),
      h("span", { class: "ms-mention-name" }, name),
      h("span", { class: "ms-link-count" }, `${count.toLocaleString()}×`),
      h("span", { class: "ms-mention-tools" }, prev, next, open));
  }

  // This card's uses of one kind, as ranges in the text, in order.
  uses(id, via) {
    const { editor } = this.view;
    if (via === "name") {
      return (cardNames.editors.get(editor)?.ranges || []).filter((mark) => mark.cards.includes(id) && !mark.range.collapsed)
        .map((mark) => mark.range.cloneRange());
    }
    return parseLinks(readText(editor)).filter((link) => {
      const found = this.links.resolver.resolve(link);
      return found.state === "ok" && found.targets[0].kind === "card" && found.targets[0].id === id;
    }).map((link) => rangeFor(editor, link.start, link.end));
  }

  jump(id, via, by) {
    const view = this.view;
    if (view.mode === "read") view.setMode("write", { quiet: true });
    const uses = this.uses(id, via).sort((a, b) => a.compareBoundaryPoints(Range.START_TO_START, b));
    if (!uses.length) return;
    const selection = getSelection();
    const inside = selection?.rangeCount && view.editor.contains(selection.anchorNode);
    let target;
    if (inside) {
      const here = selection.getRangeAt(0).cloneRange();
      here.collapse(by < 0);  // from the start going back, from the end going on
      target = by > 0
        ? uses.find((r) => r.compareBoundaryPoints(Range.START_TO_START, here) >= 0) || uses[0]
        : [...uses].reverse().find((r) => r.compareBoundaryPoints(Range.START_TO_START, here) < 0) || uses.at(-1);
    } else {
      target = by > 0 ? uses[0] : uses.at(-1);
    }
    view.revealRange(target);
    const name = this.store.getDoc("card", id)?.title || "the card";
    view.say(`${uses.indexOf(target) + 1} of ${uses.length}: ${name}${via === "link" ? ", linked" : ""}.`);
  }
}

export class LinkedFrom {
  constructor(view) {
    this.view = view;
    this.seq = 0;
    const headingId = uid("ms-linkedfrom-");
    this.summary = h("p", { class: "ms-links-summary" });
    this.list = h("ul", { class: "ms-links-list" });
    this.el = h("section", { class: "ms-linked-from", "aria-labelledby": headingId },
      h("h3", { class: "ms-side-title", id: headingId }, "Linked from"), this.summary, this.list);
    this.onChapter = (event) => {
      const { planId, chapterId } = event.detail;
      if (planId === view.planId && chapterId !== view.chapterId) this.schedule();
    };
    this.onDocument = (event) => { if (event.detail.doc?.id === view.planId) this.schedule(); };
    view.ctx.store.addEventListener("chapter", this.onChapter);
    view.ctx.store.addEventListener("document", this.onDocument);
  }

  schedule(delay = LINKED_DELAY) {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.fetch(), delay);
  }

  async fetch() {
    const seq = ++this.seq;
    const { view } = this;
    try {
      const data = await api.get(`${urls.world(view.ctx.store.worldId)}/documents/${encodeURIComponent(view.planId)}/chapters/${encodeURIComponent(view.chapterId)}/linked-from`);
      if (seq !== this.seq || !view.alive) return;
      this.render(data);
    } catch {
      // The server unreachable: the list stays as it was.
    }
  }

  render({ chapters, notes }) {
    const { view } = this;
    const count = chapters.reduce((s, c) => s + c.count, 0) + notes.reduce((s, n) => s + n.count, 0);
    this.summary.textContent = count
      ? `${plural(count, "link")} from ${plural(chapters.length + notes.length, "place")}`
      : "No other chapter or planner note links here yet.";
    const rows = chapters.map((chapter) => {
      const row = chapter.rows[0];
      const open = h("button", { type: "button", class: "ms-link-jump", "aria-label": `${chapter.chapter_label}, ${plural(chapter.count, "link")}. Open it at the first.` },
        icon("pen", "icon small"), h("span", { class: "ms-link-name" }, chapter.chapter_label));
      open.addEventListener("click", (event) => view.ctx.open("chapter", `${view.planId}~${chapter.chapter_id}`, {
        beside: event.ctrlKey || event.metaKey, focus: { at: row.at, length: row.length }, state: { title: chapter.chapter_label } }));
      return h("li", { class: "ms-link-row", dataset: { state: "ok", doc: `chapter:${view.planId}~${chapter.chapter_id}`, opens: "here" } }, open,
        h("span", { class: "ms-link-state" }, "Chapter"), h("span", { class: "ms-link-count" }, plural(chapter.count, "link")),
        h("p", { class: "ms-linked-snippet" }, emphasised(row.snippet, row.ranges, "mt-hit")));
    });
    for (const note of notes) {
      const label = `${note.label} (${note.target === "chapter" ? "chapter note" : "scene note"})`;
      const open = h("button", { type: "button", class: "ms-link-jump", "aria-label": `${label}, in the planner. Open it there.` },
        icon("plan", "icon small"), h("span", { class: "ms-link-name" }, label));
      open.addEventListener("click", (event) => view.ctx.open("plan", view.planId, { beside: event.ctrlKey || event.metaKey, focus: { [note.target]: note.id } }));
      rows.push(h("li", { class: "ms-link-row", dataset: { state: "ok", doc: `plan:${view.planId}`, opens: "here" } }, open,
        h("span", { class: "ms-link-state" }, "Planner"), h("span", { class: "ms-link-count" }, plural(note.count, "link")),
        h("p", { class: "ms-linked-snippet" }, emphasised(note.snippet, note.ranges, "mt-hit"))));
    }
    this.list.replaceChildren(...rows);
  }

  destroy() {
    clearTimeout(this.timer);
    this.view.ctx.store.removeEventListener("chapter", this.onChapter);
    this.view.ctx.store.removeEventListener("document", this.onDocument);
  }
}
