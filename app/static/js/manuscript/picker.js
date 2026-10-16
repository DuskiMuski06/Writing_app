// The link picker (manuscript, M3): typing "[[" in a chapter lists the world's
// cards, this plan's chapters and the tags; what's typed next filters the list
// ("#" for tags only, "card:" or "chapter:" for one kind). Up and Down choose,
// Enter or Tab inserts the link, Escape closes the list and leaves the text as
// typed. The text keeps the focus throughout, so typing, composition and undo are
// the editor's own; inserting is one undoable edit replacing "[[" and the filter.
// Nothing pairs brackets: "]]" comes only with a chosen link.
import { h, icon, toneStyle, typeIcon, uid } from "../dom.js";
import { nameKey } from "../tagrefs.js";
import { chapterLabel } from "./linking.js";
import { insertText, rangeFor, select, selectionOffsets } from "./text.js";

const LIMITS = { card: 8, chapter: 5, tag: 5 };
const MAX_FILTER = 60;  // characters typed after "[[" before the list gives up
const GROUPS = { card: "Cards", chapter: "Chapters in this plan", tag: "Tags" };

// How well a name (already folded by nameKey) matches what's typed: 0 the same,
// 1 starts with it, 2 a word starts with it, 3 contains it; -1 not at all.
function score(k, key) {
  if (!key) return 3;
  if (k === key) return 0;
  if (k.startsWith(key)) return 1;
  if (k.includes(` ${key}`)) return 2;
  return k.includes(key) ? 3 : -1;
}

const blockOf = (node, root) => {
  let n = node.nodeType === Node.TEXT_NODE ? node.parentNode : node;
  while (n && n.parentNode !== root) n = n.parentNode;
  return n;
};

export class LinkPicker {
  // view: the chapter's view; links: its ChapterLinks (the resolver and names).
  constructor(view, links) {
    this.view = view;
    this.links = links;
    this.start = -1;   // where "[[" begins, in the chapter's text; -1 when closed
    this.items = [];
    this.active = 0;
    this.listId = uid("ms-picker-");
    this.el = h("div", { class: "ms-picker", id: this.listId, role: "listbox", "aria-label": "Link to", hidden: true });
    // A press on the list keeps the text focused (and the caret where it is).
    this.el.addEventListener("pointerdown", (event) => event.preventDefault());
    document.body.append(this.el);
  }

  get open() {
    return this.start >= 0;
  }

  // --- following the typing ---

  onInput(event) {
    if (event.isComposing) return;
    if (this.open) {
      this.update();
      return;
    }
    if (event.inputType !== "insertText" || !event.data?.endsWith("[")) return;
    const selection = getSelection();
    const node = selection?.focusNode;
    if (!selection?.isCollapsed || node?.nodeType !== Node.TEXT_NODE) return;
    if (node.data.slice(selection.focusOffset - 2, selection.focusOffset) !== "[[") return;
    const at = selectionOffsets(this.view.editor);
    if (!at) return;
    this.start = at.to - 2;
    this.update({ opening: true });
  }

  update({ opening = false } = {}) {
    const { editor } = this.view;
    const at = selectionOffsets(editor);
    if (!at || at.from !== at.to || at.to < this.start + 2) return this.close();
    const range = rangeFor(editor, this.start, at.to);
    const typed = range.toString();
    if (blockOf(range.startContainer, editor) !== blockOf(range.endContainer, editor)
      || !typed.startsWith("[[") || /[[\]|\n]/.test(typed.slice(2)) || typed.length - 2 > MAX_FILTER) return this.close();
    this.caret = at.to;
    this.query = typed.slice(2);
    this.items = this.search(this.query);
    this.active = 0;
    this.render();
    if (opening) {
      this.view.say(`Link to a card, a chapter or a tag: ${this.items.length ? `${this.items.length} shown` : "nothing matches"}. `
        + "Up and Down choose, Enter links, Escape closes.");
    }
    return undefined;
  }

  // --- what's listed ---

  search(query) {
    let only = "";
    let text = query;
    const prefix = query.match(/^(card|chapter):/i);
    if (query.startsWith("#")) {
      only = "tag";
      text = query.slice(1);
    } else if (prefix) {
      only = prefix[1].toLowerCase();
      text = query.slice(prefix[0].length);
    }
    const key = nameKey(text);
    const { resolver } = this.links;
    // The cards' names folded once per resolver, not on every letter (2,000 cards).
    if (this.folded?.resolver !== resolver) {
      this.folded = { resolver, cards: [...resolver.cards.values()].map((card) => ({
        card, title: nameKey(card.title), aliases: (card.aliases || []).map((alias) => [alias, nameKey(alias)]),
      })) };
    }
    const ranked = (list) => list.filter((item) => item.score >= 0)
      .sort((a, b) => a.score - b.score || a.name.localeCompare(b.name));
    const out = [];
    if (!only || only === "card") {
      const cards = this.folded.cards.map(({ card, title, aliases }) => {
        let best = { score: score(title, key), via: "" };
        for (const [alias, folded] of aliases) {
          const s = score(folded, key);
          if (s >= 0 && (best.score < 0 || s < best.score)) best = { score: s, via: alias };
        }
        return { kind: "card", id: card.id, name: card.title, ...best };
      });
      out.push(...ranked(cards).slice(0, LIMITS.card));
    }
    if (!only || only === "chapter") {
      const chapters = resolver.order.map((id, c) => {
        const chapter = resolver.chapters.get(id);
        const label = chapterLabel(chapter, c);
        // By its title, or by "Chapter 3" for one without a title.
        const scores = [score(nameKey(chapter.title || ""), key), score(nameKey(label), key)].filter((s) => s >= 0);
        return { kind: "chapter", id, name: label, label, score: scores.length ? Math.min(...scores) : -1, via: "" };
      }).filter((item) => item.id !== this.view.chapterId);
      out.push(...ranked(chapters).slice(0, LIMITS.chapter));
    }
    if (!only || only === "tag") {
      const tags = [...resolver.tags.values()].map((tag) => ({ kind: "tag", id: tag, name: `#${tag}`, score: score(nameKey(tag), key), via: "" }));
      out.push(...ranked(tags).slice(0, LIMITS.tag));
    }
    return out;
  }

  hint(item) {
    if (item.kind === "card") {
      const type = this.view.ctx.store.cardType(this.view.ctx.store.getDoc("card", item.id)?.type)?.name || "Card";
      return item.via ? `${type} · also called ${item.via}` : type;
    }
    return item.kind === "tag" ? "Tag" : "Chapter";
  }

  itemIcon(item) {
    if (item.kind === "card") {
      const type = this.view.ctx.store.cardType(this.view.ctx.store.getDoc("card", item.id)?.type);
      return h("span", { class: "tone-icon", style: toneStyle(type) }, typeIcon(type, "icon small"));
    }
    return icon(item.kind === "tag" ? "hash" : "pen", "icon small");
  }

  render() {
    const { editor } = this.view;
    let group = "";
    const rows = [];
    this.items.forEach((item, i) => {
      if (item.kind !== group) {
        group = item.kind;
        rows.push(h("div", { class: "ms-picker-group", role: "presentation" }, GROUPS[item.kind]));
      }
      const option = h("div", {
        class: "ms-picker-option", role: "option", id: `${this.listId}-${i}`, "aria-selected": String(i === this.active),
      }, this.itemIcon(item), h("span", { class: "ms-picker-name" }, item.name), h("span", { class: "ms-picker-hint" }, this.hint(item)));
      option.addEventListener("click", () => this.choose(i));
      rows.push(option);
    });
    if (!this.items.length) {
      rows.push(h("p", { class: "ms-picker-none" }, `Nothing is named “${this.query}”. Keep typing, or Escape to close.`));
    }
    this.el.replaceChildren(...rows);
    this.el.hidden = false;
    editor.setAttribute("aria-controls", this.listId);
    if (this.items.length) editor.setAttribute("aria-activedescendant", `${this.listId}-${this.active}`);
    else editor.removeAttribute("aria-activedescendant");
    this.place();
  }

  // Under the caret, or above it when there's no room below; inside the window.
  place() {
    const range = rangeFor(this.view.editor, this.caret, this.caret);
    let rect = range.getBoundingClientRect();
    if (!rect.height) rect = (range.startContainer.nodeType === Node.TEXT_NODE ? range.startContainer.parentElement : range.startContainer).getBoundingClientRect();
    const width = this.el.offsetWidth;
    const height = this.el.offsetHeight;
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
    const top = rect.bottom + 6 + height <= window.innerHeight - 8 ? rect.bottom + 6 : Math.max(8, rect.top - height - 6);
    this.el.style.setProperty("left", `${left}px`);
    this.el.style.setProperty("top", `${top}px`);
  }

  move(by) {
    if (!this.items.length) return;
    this.active = (this.active + by + this.items.length) % this.items.length;
    for (const option of this.el.querySelectorAll("[role=option]")) {
      option.setAttribute("aria-selected", String(option.id === `${this.listId}-${this.active}`));
    }
    this.view.editor.setAttribute("aria-activedescendant", `${this.listId}-${this.active}`);
    this.el.querySelector(`#${CSS.escape(`${this.listId}-${this.active}`)}`)?.scrollIntoView({ block: "nearest" });
  }

  // --- keys, while the list is open ---

  onKey(event) {
    if (!this.open || event.isComposing) return false;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      this.move(event.key === "ArrowDown" ? 1 : -1);
      return true;
    }
    if ((event.key === "Enter" || event.key === "Tab") && !event.shiftKey && !event.ctrlKey && !event.altKey && !event.metaKey && this.items.length) {
      event.preventDefault();
      this.choose(this.active);
      return true;
    }
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();  // closes the list, and nothing else
      this.close();
      this.view.say("Link list closed.");
      return true;
    }
    return false;
  }

  choose(i) {
    const item = this.items[i];
    if (!item) return;
    const { editor } = this.view;
    const from = this.start;
    const to = this.caret;
    const text = this.links.resolver.linkTo({ kind: item.kind, id: item.id, label: item.label }, item.via || "");
    this.close();
    editor.focus({ preventScroll: true });
    select(editor, from, to);
    insertText(text);  // one undoable edit
    this.view.say(`Linked to ${item.name}.`);
  }

  close() {
    if (!this.open) return;
    this.start = -1;
    this.items = [];
    this.el.hidden = true;
    this.el.replaceChildren();
    this.view.editor.removeAttribute("aria-activedescendant");
    this.view.editor.removeAttribute("aria-controls");
  }

  destroy() {
    this.close();
    this.el.remove();
  }
}
