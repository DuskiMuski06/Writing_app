// The card document: a full card view inside a pane.
import { api, urls } from "../api.js";
import { openMenu } from "../menu.js";
import { confirmDialog } from "../dialogs.js";
import { announce, append, h, icon, typeIcon, toneVar } from "../dom.js";
import { registerKind } from "./index.js";

function isEmpty(value) {
  return value == null || value === "" || value === false || (Array.isArray(value) && !value.length);
}

// Before the section migration a card's prose lives in `description`.
function sectionsOf(card) {
  if (card.sections?.length) return card.sections;
  return card.description ? [{ id: "description", heading: "", body: card.description }] : [];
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
  const rows = [];
  for (const field of type?.fields || []) {
    const value = card.fields?.[field.key];
    if (isEmpty(value)) continue;
    rows.push(h("div", { class: "prop" }, h("dt", {}, field.label), h("dd", {}, renderValue(ctx, field, value))));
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

function render(ctx, root, { card, backlinks }) {
  const type = ctx.store.cardType(card.type);
  root.style.setProperty("--tone", toneVar(type));
  root.removeAttribute("aria-busy");

  const badge = h("span", { class: "type-badge" }, typeIcon(type, "icon small"), type?.name || card.type);
  const visible = card.visible !== false;
  const eye = h("span", { class: `visibility${visible ? "" : " is-hidden"}`, title: visible ? "Visible" : "Hidden",
    role: "img", "aria-label": visible ? "Visible" : "Hidden" }, icon(visible ? "eye" : "eye-off", "icon small"));

  // append() skips the null parts (no aliases, no links…); replaceChildren would print them.
  root.replaceChildren();
  append(root, [
    h("header", { class: "card-head" },
      h("div", { class: "card-head-main" },
        h("div", { class: "card-meta" }, badge, eye),
        h("h1", { class: "card-title" }, card.title),
        chipRow("Aliases", "tag", card.aliases, "aliases"),
        chipRow("Tags", "hash", card.tags, "tags"),
        properties(ctx, card, type)),
      heroImage(ctx, card, type)),
    h("div", { class: "sections" },
      sectionsOf(card).map((section) => h("section", { class: "card-section" },
        section.heading ? h("h2", { class: "section-heading" }, section.heading) : null,
        h("div", { class: "section-body" }, section.body)))),
    linksFooter(ctx, card, backlinks),
    h("p", { class: "card-stamp" }, `Updated ${card.updated_at.slice(0, 16).replace("T", " ")}`),
  ]);
}

function mount(container, id, ctx) {
  const root = h("article", { class: "card-view", "aria-busy": "true" },
    h("p", { class: "pane-message" }, "Loading…"));
  container.append(root);
  let alive = true;

  ctx.store.loadCard(id)
    .then((data) => alive && render(ctx, root, data))
    .catch((error) => {
      if (!alive) return;
      root.removeAttribute("aria-busy");
      root.replaceChildren(h("p", { class: "pane-message", role: "alert" },
        error.status === 404 ? "This card no longer exists." : `Couldn't load this card. ${error.message}`));
    });

  const onCard = (event) => {
    if (event.detail.id === id) render(ctx, root, ctx.store.cards.get(id));
  };
  ctx.store.addEventListener("card", onCard);

  return {
    destroy() {
      alive = false;
      ctx.store.removeEventListener("card", onCard);
      root.remove();
    },
  };
}

// Quick-create: pick a type, create an untitled card, open it.
function create(ctx, anchor) {
  const types = ctx.store.world?.card_types || [];
  openMenu(anchor, types.map((type) => ({
    label: type.name,
    icon: typeIcon(type),
    onSelect: async () => {
      try {
        const card = await api.post(urls.cards(ctx.store.worldId), { type: type.id, title: `Untitled ${type.name}` });
        await ctx.store.refreshDocuments();
        ctx.open("card", card.id);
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
  mount,
  create,
  menuItems,
});
