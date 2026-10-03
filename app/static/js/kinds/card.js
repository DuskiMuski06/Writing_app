// The card document: a full card view inside a pane, edited in place.
//
// The view owns no card data. It reads `session.card` (server copy + unsaved
// edits) and reports edits with session.edit(); the session autosaves. Every
// part is built once and updated in place, so re-rendering never moves the caret
// or focus of whatever the user is working in.
import { api, urls } from "../api.js";
import { chipEditor } from "../chips.js";
import { confirmDialog } from "../dialogs.js";
import { announce, h, icon, iconButton, typeIcon, toneVar, uid } from "../dom.js";
import { focusEnd, focusStart, makeEditable, selectAll, setText } from "../editable.js";
import { openMenu } from "../menu.js";
import { moveToFolderMenu } from "../folders.js";
import { PropertiesEditor } from "../properties.js";
import { DEFAULT_RELATION, reading, readingChoices, resolve } from "../relations.js";
import { registerKind } from "./index.js";
import { showRelations } from "./relations.js";

// Same shape the server generates: 10 lowercase hex characters.
const newId = () => crypto.randomUUID().replace(/-/g, "").slice(0, 10);

const IMAGE_TYPES = "image/png,image/jpeg,image/webp,image/gif";

function cardRef(ctx, cardId) {
  const doc = ctx.store.getDoc("card", cardId);
  if (!doc) return h("span", { class: "ref missing" }, "Missing card");
  const type = ctx.store.cardType(doc.type);
  const button = h("button", { type: "button", class: "ref", style: { "--tone": toneVar(type) },
    title: "Open (Ctrl-click to open beside)" }, typeIcon(type, "icon small"), doc.title);
  button.addEventListener("click", (event) =>
    ctx.open("card", cardId, { beside: event.ctrlKey || event.metaKey }));
  return button;
}

// A type's icon in its palette tone, for menus that list card types.
const toneIcon = (type) => h("span", { class: "tone-icon", style: { "--tone": toneVar(type) } }, typeIcon(type));

// --- save status in the pane header ---

function renderStatus(target, session) {
  if (!target) return;
  const { status } = session;
  target.dataset.status = status;
  if (status === "saving") target.replaceChildren(icon("cloud", "icon small"), "Saving…");
  else if (status === "dirty") target.replaceChildren(h("span", { class: "status-dot" }), session.recovered ? "Restoring unsaved edits…" : "Unsaved");
  else if (status === "saved") target.replaceChildren(icon("check", "icon small"), "Saved");
  else if (status === "error") {
    const retry = h("button", { type: "button", class: "status-action" }, icon("retry", "icon small"), "Retry");
    retry.addEventListener("click", () => session.retry());
    target.replaceChildren(icon("alert", "icon small"), h("span", { class: "status-text", title: session.error }, session.error || "Couldn't save."), retry);
  } else if (status === "conflict") {
    const mine = h("button", { type: "button", class: "status-action" }, "Keep mine");
    const theirs = h("button", { type: "button", class: "status-action" }, "Load theirs");
    mine.addEventListener("click", () => session.keepMine());
    theirs.addEventListener("click", () => session.loadTheirs());
    target.replaceChildren(icon("alert", "icon small"), h("span", { class: "status-text" }, "Changed elsewhere."), mine, theirs);
  } else target.replaceChildren();
  if (status !== "saving" && status !== "dirty") session.recovered = false;
}

// --- the hero image: click to replace or remove, drop a file to upload ---

class HeroImage {
  constructor(view) {
    this.view = view;
    this.input = h("input", { type: "file", accept: IMAGE_TYPES, hidden: true, tabindex: "-1" });
    this.button = h("button", { type: "button", class: "card-image" });
    this.root = h("div", { class: "card-image-slot" }, this.button, this.input);

    this.button.addEventListener("click", () => {
      if (this.hero) {
        openMenu(this.button, [
          { label: "Replace image…", icon: "image", onSelect: () => this.input.click() },
          { label: "Remove image", icon: "trash", onSelect: () => this.remove() },
        ], { label: "Image" });
      } else {
        this.input.click();
      }
    });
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
      this.back, this.timelines);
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

  update(card, backlinks = [], timelines = []) {
    const { ctx } = this.view;
    const types = this.types;
    const signature = JSON.stringify([card.links, backlinks, timelines, types, card.links.map((l) => this.title(l.target_card_id)),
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
      const open = h("button", { type: "button", class: "ref", title: "Open the timeline" },
        icon("timeline", "icon small"), ctx.store.getDoc("timeline", item.doc_id)?.title || item.doc_title);
      open.addEventListener("click", (event) => ctx.open("timeline", item.doc_id, { beside: !(event.ctrlKey || event.metaKey) }));
      return h("li", {}, open, h("span", { class: "relation" }, item.title));
    }));
    if (!this.form.hidden) this.renderPreview();
  }
}

// --- the view ---

class CardView {
  constructor(container, id, ctx) {
    this.id = id;
    this.ctx = ctx;
    this.uid = uid("card-");
    this.session = null;
    this.alive = true;
    this.sectionEls = new Map();  // section id -> { root, heading, body, up, down }
    this.pendingFocus = null;

    this.root = h("article", { class: "card-view", "aria-busy": "true" },
      h("p", { class: "pane-message" }, "Loading…"));
    container.append(this.root);

    this.onChange = (event) => this.update(event.detail.origin);
    this.onStatus = () => renderStatus(ctx.pane?.status, this.session);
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
      onChange: (text) => this.session.edit("title", text, this),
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

    this.aliases = chipEditor({ label: "Aliases", singular: "alias", iconName: "tag", className: "aliases", onChange: edit("aliases") });
    this.tags = chipEditor({ label: "Tags", singular: "tag", iconName: "hash", className: "tags", onChange: edit("tags") });
    this.properties = new PropertiesEditor(this);
    this.image = new HeroImage(this);
    this.links = new LinksFooter(this);
    this.sectionsEl = h("div", { class: "sections" });
    this.addSection = h("button", { type: "button", class: "button ghost add-section" }, icon("plus", "icon small"), "Add section");
    this.addSection.addEventListener("click", () => this.insertSection(this.card.sections.length));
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
      this.links.root,
      this.stamp,
    );
    this.update("server");
    if (this.pendingFocus) this.focus(this.pendingFocus);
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
    this.syncSections(card.sections, origin !== this ? apply : null);
    this.renderParts(ownEcho);
  }

  renderParts(ownEcho) {
    const card = this.card;
    const type = this.ctx.store.cardType(card.type);
    this.root.style.setProperty("--tone", toneVar(type));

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
    const cached = this.ctx.store.cards.get(this.id);
    this.links.update(card, cached?.backlinks || [], cached?.timelines || []);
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

  // --- sections ---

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
      parts.up.disabled = index === 0;
      parts.down.disabled = index === sections.length - 1;
    });
    this.root.classList.toggle("has-no-sections", !sections.length);
  }

  sectionsCopy() {
    return this.card.sections.map((section) => ({ ...section }));
  }

  editSection(id, change) {
    const sections = this.sectionsCopy();
    const section = sections.find((s) => s.id === id);
    if (!section) return;
    Object.assign(section, change);
    this.session.edit("sections", sections, this);
  }

  insertSection(index) {
    const sections = this.sectionsCopy();
    const section = { id: newId(), heading: "", body: "" };
    sections.splice(index, 0, section);
    this.session.edit("sections", sections, this);
    this.syncSections(this.card.sections, null);
    this.sectionEls.get(section.id)?.heading.focus();
  }

  moveSection(id, delta, button) {
    const sections = this.sectionsCopy();
    const from = sections.findIndex((s) => s.id === id);
    const to = from + delta;
    if (from < 0 || to < 0 || to >= sections.length) return;
    sections.splice(to, 0, ...sections.splice(from, 1));
    this.session.edit("sections", sections, this, { immediate: true });
    this.syncSections(this.card.sections, null);
    // Keep focus on the control that moved, unless it's now disabled at an end.
    const parts = this.sectionEls.get(id);
    (button.disabled ? (delta < 0 ? parts.down : parts.up) : button).focus();
    announce(`Section moved ${delta < 0 ? "up" : "down"}.`);
  }

  deleteSection(id) {
    const sections = this.sectionsCopy();
    const index = sections.findIndex((s) => s.id === id);
    if (index < 0) return;
    const [removed] = sections.splice(index, 1);
    this.session.edit("sections", sections, this, { immediate: true });
    this.syncSections(this.card.sections, null);
    const next = this.card.sections[Math.min(index, this.card.sections.length - 1)];
    if (next) this.sectionEls.get(next.id)?.heading.focus();
    else this.addSection.focus();

    const hasContent = removed.heading.trim() || removed.body.trim();
    if (hasContent) {
      this.ctx.notify(`Deleted section “${removed.heading || "Untitled"}”.`, {
        action: "Undo",
        run: () => {
          const restored = this.sectionsCopy();
          restored.splice(Math.min(index, restored.length), 0, removed);
          this.session.edit("sections", restored, this, { immediate: true });
          this.syncSections(this.card.sections, null);
          this.sectionEls.get(removed.id)?.heading.focus();
        },
      });
    }
  }

  focusFirstSection() {
    const first = this.card.sections[0];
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
          type: type.id, title: `Untitled ${type.name}`, sections: [{ heading: "", body: "" }],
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
          message: `Delete “${title}”? Links pointing at it from other cards will be removed too. This can't be undone.`,
          confirmLabel: "Delete card",
        });
        if (!sure) return;
        try {
          await api.delete(urls.card(store.worldId, id));
          store.removeCard(id);
          // The server also stripped links to it from other cards.
          await Promise.all([store.refreshDocuments(), store.reloadCachedCards()]);
          announce(`Deleted ${title}.`);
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
  docTone: (doc, store) => toneVar(store.cardType(doc.type)),
  mount: (container, id, ctx) => new CardView(container, id, ctx),
  createMenu: true,
  create,
  menuItems,
});
