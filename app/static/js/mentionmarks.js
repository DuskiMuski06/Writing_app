// Card names marked in what the user writes (F5): a source of the shared mark
// engine (marks.js), beside dictionary words. Display only.
//
// Names are the titles and aliases of cards that have "Find mentions" on, matched
// as app/mentions.py matches them for "Mentioned in": whole words, ignoring case,
// the longest first, at least MIN_LENGTH characters. They come from the card
// summaries the store already holds, so a rename or a new alias is marked at once.
// A card's own names aren't marked in its own text (watch(el, { card })).
// In a chapter's text (watch(el, { exactCase: true })) a name is marked only as
// spelled on its card, capitals and accents included: prose is full of common
// words, and proper names are capitalised (the user's choice in the manuscript's
// M0, option (b); every sentence start still matches).
//
// Hover (or Ctrl+. inside a name) shows a preview: the type, title, aliases, the
// start of the first section and the card's picture. Several cards with that name
// are all shown. The section text comes from the card's editing session or the
// store's cache, whichever the card pane shows, so a preview is never older than
// the pane; a card that isn't loaded is fetched once (store.loadCard). Ctrl/Cmd+Enter
// inside a name, or Ctrl/Cmd+click on it, opens the card beside (a menu when the
// name belongs to several). A switch in the world menu turns the marks off.
//
// P3: section headings, one-line text properties and custom property values are
// marked too (watch(el, { shortField: true })), with names only and no dictionary
// words. A plain click there edits; Ctrl/Cmd+click and Ctrl/Cmd+Enter open the card.
//
// F7: a plain click on a name opens the card in place, as the sidebar does (the
// engine decides what counts as a click, marks.js). A second switch in the world
// menu turns that off; then a click just places the caret, as before.
import { firstText } from "./cardtext.js";
import { announce, h, icon, toneStyle, typeIcon } from "./dom.js";
import { engine, keyOf, MarkSource, wordPattern } from "./marks.js";
import { openMenu } from "./menu.js";
import { spokenEntry, wordEntry } from "./detect.js";

const MIN_LENGTH = 3;        // as app/mentions.py
const REBUILD_DELAY = 300;   // ms after the summaries change
const PREVIEW_CHARS = 220;   // of the first section
const CHIP_DELAY = 350;      // ms, as for marks
const HINT_CLICK = "Click to open · Alt+click to place the cursor";
const HINT_CTRL = "Ctrl+click to open beside";

class CardNames extends MarkSource {
  constructor() {
    super("mention", "name");
    this.names = new Map();  // name key -> [card ids]
    this.exact = new Map();  // name as spelled (NFC) -> [card ids]
    this.signature = null;
    this.enabled = true;
    this.clickOpens = true;  // a plain click opens the card (F7)
  }

  start(store) {
    this.store = store;
    store.addEventListener("documents", () => {
      clearTimeout(this.rebuildTimer);
      this.rebuildTimer = setTimeout(() => this.build(), REBUILD_DELAY);
    });
    // A card's text or picture changed while its preview is open: show the new one.
    store.addEventListener("card", (event) => {
      const showing = this.showing;
      if (showing?.ids.includes(event.detail.id)) this.refreshPreview();
    });
    this.build();
  }

  setEnabled(on) {
    this.enabled = on;
    this.signature = null;
    if (this.store) this.build();
  }

  setClickOpens(on) {
    this.clickOpens = on;
    engine.setHand(null);
  }

  build() {
    const names = new Map();
    const exact = new Map();
    const add = (map, key, id) => {
      if (!map.has(key)) map.set(key, []);
      if (!map.get(key).includes(id)) map.get(key).push(id);
    };
    if (this.enabled) {
      for (const doc of this.store.documents.values()) {
        if (doc.kind !== "card" || doc.track_mentions === false) continue;
        for (const name of [doc.title, ...(doc.aliases || [])]) {
          const spelled = String(name || "").trim().normalize("NFC");
          const key = keyOf(spelled);
          if ([...key].length < MIN_LENGTH) continue;
          add(names, key, doc.id);
          add(exact, spelled, doc.id);
        }
      }
    }
    // The spellings too: a name whose capitals change is marked differently in chapters.
    const signature = JSON.stringify([...exact].sort((a, b) => (a[0] < b[0] ? -1 : 1)));
    if (signature === this.signature) return;  // names unchanged: nothing to re-mark
    this.signature = signature;
    this.names = names;
    this.exact = exact;
    const keys = [...names.keys()];
    this.longest = Math.max(0, ...keys.map((k) => k.length));
    this.pattern = engine.supported ? wordPattern(keys) : null;
    // Chapters match as spelled, with their own pattern: one ignoring case would take
    // "Varn city" whole (no card) where "Varn" is a card's name.
    this.exactPattern = engine.supported ? wordPattern([...exact.keys()], { ignoreCase: false }) : null;
    if (engine.supported) engine.rescan(this);
  }

  editorState({ card = "", exactCase = false, shortField = false } = {}) {
    return { card, exactCase, shortField };
  }

  scanContext(editor) {
    return { self: editor.card, exactCase: editor.exactCase, shortField: editor.shortField };
  }

  patternFor(editor) {
    return editor.exactCase ? this.exactPattern : this.pattern;
  }

  mark(node, match, { self, exactCase, shortField }) {
    const found = exactCase ? this.exact.get(match[0]) : this.names.get(keyOf(match[0]));
    const ids = (found || []).filter((id) => id !== self);
    if (!ids.length) return null;
    const range = new Range();
    range.setStart(node, match.index);
    range.setEnd(node, match.index + match[0].length);
    return { range, cards: ids, shortField };
  }

  // --- the preview ---

  render(mark, hidden = []) {
    this.showing = { ids: mark.cards, hidden, mark };
    return this.previewContents(mark.cards, hidden, { hint: true, clickEdits: mark.shortField });
  }

  // `hint`: how the name opens, for a name in the text (not a tag chip's button).
  previewContents(ids, hidden = [], { hint = false, clickEdits = false } = {}) {
    const out = ids.map((id) => this.cardPreview(id)).filter(Boolean);
    // Dictionary words this name hides (overlap.js): "Also in Testlang: …".
    for (const { mark } of hidden) {
      for (const entry of mark.entries || []) {
        out.push(h("div", { class: "mp-also" }, h("p", { class: "mp-also-head" }, `Also in ${entry.language.title}:`),
          wordEntry(entry, this.store.worldId)));
      }
    }
    if (hint && out.length) out.push(h("p", { class: "mp-hint" }, this.clickOpens && !clickEdits ? HINT_CLICK : HINT_CTRL));
    return out;
  }

  // The newest copy of a card's text this window has: its editing session (with
  // unsaved edits, as the pane shows it), else the store's cache, else nothing yet
  // (fetched once, then the preview redraws).
  cardText(id) {
    const card = this.store.sessions.get(id)?.card || this.store.cachedCard(id);
    if (!card && !this.loading?.has(id)) {
      this.loading ??= new Set();
      this.loading.add(id);
      this.store.loadCard(id).then(() => this.refreshPreview()).catch(() => {}).finally(() => this.loading.delete(id));
    }
    return card;
  }

  cardPreview(id) {
    const doc = this.store.getDoc("card", id);
    if (!doc) return null;
    const type = this.store.cardType(doc.type);
    const card = this.cardText(id);
    const first = card ? firstText(card) : null;
    let excerpt = first ? first.text.trim().replace(/\s+/g, " ") : "";
    if (excerpt.length > PREVIEW_CHARS) excerpt = `${excerpt.slice(0, PREVIEW_CHARS).replace(/\s+\S*$/, "")}…`;
    return h("div", { class: "mp-card", style: toneStyle(type) },
      doc.thumb ? h("img", { class: "mp-thumb", src: doc.thumb, alt: "", width: 48, height: 60, decoding: "async" }) : null,
      h("div", { class: "mp-text" },
        h("p", { class: "mp-type" }, typeIcon(type, "icon small"), type?.name || "Card",
          doc.visible === false ? h("span", { class: "mp-hidden" }, icon("eye-off", "icon small"), "Hidden from readers") : null),
        h("strong", { class: "mp-title" }, doc.title),
        doc.aliases?.length ? h("p", { class: "mp-aliases" }, `Also called ${doc.aliases.join(", ")}`) : null,
        card ? (excerpt ? h("p", { class: "mp-excerpt" }, first.title ? h("span", { class: "mp-where" }, `${first.title}: `) : null, excerpt) : null)
          : h("p", { class: "mp-excerpt mp-loading" }, "Loading…")));
  }

  refreshPreview() {
    const showing = this.showing;
    if (!showing || engine.tip?.hidden) return;
    engine.tip.replaceChildren(...this.previewContents(showing.ids, showing.hidden, { hint: Boolean(showing.mark) }));
  }

  spoken(mark, hidden = []) {
    const parts = mark.cards.map((id) => {
      const doc = this.store.getDoc("card", id);
      if (!doc) return "";
      const type = this.store.cardType(doc.type)?.name || "card";
      const card = this.cardText(id);
      const first = card ? firstText(card) : null;
      const excerpt = first ? first.text.trim().replace(/\s+/g, " ").slice(0, PREVIEW_CHARS) : "";
      return [`${doc.title}, ${type}`, doc.aliases?.length ? `also called ${doc.aliases.join(", ")}` : "", excerpt]
        .filter(Boolean).join(": ");
    }).filter(Boolean);
    const words = hidden.flatMap(({ mark: m }) => (m.entries || []).map((entry) => `Also in ${entry.language.title}: ${spokenEntry(entry)}`));
    return [...parts, ...words].join(". ") + (mark.cards.length ? ". Ctrl+Enter opens it beside." : "");
  }

  // --- opening ---

  open(mark, { beside = true, x = 0, y = 0, keyboard = false } = {}) {
    const ctx = engine.ctx;
    if (!ctx) return;
    const ids = mark.cards.filter((id) => this.store.getDoc("card", id));
    // The same open as the sidebar's (workspace.open): a card already open is
    // brought forward, not opened twice.
    const go = (id) => {
      ctx.open("card", id, { beside, focus: true });
      announce(`Opened ${this.store.getDoc("card", id)?.title || "the card"}${beside ? " beside" : ""}.`);
    };
    if (ids.length === 1) {
      go(ids[0]);
      return;
    }
    if (!ids.length) return;
    // Several cards share the name: choose one from a menu at the name. The menu
    // needs a button to return focus to; afterwards the caret goes back.
    const selection = window.getSelection();
    const saved = selection?.rangeCount ? selection.getRangeAt(0).cloneRange() : null;
    const editor = document.activeElement;
    const anchor = h("button", { type: "button", class: "mp-anchor", tabindex: "-1", "aria-label": "Cards with this name" });
    anchor.style.setProperty("left", `${x}px`);
    anchor.style.setProperty("top", `${y}px`);
    document.body.append(anchor);
    let chose = false;
    const menu = openMenu(anchor, [
      { heading: "Open which card?" },
      ...ids.map((id) => {
        const doc = this.store.getDoc("card", id);
        const type = this.store.cardType(doc.type);
        return { label: doc.title, hint: type?.name || "Card",
          icon: h("span", { class: "tone-icon", style: toneStyle(type) }, typeIcon(type, "icon small")),
          onSelect: () => { chose = true; go(id); } };
      }),
    ], { label: "Open which card?" });
    // When the menu goes, remove the anchor; unless a card opened, put the caret back.
    const observer = new MutationObserver(() => {
      if (menu.isConnected) return;
      observer.disconnect();
      anchor.remove();
      if (!chose && keyboard && editor?.isConnected) {
        editor.focus({ preventScroll: true });
        if (saved) {
          selection.removeAllRanges();
          selection.addRange(saved);
        }
      }
    });
    observer.observe(document.body, { childList: true });
  }

  // --- the same preview for a tag chip's card button (F4) ---

  attach(button, ids) {
    const show = () => {
      clearTimeout(this.chipTimer);
      this.chipTimer = setTimeout(() => {
        if (!button.isConnected) return;
        this.showing = { ids, hidden: [] };
        engine.showTip(this.previewContents(ids), button.getBoundingClientRect(), "chip");
      }, CHIP_DELAY);
    };
    const hide = () => {
      clearTimeout(this.chipTimer);
      if (engine.tipSource === "chip") engine.hide();
    };
    button.addEventListener("pointerenter", show);
    button.addEventListener("pointerleave", hide);
    button.addEventListener("focus", () => { if (button.matches(":focus-visible")) show(); });
    button.addEventListener("blur", hide);
    button.addEventListener("click", hide);
  }
}

export const cardNames = new CardNames();
engine.add(cardNames);
