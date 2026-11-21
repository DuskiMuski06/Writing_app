// The card document: a full card view inside a pane, edited in place.
//
// The view owns no card data. It reads `session.card` (server copy + unsaved
// edits) and reports edits with session.edit(); the session autosaves. Every
// part is built once and updated in place, so re-rendering never moves the caret
// or focus of whatever the user is working in.
import { api, urls } from "../api.js";
import { chipEditor } from "../chips.js";
import { adoptTag, cleanTag, MAX_TAG, suggestTags, tagKey } from "../tags.js";
import { cardSuggestions, tagCardButton } from "../tagcards.js";
import { resolverFor, TagResolver } from "../tagrefs.js";
import { confirmDialog, dialogShell } from "../dialogs.js";
import { announce, emphasised, h, icon, iconButton, setTone, typeIcon, toneStyle, uid } from "../dom.js";
import { focusEnd, focusStart, makeEditable, selectAll, setText } from "../editable.js";
import { openMenu } from "../menu.js";
import { registerContextMenu } from "../contextmenu.js";
import { moveToFolderMenu } from "../folders.js";
import { exportItem, printItem } from "../export.js";
import { openHistory } from "../history.js";
import { restoreFromTrash } from "../trash.js";
import { offerUndo } from "../undo.js";
import { PropertiesEditor } from "../properties.js";
import { Gallery, IMAGE_TYPES } from "../gallery.js";
import { DEFAULT_RELATION, reading, readingChoices, resolve } from "../relations.js";
import { watch as detectWords } from "../detect.js";
import { renderStatus } from "../status.js";
import { registerKind } from "./index.js";
import { showRelations } from "./relations.js";
import { AppearsIn } from "../plan/appears.js";
import { offerLinkUpdate } from "../manuscript/relink.js";
import { blocks as bodyBlocks } from "../cardtext.js";
import { WrittenIn } from "../manuscript/written.js";

// Same shape the server generates: 10 lowercase hex characters.
const newId = () => crypto.randomUUID().replace(/-/g, "").slice(0, 10);

// A row holding one new, empty text block (the body's unit until the block
// editor: card schema 3, PROGRESS.md section 22).
export function newTextRow() {
  return { id: newId(), widths: [1], blocks: [{ id: newId(), kind: "text", title: "", show_title: true, title_size: 2, collapsed: false, data: { body: "" } }] };
}

const RENAME_SETTLE = 1200;  // ms after a saved title or alias change before offering to update tags

function cardRef(ctx, cardId) {
  const doc = ctx.store.getDoc("card", cardId);
  if (!doc) return h("span", { class: "ref missing" }, "Missing card");
  const type = ctx.store.cardType(doc.type);
  const button = h("button", { type: "button", class: "ref", style: toneStyle(type),
    title: "Open (Ctrl-click to open beside)", dataset: { card: cardId, opens: "here" } }, typeIcon(type, "icon small"), doc.title);
  button.addEventListener("click", (event) =>
    ctx.open("card", cardId, { beside: event.ctrlKey || event.metaKey }));
  return button;
}

// A type's icon in its palette tone, for menus that list card types.
const toneIcon = (type) => h("span", { class: "tone-icon", style: toneStyle(type) }, typeIcon(type));

// --- the hero image: click to replace or remove, drop a file to upload ---

class HeroImage {
  openMenu(options = {}) {
    openMenu(this.button, [
      { label: "Replace image…", icon: "image", onSelect: () => this.input.click() },
      { label: "Remove image", icon: "trash", onSelect: () => this.remove() },
    ], { label: "Image", ...options });
  }

  constructor(view) {
    this.view = view;
    this.input = h("input", { type: "file", accept: IMAGE_TYPES, hidden: true, tabindex: "-1" });
    this.button = h("button", { type: "button", class: "card-image" });
    this.root = h("div", { class: "card-image-slot" }, this.button, this.input);

    this.button.addEventListener("click", () => {
      if (this.hero) this.openMenu();
      else this.input.click();
    });
    // Right-click: an image has its own menu; an empty slot is the card's.
    registerContextMenu(this.root, () => (this.hero
      ? { target: this.button, focus: this.button, open: (options) => this.openMenu(options) }
      : null));
    this.input.addEventListener("change", () => {
      const [file] = this.input.files;
      this.input.value = "";
      if (file) this.upload(file);
    });
    const hasFiles = (event) => [...(event.dataTransfer?.types || [])].includes("Files");
    this.button.addEventListener("dragover", (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      this.root.classList.add("is-dropping");
    });
    this.button.addEventListener("dragleave", () => this.root.classList.remove("is-dropping"));
    this.button.addEventListener("drop", (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      this.root.classList.remove("is-dropping");
      const file = event.dataTransfer.files[0];
      if (file) this.upload(file);
    });
  }

  get cardUrl() {
    return urls.card(this.view.ctx.store.worldId, this.view.id);
  }

  update(card, type) {
    const hero = card.images?.find((image) => image.id === card.hero_image) || null;
    const key = `${hero?.id || ""}|${type?.id || ""}`;
    this.hero = hero;
    if (this.key === key) return;
    this.key = key;
    this.button.classList.toggle("is-empty", !hero);
    this.button.setAttribute("aria-label", hero ? "Image options" : "Add an image");
    this.button.setAttribute("aria-haspopup", hero ? "menu" : "false");
    this.button.setAttribute("aria-expanded", "false");
    this.button.title = hero ? "Replace or remove the image (or drop a file here)" : "Add an image (or drop a file here)";
    this.button.replaceChildren(hero
      ? h("img", { src: urls.image(this.view.ctx.store.worldId, card.id, hero.id), alt: hero.caption || card.title,
          width: hero.width || null, height: hero.height || null, decoding: "async" })
      : h("span", { class: "card-image-empty" }, typeIcon(type, "icon card-image-glyph"),
          h("span", { class: "card-image-hint" }, icon("image", "icon small"), "Add image")));
  }

  async upload(file) {
    const { ctx } = this.view;
    this.root.classList.add("is-uploading");
    this.button.setAttribute("aria-busy", "true");
    const form = new FormData();
    form.append("file", file);
    form.append("as_hero", "true");
    try {
      await api.post(`${this.cardUrl}/images`, form);
      await ctx.store.refreshCard(this.view.id);
      await ctx.store.refreshDocuments();  // sidebar thumbnail
      announce("Image updated.");
    } catch (error) {
      ctx.notify(`Couldn't use that image. ${error.message}`);
    } finally {
      this.root.classList.remove("is-uploading");
      this.button.removeAttribute("aria-busy");
    }
  }

  async remove() {
    const { ctx } = this.view;
    const previous = this.hero?.id;
    try {
      ctx.store.setCard(await api.put(`${this.cardUrl}/hero`, { image_id: "" }), "server");
      await ctx.store.refreshDocuments();
      this.button.focus();
      ctx.notify("Image removed. It stays attached to the card.", {
        action: "Undo",
        run: async () => {
          ctx.store.setCard(await api.put(`${this.cardUrl}/hero`, { image_id: previous }), "server");
          await ctx.store.refreshDocuments();
        },
      });
    } catch (error) {
      ctx.notify(`Couldn't remove the image. ${error.message}`);
    }
  }
}

// --- links to other cards, and the cards that point here ---

// The relation part of a footer row. With no reverse reading, the far card's
// relation shows with an arrow: "← sworn to  Ada" reads "Ada is sworn to this".
function relationLabel({ text, arrow }) {
  if (arrow !== "back") return h("span", { class: "relation" }, text);
  return h("span", { class: "relation" },
    h("span", { "aria-hidden": "true" }, "← "), text, h("span", { class: "visually-hidden" }, " this card, from"));
}

const firstError = (error) => (error.detail?.errors ? Object.values(error.detail.errors)[0] : error.message);

class LinksFooter {
  constructor(view) {
    this.view = view;
    this.list = h("ul", { class: "link-list" });
    this.backList = h("ul", { class: "link-list" });
    this.back = h("section", { class: "backlinks" }, h("h3", {}, "Referenced by"), this.backList);
    this.timelineList = h("ul", { class: "link-list" });
    this.timelines = h("section", { class: "backlinks" }, h("h3", {}, "On timelines"), this.timelineList);
    this.mapList = h("ul", { class: "link-list" });
    this.maps = h("section", { class: "backlinks" }, h("h3", {}, "On maps"), this.mapList);
    this.maps.hidden = true;

    const listId = `${view.uid}-relations`;
    const previewId = `${view.uid}-link-preview`;
    this.relation = h("input", { type: "text", class: "link-input", list: listId, maxlength: 60,
      placeholder: "related to", "aria-label": "Relation", "aria-describedby": previewId, autocomplete: "off" });
    this.choices = h("datalist", { id: listId });
    this.target = h("select", { class: "link-input", "aria-label": "Card to link to", required: true });
    this.preview = h("p", { class: "link-preview", id: previewId, "aria-live": "polite" });
    this.saveType = h("input", { type: "checkbox" });
    this.saveTypeLabel = h("span", {});
    this.saveTypeRow = h("label", { class: "link-save-type", hidden: true }, this.saveType, this.saveTypeLabel);
    const submit = h("button", { type: "submit", class: "button primary small" }, "Add link");
    const cancel = h("button", { type: "button", class: "button ghost small" }, "Cancel");
    this.form = h("form", { class: "link-form", hidden: true },
      h("div", { class: "link-form-row" }, this.relation, this.choices, this.target, submit, cancel),
      this.preview, this.saveTypeRow);
    this.addButton = h("button", { type: "button", class: "button ghost add-link" }, icon("plus", "icon small"), "Add link");

    this.addButton.addEventListener("click", () => this.openForm());
    cancel.addEventListener("click", () => this.closeForm());
    this.relation.addEventListener("input", () => this.renderPreview());
    this.target.addEventListener("change", () => this.renderPreview());
    this.form.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        this.closeForm();
      }
    });
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      this.add();
    });

    const show = h("button", { type: "button", class: "button ghost small show-relations" }, icon("tree", "icon small"), "Show relations");
    show.addEventListener("click", () => showRelations(view.ctx, view.id));
    this.root = h("footer", { class: "card-links" },
      h("section", { class: "links" }, h("div", { class: "links-head" }, h("h3", {}, "Links"), show), this.list, this.form, this.addButton),
      this.back, this.timelines, this.maps);
  }

  get types() {
    return this.view.ctx.store.world?.relation_types || [];
  }

  title(id) {
    return this.view.ctx.store.getDoc("card", id)?.title || "";
  }

  openForm() {
    const { store } = this.view.ctx;
    const docs = [...store.documents.values()]
      .filter((doc) => doc.kind === "card" && doc.id !== this.view.id)
      .sort((a, b) => a.title.localeCompare(b.title));
    this.target.replaceChildren(h("option", { value: "" }, "Choose a card…"), ...docs.map((doc) => h("option", { value: doc.id }, doc.title)));
    this.choices.replaceChildren(...readingChoices(this.types).map((choice) => h("option", { value: choice.text })));
    this.relation.value = "";
    this.saveType.checked = false;
    this.renderPreview();
    this.form.hidden = false;
    this.addButton.hidden = true;
    this.relation.focus();
  }

  closeForm() {
    this.form.hidden = true;
    this.addButton.hidden = false;
    this.addButton.focus();
  }

  // "Varn → contains → Kalud", read from this card, as the link will mean it.
  previewText() {
    const typed = this.relation.value.trim() || DEFAULT_RELATION;
    const { text } = reading(this.types, typed, "holder");
    const { type } = resolve(this.types, typed);
    const join = type.symmetric ? " — " : " → ";
    return `${this.view.card?.title || "This card"}${join}${text}${join}${this.title(this.target.value) || "…"}`;
  }

  renderPreview() {
    this.preview.textContent = this.previewText();
    const typed = this.relation.value.trim();
    const unknown = Boolean(typed) && !resolve(this.types, typed).known;
    this.saveTypeRow.hidden = !unknown;
    if (unknown) this.saveTypeLabel.textContent = `Also save “${typed}” as a relation type`;
  }

  async add() {
    const { ctx } = this.view;
    if (!this.target.value) {
      this.target.focus();
      return;
    }
    const targetId = this.target.value;
    const typed = this.relation.value.trim();
    const preview = this.previewText();
    try {
      if (typed && !this.saveTypeRow.hidden && this.saveType.checked) {
        await api.put(`${urls.world(ctx.store.worldId)}/relation-types`, [...this.types, { label: typed }]);
        await ctx.store.refreshWorld();
      }
    } catch (error) {
      ctx.notify(`Couldn't save the relation type. ${firstError(error)}`);
      return;
    }
    try {
      const before = ctx.store.cachedCard(this.view.id)?.links.length ?? this.view.card.links.length;
      const card = await api.post(`${urls.card(ctx.store.worldId, this.view.id)}/links`,
        { target_card_id: targetId, relation: typed });
      ctx.store.setCard(card, "server");
      if (card.links.length === before) {
        // Nothing stored: one of the two cards already says this, maybe from the other end.
        ctx.notify(`Already linked: ${preview}.`);
        this.relation.focus();
        return;
      }
      this.closeForm();
      announce(`Link added: ${preview}.`);
      if (ctx.store.cards.has(targetId)) ctx.store.refreshCard(targetId);  // its "Referenced by"
    } catch (error) {
      ctx.notify(`Couldn't add the link. ${firstError(error)}`);
    }
  }

  async remove(link) {
    const { ctx } = this.view;
    try {
      const card = await api.delete(`${urls.card(ctx.store.worldId, this.view.id)}/links`, link);
      ctx.store.setCard(card, "server");
      this.addButton.focus();
      announce("Link removed.");
      if (ctx.store.cards.has(link.target_card_id)) ctx.store.refreshCard(link.target_card_id);
    } catch (error) {
      ctx.notify(`Couldn't remove the link. ${error.message}`);
    }
  }

  update(card, backlinks = [], timelines = [], maps = []) {
    const { ctx } = this.view;
    const types = this.types;
    const signature = JSON.stringify([card.links, backlinks, timelines, maps, maps.map((m) => ctx.store.getDoc("map", m.map_id)?.title), types, card.links.map((l) => this.title(l.target_card_id)),
      backlinks.map((l) => this.title(l.card_id))]);
    if (signature === this.signature) return;
    this.signature = signature;
    // Don't pull a focused remove button out from under the keyboard.
    if (this.list.contains(document.activeElement)) this.addButton.focus();

    this.list.replaceChildren(...card.links.map((link) => {
      const read = reading(types, link.relation, "holder");
      const remove = iconButton("x", `Remove link ${read.text} ${this.title(link.target_card_id) || "missing card"}`,
        { class: "icon-button link-remove" });
      remove.addEventListener("click", () => this.remove(link));
      return h("li", {}, relationLabel(read), cardRef(ctx, link.target_card_id), remove);
    }));
    this.back.hidden = !backlinks.length;
    this.backList.replaceChildren(...backlinks.map((link) =>
      h("li", {}, relationLabel(reading(types, link.relation, "other", link.origin)), cardRef(ctx, link.card_id))));
    // Timeline entries about this card: "History of Kalud · Founding of Varn".
    this.timelines.hidden = !timelines.length;
    this.timelineList.replaceChildren(...timelines.map((item) => {
      const open = h("button", { type: "button", class: "ref", title: "Open the timeline", dataset: { doc: `timeline:${item.doc_id}`, opens: "beside" } },
        icon("timeline", "icon small"), ctx.store.getDoc("timeline", item.doc_id)?.title || item.doc_title);
      open.addEventListener("click", (event) => ctx.open("timeline", item.doc_id, { beside: !(event.ctrlKey || event.metaKey) }));
      // An entry placed at this card (S4) says so; one about it reads as before.
      return h("li", {}, open, h("span", { class: "relation" }, item.role === "place" ? `${item.title} · happens here` : item.title));
    }));
    // Places on maps linked to this card: "Atlas · Pin · Varn". Opens the map at the item.
    const KIND_WORDS = { pin: "Pin", region: "Region", path: "Path" };
    this.maps.hidden = !maps.length;
    this.mapList.replaceChildren(...maps.map((item) => {
      const open = h("button", { type: "button", class: "ref", title: "Open the map at this place", dataset: { doc: `map:${item.map_id}`, opens: "beside" } },
        icon("map", "icon small"), ctx.store.getDoc("map", item.map_id)?.title || item.map_title);
      open.addEventListener("click", (event) => ctx.open("map", item.map_id, { beside: !(event.ctrlKey || event.metaKey),
        focus: { x: item.x, y: item.y, item: item.item_id, layer: item.layer_id } }));
      const word = KIND_WORDS[item.kind] || "Place";
      return h("li", {}, open, h("span", { class: "relation" }, item.name ? `${word} · ${item.name}` : word));
    }));
    if (!this.form.hidden) this.renderPreview();
  }
}

// --- where this card is mentioned: tags that name it, and text that does ---

const FIRST_SOURCES = 10;    // sources listed before "Show all"
const SNIPPETS_SHOWN = 3;    // snippets per source; the rest are counted
const MENTIONS_DELAY = 500;  // ms after a change anywhere before asking again
const MENTION_EVENTS = ["card", "cards", "card-removed", "documents-refreshed", "word", "word-removed", "lexicon", "document", "world"];
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

// Fetched after the card is on screen (GET /cards/{id}/mentions), so opening a
// card never waits for it, and again a moment after anything that could change
// it. Read-only: it never touches anyone's text.
class MentionsSection {
  constructor(view) {
    this.view = view;
    this.data = null;
    this.seq = 0;
    this.timer = null;
    this.showAll = { tagged: false, text: false };
    const headId = `${view.uid}-mentions`;
    this.heading = h("h3", { id: headId }, "Mentioned in");
    this.toggle = h("button", { type: "button", role: "switch", class: "switch mt-switch", "aria-checked": "true" },
      h("span", { class: "switch-track", "aria-hidden": "true" }, h("span", { class: "switch-knob" })),
      h("span", {}, "Find mentions of this card"));
    this.toggle.addEventListener("click", () => {
      const on = this.view.card.track_mentions === false;
      this.view.session.edit("track_mentions", on, this.view, { immediate: true });
      announce(on ? "Mentions of this card will be found." : "Mentions of this card won't be looked for.");
      this.schedule(900);  // after the save
    });
    this.status = h("p", { class: "mt-note" });
    this.tagged = h("section", { class: "mt-block", hidden: true });
    this.text = h("section", { class: "mt-block", hidden: true });
    this.root = h("section", { class: "backlinks mentions", "aria-labelledby": headId },
      h("div", { class: "links-head" }, this.heading, this.toggle), this.status, this.tagged, this.text);
    this.onNews = () => this.schedule();
    for (const type of MENTION_EVENTS) view.ctx.store.addEventListener(type, this.onNews);
  }

  get ctx() {
    return this.view.ctx;
  }

  schedule(delay = MENTIONS_DELAY) {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.fetch(), delay);
  }

  async fetch() {
    const seq = ++this.seq;
    try {
      const data = await api.get(`${urls.card(this.ctx.store.worldId, this.view.id)}/mentions`);
      if (seq !== this.seq || !this.view.alive) return;
      this.data = data;
      this.render();
    } catch (error) {
      if (seq !== this.seq || !this.view.alive) return;
      if (error.status !== 404) this.status.textContent = `Couldn't look for mentions. ${error.message}`;
    }
  }

  render() {
    const data = this.data;
    const on = this.view.card?.track_mentions !== false;
    this.toggle.setAttribute("aria-checked", String(on));
    const sources = data.tagged.length + data.text.length;
    this.heading.textContent = `Mentioned in (${sources})`;
    if (!on) {
      this.status.textContent = "Mentions of this card aren't looked for: its tags and names in other text aren't counted.";
    } else if (!sources) {
      this.status.textContent = "No other text names this card yet.";
    } else {
      this.status.textContent = "";
    }
    this.status.hidden = !this.status.textContent;
    const hadFocus = this.root.contains(document.activeElement) ? document.activeElement.dataset.fk : null;

    this.tagged.hidden = !on || !data.tagged.length;
    this.tagged.replaceChildren(
      h("h4", {}, `Tagged with this card (${data.tagged.length})`),
      ...this.list(data.tagged, "tagged", (row) => this.taggedRow(row)));
    this.text.hidden = !on || !data.text.length;
    this.text.replaceChildren(
      h("h4", {}, `Named in text (${data.counts.text} in ${plural(data.text.length, "place")})`),
      ...this.list(data.text, "text", (group) => this.textGroup(group)));
    if (hadFocus) this.root.querySelector(`[data-fk="${CSS.escape(hadFocus)}"]`)?.focus({ preventScroll: true });
  }

  list(items, key, row) {
    const shown = this.showAll[key] ? items : items.slice(0, FIRST_SOURCES);
    const out = [h("ul", { class: "link-list mt-list" }, shown.map((item) => h("li", { class: "mt-row" }, row(item))))];
    if (shown.length < items.length) {
      const more = h("button", { type: "button", class: "link-button mt-more", dataset: { fk: `more:${key}` } }, `Show all ${items.length}`);
      more.addEventListener("click", () => {
        this.showAll[key] = true;
        this.render();
        this.root.querySelectorAll(`.mt-block`)[key === "tagged" ? 0 : 1]?.querySelectorAll(".mt-row")[FIRST_SOURCES]?.querySelector("button")?.focus();
      });
      out.push(more);
    }
    return out;
  }

  sourceButton(item) {
    const { ctx } = this;
    const store = ctx.store;
    let mark;
    let title = item.source_title;
    if (item.source_kind === "card") {
      const doc = store.getDoc("card", item.source_id);
      const type = store.cardType(doc?.type);
      mark = h("span", { class: "mt-mark", style: toneStyle(type) }, typeIcon(type, "icon small"));
      title = doc?.title || title;
    } else {
      mark = h("span", { class: "mt-mark" }, icon({ word: "language", scene: "plan", note: "canvas" }[item.source_kind] || "timeline", "icon small"));
    }
    const what = { card: "card", word: "dictionary word", event: "timeline entry", note: "note on its canvas", scene: item.target === "chapter" ? "chapter" : "scene" }[item.source_kind];
    const button = h("button", { type: "button", class: "ref", title: `Open the ${what} (Ctrl-click to open beside)`,
      dataset: { fk: `open:${item.via}:${item.source_kind}:${item.source_id}` } }, mark, title);
    button.addEventListener("click", (event) => this.openSource(item, event.ctrlKey || event.metaKey));
    return button;
  }

  openSource(item, beside) {
    const { ctx } = this;
    if (item.source_kind === "card") ctx.open("card", item.source_id, { beside, focus: true });
    else if (item.source_kind === "event") ctx.open("timeline", item.doc_id, { beside, focus: { entry: item.source_id } });
    else if (item.source_kind === "scene") ctx.open("plan", item.doc_id, { beside, focus: { [item.target || "scene"]: item.source_id } });
    else if (item.source_kind === "note") ctx.open("canvas", item.doc_id, { beside, focus: { item: item.source_id } });
    else import("./language.js").then((m) => m.showWordIn(ctx, item.language_id, item.source_id, { beside }));
  }

  relatedOrLink(item) {
    if (item.source_kind !== "card") return null;
    if (item.related) return h("span", { class: "mt-related" }, icon("link", "icon small"), "related");
    const link = h("button", { type: "button", class: "button ghost small mt-link",
      "aria-label": `Link ${item.source_title} to this card…`, dataset: { fk: `link:${item.via}:${item.source_id}` } }, "Link…");
    link.addEventListener("click", () => linkDialog(this.view, item.source_id, () => this.schedule(0)));
    return link;
  }

  taggedRow(row) {
    return [this.sourceButton(row),
      h("span", { class: "mt-where" }, "tag ", h("mark", { class: "mt-hit" }, `#${row.tag}`),
        row.ambiguous ? h("span", { class: "mt-note-inline" }, " (also names another card)") : null),
      this.relatedOrLink(row)];
  }

  textGroup(group) {
    const snippets = group.rows.slice(0, SNIPPETS_SHOWN).map((row) =>
      h("p", { class: "mt-snippet" }, h("span", { class: "mt-where" }, `${row.where}: `), emphasised(row.snippet, row.ranges, "mt-hit")));
    const more = group.count - snippets.length;
    return [
      h("div", { class: "mt-head" }, this.sourceButton(group),
        h("span", { class: "mt-count" }, plural(group.count, "mention")), this.relatedOrLink(group)),
      ...snippets,
      more > 0 ? h("p", { class: "mt-note" }, `and ${more} more there`) : null,
    ];
  }

  destroy() {
    clearTimeout(this.timer);
    for (const type of MENTION_EVENTS) this.ctx.store.removeEventListener(type, this.onNews);
  }
}

// "Link…" on a mention: the add-relation picker with both ends fixed, from the
// mentioning card to this one, saved through that card's add-link endpoint.
function linkDialog(view, sourceId, done) {
  const { ctx } = view;
  const { store } = ctx;
  const types = store.world?.relation_types || [];
  const sourceTitle = store.getDoc("card", sourceId)?.title || "That card";
  const targetTitle = view.card?.title || "this card";
  const id = uid("lk-");
  const dialog = dialogShell(`Link “${sourceTitle}” to “${targetTitle}”`, `${id}-preview`);
  const input = h("input", { type: "text", id: `${id}-rel`, class: "link-input", list: `${id}-choices`, maxlength: 60,
    placeholder: "related to", autocomplete: "off" });
  const choices = h("datalist", { id: `${id}-choices` }, readingChoices(types).map((choice) => h("option", { value: choice.text })));
  const preview = h("p", { class: "link-preview", id: `${id}-preview`, "aria-live": "polite" });
  const error = h("p", { class: "form-error", role: "alert" });
  const save = h("button", { type: "submit", class: "button primary" }, "Add link");
  const cancel = h("button", { type: "button", class: "button ghost" }, "Cancel");
  const text = () => {
    const typed = input.value.trim() || DEFAULT_RELATION;
    const join = resolve(types, typed).type.symmetric ? " — " : " → ";
    return `${sourceTitle}${join}${reading(types, typed, "holder").text}${join}${targetTitle}`;
  };
  const render = () => { preview.textContent = text(); };
  const form = h("form", { class: "dialog-body" },
    h("div", { class: "form-field" }, h("label", { for: `${id}-rel` }, "Relation"), input, choices),
    preview, error, h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }), cancel, save));
  input.addEventListener("input", render);
  cancel.addEventListener("click", () => dialog.close());
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    save.disabled = true;
    const summary = text();
    try {
      const before = store.cachedCard(sourceId)?.links.length;
      const card = await api.post(`${urls.card(store.worldId, sourceId)}/links`, { target_card_id: view.id, relation: input.value.trim() });
      store.setCard(card, "server");
      if (before !== undefined && card.links.length === before) {
        error.textContent = `Already linked: ${summary}.`;
        save.disabled = false;
        return;
      }
      dialog.close();
      announce(`Link added: ${summary}.`);
      if (store.cards.has(view.id)) store.refreshCard(view.id);  // "Referenced by"
      done?.();
    } catch (failure) {
      error.textContent = `Couldn't add the link. ${firstError(failure)}`;
      save.disabled = false;
    }
  });
  dialog.append(form);
  document.body.append(dialog);
  render();
  dialog.showModal();
  input.focus();
}

// --- the view ---

class CardView {
  constructor(container, id, ctx) {
    this.id = id;
    this.ctx = ctx;
    this.uid = uid("card-");
    this.session = null;
    this.alive = true;
    this.sectionEls = new Map();  // text block id -> { root, heading, body, up, down }
    this.pendingFocus = null;

    this.root = h("article", { class: "card-view", "aria-busy": "true" },
      h("p", { class: "pane-message" }, "Loading…"));
    container.append(this.root);

    this.onChange = (event) => this.update(event.detail.origin);
    this.onStatus = () => {
      renderStatus(ctx.pane?.status, this.session);
      if (this.namesEdited && this.session.status === "saved") this.checkRenamedTags();
    };
    // Other cards' titles show up in references and pickers.
    this.onDocuments = () => { if (this.title) this.renderParts(false); };
    ctx.store.addEventListener("documents", this.onDocuments);
    // Type and relation-type changes (from the type pages, or another window).
    this.onWorld = () => { if (this.title) this.renderParts(false); };
    ctx.store.addEventListener("world", this.onWorld);
    // A timeline gained or lost an entry about this card: fetch "On timelines" again.
    this.onDocument = (event) => {
      const { doc } = event.detail;
      if (doc.kind !== "timeline" || !this.title) return;
      const listed = (ctx.store.cards.get(this.id)?.timelines || []).some((t) => t.doc_id === doc.id);
      const mentions = (doc.data.entries || []).some((e) => e.card_id === this.id);
      if (listed || mentions) ctx.store.refreshCard(this.id).catch(() => {});
    };
    ctx.store.addEventListener("document", this.onDocument);
    // A map's pins, regions or paths changed (the map view emits "map-overlays"): fetch "On maps" again.
    this.onMapOverlays = () => { if (this.title) ctx.store.refreshCard(this.id).catch(() => {}); };
    ctx.store.addEventListener("map-overlays", this.onMapOverlays);

    ctx.store.openSession(id)
      .then((session) => {
        if (!this.alive) return;
        this.session = session;
        session.addEventListener("change", this.onChange);
        session.addEventListener("status", this.onStatus);
        this.build();
        this.onStatus();
      })
      .catch((error) => {
        if (!this.alive) return;
        this.root.removeAttribute("aria-busy");
        this.root.replaceChildren(h("p", { class: "pane-message", role: "alert" },
          error.status === 404 ? "This card no longer exists." : `Couldn't load this card. ${error.message}`));
      });
  }

  get card() {
    return this.session.card;
  }

  // Build the persistent structure once.
  build() {
    this.root.removeAttribute("aria-busy");
    const edit = (key, immediate = true) => (value) => this.session.edit(key, value, this, { immediate });

    this.title = makeEditable(h("span", { class: "card-title-text" }), {
      label: "Card title",
      placeholder: "Untitled",
      onChange: (text) => {
        this.noteNamesEdited();
        this.session.edit("title", text, this);
      },
      onEnter: () => this.focusFirstSection(),
    });

    this.typeButton = h("button", { type: "button", class: "type-badge", "aria-haspopup": "menu", "aria-expanded": "false" });
    this.typeButton.addEventListener("click", () => this.openTypeMenu());
    this.eyeButton = h("button", { type: "button", class: "visibility", "aria-label": "Visible to readers" });
    this.eyeButton.addEventListener("click", () => {
      const visible = this.card.visible === false;
      this.session.edit("visible", visible, this, { immediate: true });
      announce(visible ? "Card is visible." : "Card is hidden.");
    });

    this.aliases = chipEditor({ label: "Aliases", singular: "alias", iconName: "tag", className: "aliases", onChange: (value) => {
      this.noteNamesEdited();
      edit("aliases")(value);
    } });
    const { store } = this.ctx;
    this.tags = chipEditor({
      label: "Tags", singular: "tag", iconName: "hash", className: "tags", onChange: edit("tags"),
      maxLength: MAX_TAG + 1,  // room for a leading "#", which is dropped
      normalize: (text) => {
        const tag = cleanTag(text.replace(/,/g, " "));
        if (tag.length > MAX_TAG) return { error: `A tag can be at most ${MAX_TAG} characters.` };
        return { value: tag && adoptTag(store, tag) };  // the world's spelling, if it has the tag
      },
      same: (a, b) => tagKey(a) === tagKey(b),
      // The world's tags, then cards whose title or alias matches (added as their exact title).
      suggest: (text, values) => {
        const tags = suggestTags(store, text, values).map((option) => {
          const named = tagCardButton(this.ctx, option.value, this.id);
          return named ? { ...option, icon: named.node.cloneNode(true) } : option;
        });
        for (const option of tags) option.icon?.setAttribute("aria-hidden", "true");
        const seen = new Set(tags.map((o) => tagKey(o.value)));
        const cards = cardSuggestions(store, text, values, this.id).filter((o) => !seen.has(tagKey(o.value)));
        return [...tags, ...cards].slice(0, 10);
      },
      decorate: (tag) => tagCardButton(this.ctx, tag, this.id),
      onChipClick: (tag, event) => this.ctx.filterByTag?.(tag, { add: event.ctrlKey || event.metaKey }),
      chipLabel: (tag) => `Show cards tagged ${tag}`,
      chipTitle: "Show cards with this tag in the sidebar. Ctrl+click adds it to the filter.",
    });
    this.properties = new PropertiesEditor(this);
    this.image = new HeroImage(this);
    this.gallery = new Gallery(this);
    this.links = new LinksFooter(this);
    this.mentions = new MentionsSection(this);
    this.links.back.after(this.mentions.root);
    this.appears = new AppearsIn(this);
    this.links.timelines.before(this.appears.root);
    this.written = new WrittenIn(this);  // the manuscript: kept apart from the plan's "Appears in"
    this.appears.root.after(this.written.root);
    this.sectionsEl = h("div", { class: "sections" });
    this.addSection = h("button", { type: "button", class: "button ghost add-section" }, icon("plus", "icon small"), "Add section");
    this.addSection.addEventListener("click", () => this.insertSection(this.textBlocks().length));
    this.stamp = h("p", { class: "card-stamp" });

    this.root.replaceChildren(
      h("header", { class: "card-head" },
        h("div", { class: "card-head-main" },
          h("div", { class: "card-meta" }, this.typeButton, this.eyeButton),
          h("h1", { class: "card-title" }, this.title),
          this.aliases.root,
          this.tags.root,
          this.properties.root),
        this.image.root),
      this.sectionsEl,
      this.addSection,
      this.gallery.root,
      this.links.root,
      this.stamp,
    );
    this.update("server");
    if (this.pendingFocus) this.focus(this.pendingFocus);
    this.settled = this.names();
    this.mentions.schedule(0);  // after the card is on screen
    this.appears.schedule(0);
    this.written.schedule(0);
  }

  // --- renaming: tags that named this card and no longer do ---

  names() {
    return { title: this.card.title, aliases: [...(this.card.aliases || [])] };
  }

  // When a saved title or alias change means tags on other cards no longer name
  // this card, offer (once the edit has settled) to update those tags.
  noteNamesEdited() {
    this.namesEdited = true;
  }

  checkRenamedTags() {
    clearTimeout(this.renameTimer);
    this.renameTimer = setTimeout(() => this.offerTagUpdate(), RENAME_SETTLE);
  }

  offerTagUpdate() {
    if (!this.alive || !this.namesEdited || this.session.status !== "saved") return;
    const before = this.settled;
    const after = this.names();
    this.namesEdited = false;
    this.settled = after;
    if (before.title === after.title && JSON.stringify(before.aliases) === JSON.stringify(after.aliases)) return;
    // Links in chapters that reached the card by an old name: offered, never done on its own.
    offerLinkUpdate(this.ctx, { kind: "card", id: this.id, before, after: after.title });
    const { store } = this.ctx;
    const cards = [...store.documents.values()].filter((doc) => doc.kind === "card");
    const was = new TagResolver(cards.map((doc) => (doc.id === this.id ? { ...doc, ...before } : doc)));
    const now = resolverFor(store);
    const lost = new Map();  // name key -> { spellings, cards }
    for (const doc of cards) {
      if (doc.id === this.id) continue;
      for (const tag of doc.tags || []) {
        if (!was.resolve(tag, doc.id).includes(this.id) || now.resolve(tag, doc.id).includes(this.id)) continue;
        const key = tagKey(tag);
        const entry = lost.get(key) || { spellings: new Set(), cards: new Set(), shown: tag };
        entry.spellings.add(tag);
        entry.cards.add(doc.id);
        lost.set(key, entry);
      }
    }
    for (const entry of lost.values()) {
      const n = entry.cards.size;
      this.ctx.notify(`${n === 1 ? "1 card is" : `${n} cards are`} tagged “${entry.shown}”. Update ${n === 1 ? "it" : "them"} to “${after.title}”?`, {
        action: "Update", icon: "hash", run: () => this.retag([...entry.spellings], after.title, n),
      });
    }
  }

  // The F1 tag manager's rename: card by card under each card's lock, failures
  // skipped and reported, with Undo.
  async retag(spellings, title, count) {
    const { store } = this.ctx;
    const sure = await confirmDialog({
      title: "Update tags?", danger: false, confirmLabel: "Update",
      message: `Change the tag “${spellings[0]}” to “${title}” on ${plural(count, "card")}?`,
    });
    if (!sure) return;
    try {
      const changes = Object.fromEntries(spellings.filter((s) => s !== title).map((s) => [s, title]));
      if (!Object.keys(changes).length) return;
      const result = await api.post(`${urls.world(store.worldId)}/tags/apply`, { changes });
      store.setCards(result.changed, "server");
      const skipped = result.skipped.length ? ` ${plural(result.skipped.length, "card")} couldn't be changed; try again to finish.` : "";
      this.ctx.notify(`Updated the tag on ${plural(result.changed.length, "card")}.${skipped}`, {
        action: "Undo",
        run: async () => {
          const undone = await api.post(`${urls.world(store.worldId)}/tags/undo`, { undo: result.undo });
          store.setCards(undone.changed, "server");
        },
      });
    } catch (error) {
      this.ctx.notify(`Couldn't update the tags. ${error.message}`);
    }
  }

  // Bring the DOM up to date with session.card. `origin` decides whether text in
  // a region the user is typing in may be replaced: never for their own edits or
  // the echo of their own save, always for news from elsewhere (caret is kept).
  update(origin) {
    if (!this.title) return;
    const card = this.card;
    const ownEcho = origin === this || origin === this.session;
    const apply = (el, text) => {
      if (ownEcho && el === document.activeElement) return;
      setText(el, text);
    };
    if (origin !== this) apply(this.title, card.title);
    this.syncSections(this.textBlocks(), origin !== this ? apply : null);
    this.renderParts(ownEcho);
  }

  renderParts(ownEcho) {
    const card = this.card;
    const type = this.ctx.store.cardType(card.type);
    setTone(this.root, type);

    this.typeButton.replaceChildren(typeIcon(type, "icon small"), type?.name || card.type, icon("chevron-down", "icon small type-badge-caret"));
    this.typeButton.setAttribute("aria-label", `Card type: ${type?.name || card.type}. Change type`);

    const visible = card.visible !== false;
    this.eyeButton.setAttribute("aria-pressed", String(visible));
    this.eyeButton.classList.toggle("is-hidden", !visible);
    this.eyeButton.title = visible ? "Visible to readers. Click to hide." : "Hidden from readers. Click to show.";
    this.eyeButton.replaceChildren(icon(visible ? "eye" : "eye-off", "icon small"));

    this.aliases.update(card.aliases);
    this.tags.update(card.tags);
    this.properties.update(card, type, ownEcho);
    this.image.update(card, type);
    this.gallery.update(card);
    const cached = this.ctx.store.cards.get(this.id);
    this.links.update(card, cached?.backlinks || [], cached?.timelines || [], cached?.maps || []);
    this.stamp.textContent = `Updated ${card.updated_at.slice(0, 16).replace("T", " ")}`;
  }

  // --- type ---

  openTypeMenu() {
    const card = this.card;
    const { store } = this.ctx;
    openMenu(this.typeButton, [
      { heading: "Card type" },
      ...(store.world?.card_types || []).map((type) => ({
        label: type.name,
        icon: toneIcon(type),
        checked: type.id === card.type,
        onSelect: () => this.changeType(type),
      })),
      { separator: true },
      { label: "Manage card types…", icon: "settings", onSelect: () => { window.location.href = `/worlds/${encodeURIComponent(store.worldId)}/types`; } },
    ], { label: "Card type" });
  }

  async changeType(type) {
    const before = this.card;
    if (type.id === before.type) return;
    const { store } = this.ctx;
    const oldType = store.cardType(before.type);
    // Pending field edits belong to the old type; save them against it first.
    await this.session.flush();
    const keep = before.properties.filter((key) => type.fields.some((f) => f.key === key));
    this.session.edit("properties", keep, this, { immediate: true });
    this.session.edit("type", type.id, this, { immediate: true });
    this.typeButton.focus();
    this.ctx.notify(`Changed to ${type.name}.${oldType && before.properties.length !== keep.length ? ` ${oldType.name}-only values are kept, just hidden.` : ""}`, {
      action: "Undo",
      run: () => {
        this.session.edit("type", before.type, this, { immediate: true });
        this.session.edit("properties", before.properties, this, { immediate: true });
      },
    });
  }

  // --- the body: text blocks, drawn as sections were ---
  // Until the block editor (Phase 3) only text blocks are drawn, one per row, in
  // reading order. Edits change the block in place in a copy of the whole body, so
  // rows and blocks of other kinds are always carried through untouched.

  textBlocks() {
    return bodyBlocks(this.card).filter((block) => block.kind === "text")
      .map((block) => ({ id: block.id, heading: block.title || "", body: block.data?.body || "" }));
  }

  bodyCopy() {
    return structuredClone(this.card.body || []);
  }

  // [row index, block index] of a block in `body`, or null.
  locate(body, id) {
    for (let r = 0; r < body.length; r += 1) {
      const b = (body[r].blocks || []).findIndex((block) => block.id === id);
      if (b >= 0) return [r, b];
    }
    return null;
  }

  sectionElement(section) {
    const heading = makeEditable(h("span", { class: "section-heading-text" }), {
      label: "Section heading",
      placeholder: "Heading",
      onChange: (text) => this.editSection(section.id, { heading: text }),
      onEnter: () => focusStart(body),
    });
    const body = makeEditable(h("div", { class: "section-body" }), {
      multiline: true,
      label: "Section text",
      placeholder: "Write here…",
      onChange: (text) => this.editSection(section.id, { body: text }),
    });
    detectWords(body, { card: this.id });  // dictionary words, and other cards' names, are marked
    const up = iconButton("arrow-up", "Move section up", { class: "icon-button section-tool" });
    const down = iconButton("arrow-down", "Move section down", { class: "icon-button section-tool" });
    const remove = iconButton("trash", "Delete section", { class: "icon-button section-tool" });
    up.addEventListener("click", () => this.moveSection(section.id, -1, up));
    down.addEventListener("click", () => this.moveSection(section.id, 1, down));
    remove.addEventListener("click", () => this.deleteSection(section.id));

    const root = h("section", { class: "card-section", dataset: { id: section.id } },
      h("div", { class: "section-head" },
        h("h2", { class: "section-heading" }, heading),
        h("div", { class: "section-tools", role: "group", "aria-label": "Section" }, up, down, remove)),
      body);
    const parts = { root, heading, body, up, down };
    setText(heading, section.heading);
    setText(body, section.body);
    return parts;
  }

  syncSections(sections, apply) {
    const keep = new Set(sections.map((s) => s.id));
    for (const [id, parts] of this.sectionEls) {
      if (!keep.has(id)) {
        parts.root.remove();
        this.sectionEls.delete(id);
      }
    }
    sections.forEach((section, index) => {
      let parts = this.sectionEls.get(section.id);
      if (!parts) {
        parts = this.sectionElement(section);
        this.sectionEls.set(section.id, parts);
      } else if (apply) {
        apply(parts.heading, section.heading);
        apply(parts.body, section.body);
      }
      // Only move nodes that are out of place: moving a node drops its focus.
      if (this.sectionsEl.children[index] !== parts.root) {
        this.sectionsEl.insertBefore(parts.root, this.sectionsEl.children[index] || null);
      }
      // Once it's in the page: the engine forgets what isn't connected, and the
      // section's body has just been watched, which would have forgotten this.
      if (!parts.headingWatched) {
        parts.headingWatched = true;
        detectWords(parts.heading, { card: this.id, shortField: true });
      }
      parts.up.disabled = index === 0;
      parts.down.disabled = index === sections.length - 1;
    });
    this.root.classList.toggle("has-no-sections", !sections.length);
  }

  editSection(id, change) {
    const body = this.bodyCopy();
    const at = this.locate(body, id);
    if (!at) return;
    const block = body[at[0]].blocks[at[1]];
    if ("heading" in change) {
      block.title = change.heading;
      if (change.heading) block.show_title = true;  // a title typed in is a title to show
    }
    if ("body" in change) block.data = { ...block.data, body: change.body };
    this.session.edit("body", body, this);
  }

  // A new text block in its own row, before the index-th text block (or at the end).
  insertSection(index) {
    const body = this.bodyCopy();
    const before = this.textBlocks()[index];
    const at = before ? this.locate(body, before.id)[0] : body.length;
    const row = newTextRow();
    body.splice(at, 0, row);
    this.session.edit("body", body, this);
    this.syncSections(this.textBlocks(), null);
    this.sectionEls.get(row.blocks[0].id)?.heading.focus();
  }

  // Move a text block past its neighbour: rows swap places. (A block sharing its
  // row, which only the block editor can make, leaves it for a row of its own.)
  moveSection(id, delta, button) {
    const shown = this.textBlocks();
    const index = shown.findIndex((s) => s.id === id);
    const other = shown[index + delta];
    if (index < 0 || !other) return;
    const body = this.bodyCopy();
    const [r, b] = this.locate(body, id);
    let row;
    if (body[r].blocks.length === 1) {
      [row] = body.splice(r, 1);
    } else {
      const [block] = body[r].blocks.splice(b, 1);
      body[r].widths = body[r].blocks.map(() => 1 / body[r].blocks.length);
      row = { id: newId(), widths: [1], blocks: [block] };
    }
    const target = this.locate(body, other.id)[0];
    body.splice(delta < 0 ? target : target + 1, 0, row);
    this.session.edit("body", body, this, { immediate: true });
    this.syncSections(this.textBlocks(), null);
    // Keep focus on the control that moved, unless it's now disabled at an end.
    const parts = this.sectionEls.get(id);
    (button.disabled ? (delta < 0 ? parts.down : parts.up) : button).focus();
    announce(`Section moved ${delta < 0 ? "up" : "down"}.`);
  }

  deleteSection(id) {
    const index = this.textBlocks().findIndex((s) => s.id === id);
    const body = this.bodyCopy();
    const at = this.locate(body, id);
    if (index < 0 || !at) return;
    const [r, b] = at;
    const removedRow = body[r].blocks.length === 1 ? body.splice(r, 1)[0] : null;
    const removed = removedRow ? removedRow.blocks[0] : body[r].blocks.splice(b, 1)[0];
    if (!removedRow) body[r].widths = body[r].blocks.map(() => 1 / body[r].blocks.length);
    this.session.edit("body", body, this, { immediate: true });
    const shown = this.textBlocks();
    this.syncSections(shown, null);
    const next = shown[Math.min(index, shown.length - 1)];
    if (next) this.sectionEls.get(next.id)?.heading.focus();
    else this.addSection.focus();

    const heading = removed.title || "";
    const hasContent = heading.trim() || (removed.data?.body || "").trim();
    if (hasContent) {
      this.ctx.notify(`Deleted section “${heading || "Untitled"}”.`, {
        action: "Undo",
        run: () => {
          const restored = this.bodyCopy();
          if (removedRow) restored.splice(Math.min(r, restored.length), 0, removedRow);
          else restored.splice(Math.min(r, restored.length), 0, { id: newId(), widths: [1], blocks: [removed] });
          this.session.edit("body", restored, this, { immediate: true });
          this.syncSections(this.textBlocks(), null);
          this.sectionEls.get(removed.id)?.heading.focus();
        },
      });
    }
  }

  focusFirstSection() {
    const first = this.textBlocks()[0];
    if (first) focusStart(this.sectionEls.get(first.id).body);
    else this.insertSection(0);
  }

  // --- view interface ---

  focus(mode = "title") {
    if (!this.title) {
      this.pendingFocus = mode;
      return;
    }
    this.pendingFocus = null;
    if (mode === "select-title") selectAll(this.title);
    else focusEnd(this.title);
  }

  destroy() {
    this.alive = false;
    this.ctx.store.removeEventListener("documents", this.onDocuments);
    this.ctx.store.removeEventListener("world", this.onWorld);
    this.ctx.store.removeEventListener("document", this.onDocument);
    this.ctx.store.removeEventListener("map-overlays", this.onMapOverlays);
    this.mentions?.destroy();
    this.appears?.destroy();
    this.written?.destroy();
    this.gallery?.destroy();
    clearTimeout(this.renameTimer);
    if (this.session) {
      this.session.removeEventListener("change", this.onChange);
      this.session.removeEventListener("status", this.onStatus);
      this.session.flush();  // closing a pane never strands an edit
    }
    if (this.ctx.pane?.status) this.ctx.pane.status.replaceChildren();
    this.root.remove();
  }
}

// --- kind registration ---

// Quick-create: pick a type, create an untitled card, open it with its title selected.
function create(ctx, anchor) {
  const types = ctx.store.world?.card_types || [];
  openMenu(anchor, types.map((type) => ({
    label: type.name,
    icon: toneIcon(type),
    onSelect: async () => {
      try {
        const card = await api.post(urls.cards(ctx.store.worldId), {
          type: type.id, title: `Untitled ${type.name}`, body: [newTextRow()],
        });
        await ctx.store.refreshDocuments();
        ctx.open("card", card.id, { focus: "select-title" });
      } catch (error) {
        ctx.notify(`Couldn't create the card. ${error.message}`);
      }
    },
  })), { label: "New card of type" });
}


// Card actions in the pane's "more" menu.
function menuItems(id, ctx) {
  const { store } = ctx;
  return [
    { label: "Show relations", icon: "tree", onSelect: () => showRelations(ctx, id) },
    { label: "Move to folder…", icon: "folder", onSelect: () => moveToFolderMenu("card", id, ctx) },
    { label: "Version history…", icon: "restore", onSelect: () => openHistory(ctx, { kind: "card", id, title: store.getDoc("card", id)?.title }) },
    { label: "Export as Markdown", icon: "download", onSelect: () => exportItem(ctx, "card", id, store.getDoc("card", id)?.title || "card") },
    { label: "Print…", icon: "file", onSelect: () => printItem(ctx, "card", id, store.getDoc("card", id)?.title || "card") },
    {
      label: "Duplicate card", icon: "copy",
      onSelect: async () => {
        try {
          await store.sessions.get(id)?.flush();  // copy what's on screen, not an older save
          const copy = await api.post(`${urls.card(store.worldId, id)}/duplicate`);
          await store.refreshDocuments();
          ctx.open("card", copy.id, { beside: true });
          announce(`Created ${copy.title}.`);
        } catch (error) {
          ctx.notify(`Couldn't duplicate the card. ${error.message}`);
        }
      },
    },
    { separator: true },
    {
      label: "Delete card…", icon: "trash", danger: true,
      onSelect: async () => {
        const title = store.getDoc("card", id)?.title || "this card";
        const sure = await confirmDialog({
          title: "Delete card?",
          message: `Delete “${title}”? Links pointing at it from other cards are removed too. ${"It goes to the trash, where you can restore it for 60 days, with those links."}`,
          confirmLabel: "Delete card",
        });
        if (!sure) return;
        try {
          const result = await api.delete(urls.card(store.worldId, id));
          store.removeCard(id);
          // The server also stripped links to it from other cards.
          await Promise.all([store.refreshDocuments(), store.reloadCachedCards()]);
          announce(`Moved ${title} to the trash.`);
          offerUndo(ctx.notify, `Moved “${title}” to the trash.`, () => restoreFromTrash(ctx, result.trash)
            .catch((error) => ctx.notify(`Couldn't restore it. ${error.message}`)));
        } catch (error) {
          ctx.notify(`Couldn't delete the card. ${error.message}`);
        }
      },
    },
  ];
}

registerKind("card", {
  label: "Cards",
  singular: "Card",
  icon: "card",
  docIcon: (doc, store) => typeIcon(store.cardType(doc.type), "icon small"),
  docTone: (doc, store) => toneStyle(store.cardType(doc.type)),
  mount: (container, id, ctx) => new CardView(container, id, ctx),
  createMenu: true,
  create,
  menuItems,
});
