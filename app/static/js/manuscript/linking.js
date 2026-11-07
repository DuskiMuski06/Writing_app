// A chapter's [[links]] (manuscript, M3): what they point at, opening them, and
// the "Links" list in the side panel.
//
// Links resolve (links.js) against the world's cards (titles and aliases, "Find
// mentions" on or off), this plan's chapters and the tags on cards. The resolver
// is rebuilt when any of those change, and the marks follow (linkmarks.js).
//
// The list groups the chapter's links by what they reach; problems first, said
// in words: "Missing target" (nothing has that name or id) and "Ambiguous"
// (several things do). An ambiguous link offers each candidate: choosing one
// points that link (one Ctrl+Z), or every link written the same way (asked first
// with the count, kept in history, one Undo: bulk.js), at it with a form that
// reaches only it. A row goes to the next use of its link in the text.
import { announce, h, icon, toneStyle, typeIcon, uid } from "../dom.js";
import { openMenu } from "../menu.js";
import { cardNames } from "../mentionmarks.js";
import { tagGroups } from "../tags.js";
import { nameKey } from "../tagrefs.js";
import { bulkEdit } from "./bulk.js";
import { linkMarks } from "./linkmarks.js";
import { LINK_SOURCE, LinkResolver, parseInner, parseLinks } from "./links.js";
import { insertText, readText, select, selectionOffsets } from "./text.js";

const REBUILD_DELAY = 300;  // ms after the world's documents change
const KIND_WORDS = { card: "Card", chapter: "Chapter", tag: "Tag" };
export const chapterLabel = (chapter, c) => (chapter.title ? `Chapter ${c + 1}: ${chapter.title}` : `Chapter ${c + 1}`);

// The link as written, without its shown text: how a reader would name it.
function written(link) {
  if (link.kind === "tag") return `#${link.name}`;
  const prefix = link.kind === "any" ? "" : `${link.kind}:`;
  return `${prefix}${link.id ? `@${link.id}` : link.name}`;
}

export class ChapterLinks {
  // view: the chapter's view ({ ctx, planId, chapterId, plan, editor, session, say, mode, setMode }).
  constructor(view) {
    this.view = view;
    this.resolver = new LinkResolver();
    this.signature = "";
    this.context = {
      resolve: (link) => this.resolver.resolve(link),
      tooltip: (link, found) => this.tooltip(link, found),
      spoken: (link, found) => this.spoken(link, found),
      open: (link, found, options) => this.open(link, found, options),
    };
    const headingId = uid("ms-links-");
    this.summary = h("p", { class: "ms-links-summary" });
    this.list = h("ul", { class: "ms-links-list" });
    this.el = h("section", { class: "ms-links", "aria-labelledby": headingId },
      h("h3", { class: "ms-side-title", id: headingId }, "Links"), this.summary, this.list);
    this.onDocuments = () => {
      clearTimeout(this.rebuildTimer);
      this.rebuildTimer = setTimeout(() => this.rebuild(), REBUILD_DELAY);
    };
    view.ctx.store.addEventListener("documents", this.onDocuments);
  }

  get store() {
    return this.view.ctx.store;
  }

  get chapters() {
    return this.view.plan?.data?.chapters || [];
  }

  // --- what links point at ---

  rebuild() {
    const cards = [...this.store.documents.values()].filter((doc) => doc.kind === "card")
      .map((doc) => ({ id: doc.id, title: doc.title, aliases: doc.aliases || [] }));
    const chapters = this.chapters.map((chapter) => ({ id: chapter.id, title: chapter.title || "" }));
    const tags = tagGroups(this.store).flatMap((group) => [group.tag, ...group.spellings.map((s) => s.tag)]);
    const signature = JSON.stringify([cards, chapters, tags]);
    if (signature === this.signature) return;
    this.signature = signature;
    this.resolver = new LinkResolver({ cards, chapters, tags });
    linkMarks.refresh();
    if (this.lastText !== undefined) this.render(this.lastText);
  }

  cardName(id) {
    return this.store.getDoc("card", id)?.title || "a card";
  }

  chapterName(id) {
    const c = this.chapters.findIndex((chapter) => chapter.id === id);
    return c < 0 ? "a chapter" : chapterLabel(this.chapters[c], c);
  }

  // The name an id form reads as (Reading mode); "" when nothing has that id.
  labelOf(kind, id) {
    if (kind === "card") return this.store.getDoc("card", id)?.title || "";
    if (kind === "chapter") return this.chapters.some((chapter) => chapter.id === id) ? this.chapterName(id) : "";
    return "";
  }

  targetName(target) {
    if (target.kind === "card") return this.cardName(target.id);
    if (target.kind === "chapter") return this.chapterName(target.id);
    return `#${target.id}`;
  }

  // The target with what it is: "Varn (Place)", "Chapter 2: The Crossing (Chapter)".
  targetLabel(target) {
    if (target.kind === "card") {
      const doc = this.store.getDoc("card", target.id);
      return `${this.cardName(target.id)} (${this.store.cardType(doc?.type)?.name || "Card"})`;
    }
    return `${this.targetName(target)} (${KIND_WORDS[target.kind]})`;
  }

  // Why a link reaches nothing, in words.
  missingReason(link) {
    if (link.kind === "tag") return `No card has the tag #${link.name}.`;
    if (link.id) return link.kind === "card" ? "No card has this id any more." : "No chapter of this plan has this id.";
    if (link.kind === "card") return `No card is named “${link.name}”.`;
    if (link.kind === "chapter") return `No chapter of this plan is named “${link.name}”.`;
    return `No card, and no chapter of this plan, is named “${link.name}”.`;
  }

  // --- the tooltip and what's read out ---

  tooltip(link, found) {
    if (found.state === "missing") {
      return [h("div", { class: "ms-link-tip" }, h("strong", {}, "Missing target"), h("p", {}, this.missingReason(link)))];
    }
    if (found.state === "ambiguous") {
      return [h("div", { class: "ms-link-tip" }, h("strong", {}, "Ambiguous"),
        h("p", {}, `${found.targets.length} things are named “${link.name}”:`),
        h("ul", {}, found.targets.map((target) => h("li", {}, this.targetLabel(target)))),
        h("p", { class: "mp-hint" }, "Choose one in the side panel, under Links."))];
    }
    const [target] = found.targets;
    if (target.kind === "card") return cardNames.previewContents([target.id], [], { hint: true });
    const hint = target.kind === "tag"
      ? (linkMarks.clickOpens ? "Click to filter the sidebar by this tag" : "Ctrl+click to filter the sidebar by this tag")
      : (linkMarks.clickOpens ? "Click to open · Alt+click to place the cursor" : "Ctrl+click to open beside");
    const detail = target.kind === "tag"
      ? `${(tagGroups(this.store).find((group) => nameKey(group.tag) === nameKey(target.id))?.count || 0).toLocaleString()} cards`
      : null;
    return [h("div", { class: "mp-card" }, h("div", { class: "mp-text" },
      h("p", { class: "mp-type" }, icon(target.kind === "tag" ? "hash" : "pen", "icon small"), KIND_WORDS[target.kind]),
      h("strong", { class: "mp-title" }, this.targetName(target)),
      detail ? h("p", { class: "mp-aliases" }, detail) : null)),
    h("p", { class: "mp-hint" }, hint)];
  }

  spoken(link, found) {
    if (found.state === "missing") return `Missing target. ${this.missingReason(link)}`;
    if (found.state === "ambiguous") {
      return `Ambiguous: ${found.targets.map((target) => this.targetLabel(target)).join(", ")}. Choose one in the side panel, under Links.`;
    }
    const [target] = found.targets;
    return `Link to ${this.targetLabel(target)}. Ctrl+Enter opens it beside.`;
  }

  // --- opening ---

  open(link, found, { beside = false, x = 0, y = 0, keyboard = false } = {}) {
    if (found.state === "missing") {
      announce(`Missing target. ${this.missingReason(link)}`);
      return;
    }
    if (found.state === "ok") {
      this.openTarget(found.targets[0], { beside });
      return;
    }
    // Several things share the name: choose one from a menu at the link; the caret
    // comes back if nothing is chosen (as for a card name, mentionmarks.js).
    const selection = window.getSelection();
    const saved = selection?.rangeCount ? selection.getRangeAt(0).cloneRange() : null;
    const anchor = h("button", { type: "button", class: "mp-anchor", tabindex: "-1", "aria-label": "Open which one?" });
    anchor.style.setProperty("left", `${x}px`);
    anchor.style.setProperty("top", `${y}px`);
    document.body.append(anchor);
    let chose = false;
    const menu = openMenu(anchor, [
      { heading: "Open which one?" },
      ...found.targets.map((target) => ({
        label: this.targetName(target), hint: target.kind === "card" ? this.store.cardType(this.store.getDoc("card", target.id)?.type)?.name || "Card" : KIND_WORDS[target.kind],
        icon: this.targetIcon(target),
        onSelect: () => { chose = true; this.openTarget(target, { beside }); },
      })),
    ], { label: "Open which one?" });
    const observer = new MutationObserver(() => {
      if (menu.isConnected) return;
      observer.disconnect();
      anchor.remove();
      if (!chose && keyboard && this.view.editor.isConnected) {
        this.view.editor.focus({ preventScroll: true });
        if (saved) {
          selection.removeAllRanges();
          selection.addRange(saved);
        }
      }
    });
    observer.observe(document.body, { childList: true });
  }

  targetIcon(target) {
    if (target.kind === "card") {
      const type = this.store.cardType(this.store.getDoc("card", target.id)?.type);
      return h("span", { class: "tone-icon", style: toneStyle(type) }, typeIcon(type, "icon small"));
    }
    return icon(target.kind === "tag" ? "hash" : "pen", "icon small");
  }

  openTarget(target, { beside = false } = {}) {
    const { ctx } = this.view;
    if (target.kind === "card") {
      ctx.open("card", target.id, { beside, focus: true });
    } else if (target.kind === "chapter") {
      ctx.open("chapter", `${this.view.planId}~${target.id}`, { beside, focus: true, state: { title: this.chapterName(target.id) } });
    } else {
      (ctx.filterByTag || ctx.workspace?.ctx?.filterByTag)?.(target.id);
      announce(`The sidebar shows the cards tagged #${target.id}.`);
      return;
    }
    announce(`Opened ${this.targetName(target)}${beside ? " beside" : ""}.`);
  }

  // --- the list in the side panel ---

  // Which group a link belongs to: what it reaches, or what it says when that's a problem.
  groupKey(link, found) {
    return found.state === "ok"
      ? `ok:${found.targets[0].kind}:${found.targets[0].id}`
      : `${found.state}:${link.kind}:${nameKey(link.name)}:${link.id}`;
  }

  groups(text) {
    const groups = new Map();
    for (const link of parseLinks(text)) {
      const found = this.resolver.resolve(link);
      const key = this.groupKey(link, found);
      if (!groups.has(key)) groups.set(key, { key, link, found, count: 0 });
      groups.get(key).count += 1;
    }
    const rank = { missing: 0, ambiguous: 1, ok: 2 };
    return [...groups.values()].sort((a, b) => rank[a.found.state] - rank[b.found.state]
      || this.groupName(a).localeCompare(this.groupName(b)));
  }

  groupName(group) {
    return group.found.state === "ok" ? this.targetName(group.found.targets[0]) : `[[${written(group.link)}]]`;
  }

  // Redrawn only when the links changed (what they reach, or how many): typing
  // elsewhere in a chapter with a thousand links redraws nothing.
  render(text) {
    this.lastText = text;
    const groups = this.groups(text);
    const drawn = JSON.stringify(groups.map((g) => [g.key, g.count, this.groupName(g)]));
    if (drawn === this.drawn) return;
    this.drawn = drawn;
    const total = groups.reduce((sum, group) => sum + group.count, 0);
    const missing = groups.filter((g) => g.found.state === "missing").reduce((sum, g) => sum + g.count, 0);
    const ambiguous = groups.filter((g) => g.found.state === "ambiguous").reduce((sum, g) => sum + g.count, 0);
    this.summary.textContent = total
      ? [`${total.toLocaleString()} ${total === 1 ? "link" : "links"}`,
        missing ? `${missing.toLocaleString()} with a missing target` : "",
        ambiguous ? `${ambiguous.toLocaleString()} ambiguous` : ""].filter(Boolean).join(" · ")
      : "No links yet. Type [[ to link a card, a chapter or a tag.";
    this.list.replaceChildren(...groups.map((group) => this.row(group)));
  }

  row(group) {
    const { found, count } = group;
    const name = this.groupName(group);
    const state = found.state === "missing" ? "Missing target"
      : found.state === "ambiguous" ? "Ambiguous" : KIND_WORDS[found.targets[0].kind];
    const uses = `${count.toLocaleString()} ${count === 1 ? "use" : "uses"}`;
    const jump = h("button", {
      type: "button", class: "ms-link-jump", dataset: { state: found.state },
      "aria-label": `${state}: ${name}, ${uses}. Go to the next one in the text.`,
    }, h("span", { class: "ms-link-shape", "aria-hidden": "true" }), h("span", { class: "ms-link-name" }, name));
    jump.addEventListener("click", () => this.jump(group.key));
    const card = found.state === "ok" && found.targets[0]?.kind === "card" ? found.targets[0].id : null;
    const row = h("li", { class: "ms-link-row", dataset: { state: found.state, ...(card ? { card } : {}), jumps: "1" } },
      jump, h("span", { class: "ms-link-state" }, state), h("span", { class: "ms-link-count" }, uses));
    if (found.state === "ambiguous") {
      const choices = h("div", { class: "ms-link-choices", role: "group", "aria-label": `Point ${name} at` },
        h("span", { class: "ms-link-which" }, "Which one?"),
        found.targets.map((target) => {
          const button = h("button", { type: "button", class: "button ghost small" }, this.targetIcon(target), this.targetLabel(target));
          button.addEventListener("click", () => this.choose(group, target));
          return button;
        }));
      row.append(choices);
    }
    return row;
  }

  // Select the next use of this group's link after the caret (round to the first).
  jump(key) {
    const view = this.view;
    if (view.mode === "read") view.setMode("write", { quiet: true });
    const text = readText(view.editor);
    const uses = parseLinks(text).filter((link) => this.groupKey(link, this.resolver.resolve(link)) === key);
    if (!uses.length) return;
    // From the end of the selection: after a jump, that's the end of the link shown.
    const caret = view.editor.contains(document.activeElement) ? selectionOffsets(view.editor)?.to ?? -1 : -1;
    const next = uses.find((link) => link.start >= caret) || uses[0];
    view.editor.focus({ preventScroll: true });
    select(view.editor, next.start, next.end);
    const range = getSelection().rangeCount ? getSelection().getRangeAt(0) : null;
    (range?.startContainer.nodeType === Node.TEXT_NODE ? range.startContainer.parentElement : range?.startContainer)
      ?.scrollIntoView({ block: "center" });
    const n = uses.indexOf(next) + 1;
    view.say(`${n} of ${uses.length}: ${next.raw}`);
  }

  // A link pointed at one of its candidates: the shortest form that reaches only
  // it, keeping the link's shown text (or its name, so the sentence reads the same).
  retarget(link, target) {
    const base = this.resolver.linkTo({ ...target, label: this.targetName(target) }, link.name);
    const inner = base.slice(2, -2);
    const bar = inner.indexOf("|");
    const reach = bar < 0 ? inner : inner.slice(0, bar);
    const shown = link.shown || (reach.includes("@") ? link.name : "");
    return `[[${reach}${shown && shown !== reach ? `|${shown}` : ""}]]`;
  }

  async choose(group, target) {
    const view = this.view;
    const text = readText(view.editor);
    const uses = parseLinks(text).filter((link) => this.groupKey(link, this.resolver.resolve(link)) === group.key);
    if (!uses.length) return;
    const name = this.targetLabel(target);
    if (uses.length === 1) {
      const [use] = uses;
      if (view.mode === "read") view.setMode("write", { quiet: true });
      view.editor.focus({ preventScroll: true });
      select(view.editor, use.start, use.end);
      insertText(this.retarget(use, target));  // one Ctrl+Z
      view.say(`The link now points at ${name}.`);
      return;
    }
    await bulkEdit(view, {
      title: "Point these links?",
      message: `Point all ${uses.length.toLocaleString()} links written ${this.groupName(group)} at ${name}?`,
      confirmLabel: "Point them",
      note: `Before pointing ${this.groupName(group)} at ${this.targetName(target)}`,
      transform: (current) => current.replace(new RegExp(LINK_SOURCE, "g"), (raw, inner) => {
        const link = parseInner(inner);
        return link && this.groupKey(link, this.resolver.resolve(link)) === group.key ? this.retarget(link, target) : raw;
      }),
      done: `${uses.length.toLocaleString()} links now point at ${name}.`,
    });
  }

  destroy() {
    clearTimeout(this.rebuildTimer);
    this.store.removeEventListener("documents", this.onDocuments);
  }
}
