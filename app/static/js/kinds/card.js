// The card document: a full card view inside a pane, edited in place.
//
// The view owns no card data. It reads `session.card` (server copy + unsaved
// edits) and reports edits with session.edit(); the session autosaves. Editable
// regions are created once and updated in place, so re-rendering never moves the
// caret of the region being typed in.
import { api, urls } from "../api.js";
import { confirmDialog } from "../dialogs.js";
import { announce, append, h, icon, iconButton, typeIcon, toneVar } from "../dom.js";
import { focusEnd, focusStart, makeEditable, selectAll, setText } from "../editable.js";
import { openMenu } from "../menu.js";
import { registerKind } from "./index.js";

// Same shape the server generates: 10 lowercase hex characters.
const newId = () => crypto.randomUUID().replace(/-/g, "").slice(0, 10);

function isEmpty(value) {
  return value == null || value === "" || value === false || (Array.isArray(value) && !value.length);
}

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

function renderValue(ctx, field, value) {
  if (isEmpty(value)) return h("span", { class: "prop-empty" }, "—");
  switch (field.kind) {
    case "card_ref": return cardRef(ctx, value);
    case "multiselect": return h("span", { class: "chips" }, value.map((v) => h("span", { class: "chip" }, v)));
    case "boolean": return value ? "Yes" : "No";
    case "longtext": return h("div", { class: "prop-prose" }, value);
    default: return String(value);
  }
}

function chipRow(label, iconName, values, className) {
  if (!values?.length) return null;
  return h("div", { class: `chip-row ${className}`, role: "group", "aria-label": label },
    icon(iconName, "icon small chip-row-icon"),
    values.map((value) => h("span", { class: "chip" }, value)));
}

function properties(ctx, card, type) {
  const rows = (card.properties || []).map((key) => {
    const field = type?.fields.find((f) => f.key === key) || { key, label: key, kind: "text" };
    return h("div", { class: "prop" }, h("dt", {}, field.label), h("dd", {}, renderValue(ctx, field, card.fields?.[key])));
  });
  for (const custom of card.custom_properties || []) {
    rows.push(h("div", { class: "prop" }, h("dt", {}, custom.label || "Untitled"), h("dd", {}, custom.value || "—")));
  }
  return rows.length ? h("dl", { class: "props" }, rows) : null;
}

function heroImage(ctx, card, type) {
  const hero = card.images?.find((image) => image.id === card.hero_image);
  if (!hero) {
    return h("figure", { class: "card-image is-empty", "aria-label": "No image" },
      typeIcon(type, "icon card-image-glyph"));
  }
  return h("figure", { class: "card-image" },
    h("img", { src: urls.image(ctx.store.worldId, card.id, hero.id), alt: hero.caption || card.title,
      width: hero.width || null, height: hero.height || null, decoding: "async" }));
}

function linksFooter(ctx, card, backlinks) {
  if (!card.links?.length && !backlinks?.length) return null;
  const list = (items) => h("ul", { class: "link-list" }, items);
  return h("footer", { class: "card-links" },
    card.links?.length ? h("section", {},
      h("h3", {}, "Links"),
      list(card.links.map((link) => h("li", {}, h("span", { class: "relation" }, link.relation),
        cardRef(ctx, link.target_card_id))))) : null,
    backlinks?.length ? h("section", {},
      h("h3", {}, "Referenced by"),
      list(backlinks.map((link) => h("li", {}, h("span", { class: "relation" }, link.relation),
        cardRef(ctx, link.card_id))))) : null);
}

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

// --- the view ---

class CardView {
  constructor(container, id, ctx) {
    this.id = id;
    this.ctx = ctx;
    this.session = null;
    this.alive = true;
    this.sectionEls = new Map();  // section id -> { root, heading, body }
    this.pendingFocus = null;

    this.root = h("article", { class: "card-view", "aria-busy": "true" },
      h("p", { class: "pane-message" }, "Loading…"));
    container.append(this.root);

    this.onChange = (event) => this.update(event.detail.origin);
    this.onStatus = () => renderStatus(ctx.pane?.status, this.session);
    this.onStore = (event) => {
      // Other cards' titles show up in references; refresh the read-only parts.
      if (event.type === "documents" && this.session) this.renderParts();
    };
    ctx.store.addEventListener("documents", this.onStore);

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
    const card = this.card;
    this.root.removeAttribute("aria-busy");

    this.title = makeEditable(h("span", { class: "card-title-text" }), {
      label: "Card title",
      placeholder: "Untitled",
      onChange: (text) => this.session.edit("title", text, this),
      onEnter: () => this.focusFirstSection(),
    });
    setText(this.title, card.title);

    this.meta = h("div", { class: "card-meta" });
    this.extras = h("div", { class: "card-extras" });
    this.image = h("div", { class: "card-image-slot" });
    this.sectionsEl = h("div", { class: "sections" });
    this.addSection = h("button", { type: "button", class: "button ghost add-section" }, icon("plus", "icon small"), "Add section");
    this.addSection.addEventListener("click", () => this.insertSection(this.card.sections.length));
    this.footer = h("div", { class: "card-footer" });

    this.root.replaceChildren(
      h("header", { class: "card-head" },
        h("div", { class: "card-head-main" }, this.meta, h("h1", { class: "card-title" }, this.title), this.extras),
        this.image),
      this.sectionsEl,
      this.addSection,
      this.footer,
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
    const type = this.ctx.store.cardType(card.type);
    this.root.style.setProperty("--tone", toneVar(type));

    if (origin !== this) apply(this.title, card.title);
    this.syncSections(card.sections, origin !== this ? apply : null);
    this.renderParts();
  }

  renderParts() {
    const card = this.card;
    const type = this.ctx.store.cardType(card.type);
    const visible = card.visible !== false;
    this.meta.replaceChildren(
      h("span", { class: "type-badge" }, typeIcon(type, "icon small"), type?.name || card.type),
      h("span", { class: `visibility${visible ? "" : " is-hidden"}`, title: visible ? "Visible" : "Hidden",
        role: "img", "aria-label": visible ? "Visible" : "Hidden" }, icon(visible ? "eye" : "eye-off", "icon small")));
    this.extras.replaceChildren();
    append(this.extras, [
      chipRow("Aliases", "tag", card.aliases, "aliases"),
      chipRow("Tags", "hash", card.tags, "tags"),
      properties(this.ctx, card, type),
    ]);
    const heroKey = `${card.hero_image}`;
    if (this.image.dataset.hero !== heroKey || !this.image.firstChild) {
      this.image.dataset.hero = heroKey;
      this.image.replaceChildren(heroImage(this.ctx, card, type));
    }
    this.footer.replaceChildren();
    append(this.footer, [
      linksFooter(this.ctx, card, this.ctx.store.cards.get(this.id)?.backlinks),
      h("p", { class: "card-stamp" }, `Updated ${card.updated_at.slice(0, 16).replace("T", " ")}`),
    ]);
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
    this.session.edit("sections", sections, this);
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
    this.session.edit("sections", sections, this);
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
          this.session.edit("sections", restored, this);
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
    this.ctx.store.removeEventListener("documents", this.onStore);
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
    icon: typeIcon(type),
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
  create,
  menuItems,
});
