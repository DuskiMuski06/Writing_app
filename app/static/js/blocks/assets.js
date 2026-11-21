// The asset browser (spec 12): pictures to put in a media block.
//   "This card"   the card's own images (its gallery).
//   "This world"  every card's images, grouped by card, with a search by card name.
//   Upload        files, through the gallery's upload (its types and size limits);
//                 dropping files on the dialog does the same.
// Tiles are toggle buttons: pick several, then "Add". A picture already in the
// block can't be picked again. Choosing another card's picture copies it onto
// this card (media.js bringImages), so the cards stay independent.
import { api, urls } from "../api.js";
import { dialogShell } from "../dialogs.js";
import { announce, fold, h, icon, typeIcon, toneStyle, uid } from "../dom.js";
import { IMAGE_TYPES } from "../gallery.js";

const hasFiles = (event) => [...(event.dataTransfer?.types || [])].includes("Files");
const keyOf = (cardId, imageId) => `${cardId}/${imageId}`;
const nameOf = (image) => image.caption || image.original_name || "";

/**
 * onChoose([{ card_id, image_id }]) with the pictures picked, in the order picked;
 * onUpload(files). `inBlock`: ids of this card's pictures the block holds already.
 * `room`: how many more the block takes.
 */
export function openAssetBrowser({ ctx, card, inBlock = new Set(), room = Infinity, returnFocus, onChoose, onUpload }) {
  const worldId = ctx.store.worldId;
  const picked = [];                       // keys, in the order picked
  const tiles = new Map();                 // key -> [tile buttons] (a picture can show in both tabs)
  const dialog = dialogShell("Add media");
  dialog.classList.add("asset-browser");
  let chosen = false;

  const input = h("input", { type: "file", accept: IMAGE_TYPES, multiple: true, hidden: true, tabindex: "-1" });
  const uploadButton = h("button", { type: "button", class: "button ghost asset-upload" }, icon("upload", "icon small"), "Upload…");
  const tabs = [
    { id: "card", label: "This card" },
    { id: "world", label: "This world" },
  ].map((tab) => {
    const button = h("button", { type: "button", role: "tab", id: uid("at-"), class: "asset-tab", "aria-selected": "false", tabindex: "-1" }, tab.label);
    const panel = h("div", { role: "tabpanel", class: "asset-panel", "aria-labelledby": button.id, tabindex: "0", hidden: true });
    return { ...tab, button, panel, drawn: false };
  });
  const tablist = h("div", { role: "tablist", class: "asset-tabs", "aria-label": "Where the pictures are" }, ...tabs.map((t) => t.button));
  const status = h("p", { class: "asset-status", "aria-live": "polite" });
  const addButton = h("button", { type: "button", class: "button primary", disabled: true }, "Add");
  const cancel = h("button", { type: "button", class: "button ghost" }, "Cancel");
  const hint = h("p", { class: "asset-hint" }, "Pictures from another card are copied onto this one, so each card keeps its own.");

  dialog.append(h("div", { class: "dialog-body asset-body" },
    h("div", { class: "asset-top" }, tablist, uploadButton, input),
    ...tabs.map((t) => t.panel),
    hint,
    h("div", { class: "dialog-foot asset-foot" }, status, cancel, addButton)));

  const refresh = () => {
    for (const [key, buttons] of tiles) {
      const on = picked.includes(key);
      for (const b of buttons) b.setAttribute("aria-pressed", String(on));
    }
    const n = picked.length;
    addButton.disabled = !n;
    addButton.textContent = n > 1 ? `Add ${n} images` : n ? "Add 1 image" : "Add";
    status.textContent = n ? `${n} picked` : "";
  };

  const tile = (cardId, image) => {
    const key = keyOf(cardId, image.id);
    const taken = cardId === card?.id && inBlock.has(image.id);
    const name = nameOf(image);
    const button = h("button", {
      type: "button", class: "asset-tile", "aria-pressed": "false",
      "aria-label": `${name || "Image"}${taken ? ", already in this block" : ""}`,
      title: taken ? "Already in this block" : name || "Pick this image",
    }, h("img", { src: urls.image(worldId, cardId, image.id, true), alt: "", loading: "lazy", decoding: "async", draggable: "false" }),
    taken ? h("span", { class: "asset-taken" }, icon("check", "icon small"), "In this block") : null);
    if (taken) button.setAttribute("aria-disabled", "true");
    button.addEventListener("click", () => {
      if (taken) return;
      const at = picked.indexOf(key);
      if (at >= 0) picked.splice(at, 1);
      else if (picked.length >= room) {
        announce(`The block takes ${room} more at most.`);
        return;
      } else picked.push(key);
      refresh();
    });
    // A double-click adds that one picture now.
    button.addEventListener("dblclick", () => {
      if (taken) return;
      if (!picked.includes(key)) picked.push(key);
      choose();
    });
    if (!tiles.has(key)) tiles.set(key, []);
    tiles.get(key).push(button);
    return h("li", { class: "asset-item" }, button);
  };

  const grid = (cardId, images) => h("ul", { class: "asset-grid" }, images.map((image) => tile(cardId, image)));

  const drawCard = (panel) => {
    const images = card?.images || [];
    panel.replaceChildren(images.length ? grid(card.id, images)
      : h("p", { class: "asset-empty" }, "This card has no images yet. Upload some, or pick from another card in “This world”."));
  };

  const drawWorld = async (panel) => {
    panel.replaceChildren(h("p", { class: "asset-empty" }, "Loading…"));
    panel.setAttribute("aria-busy", "true");
    let cards;
    try {
      cards = (await api.get(`/api/worlds/${encodeURIComponent(worldId)}/images`)).cards;
    } catch (error) {
      panel.replaceChildren(h("p", { class: "form-error" }, `Couldn't list the world's images. ${error.message}`));
      return;
    } finally {
      panel.removeAttribute("aria-busy");
    }
    if (!cards.length) {
      panel.replaceChildren(h("p", { class: "asset-empty" }, "No card in this world has images yet."));
      return;
    }
    const search = h("input", { type: "search", class: "input asset-search", placeholder: "Search by card name", "aria-label": "Search by card name", autocomplete: "off" });
    const none = h("p", { class: "asset-empty", hidden: true }, "No card by that name has images.");
    const groups = cards.map((entry) => {
      const type = ctx.store.cardType?.(entry.type);
      const chip = h("span", { class: "asset-card-type", style: type ? toneStyle(type) : null }, typeIcon(type, "icon small"));
      const heading = h("h3", { class: "asset-card" }, chip, h("span", {}, entry.title), entry.card_id === card?.id ? h("span", { class: "asset-this" }, "(this card)") : null);
      const root = h("section", { class: "asset-group" }, heading, grid(entry.card_id, entry.images));
      return { root, key: fold(entry.title) };
    });
    search.addEventListener("input", () => {
      const needle = fold(search.value.trim());
      let shown = 0;
      for (const group of groups) {
        group.root.hidden = Boolean(needle) && !group.key.includes(needle);
        if (!group.root.hidden) shown += 1;
      }
      none.hidden = shown > 0;
    });
    panel.replaceChildren(search, none, ...groups.map((g) => g.root));
    refresh();
  };

  const select = (tab, focus = false) => {
    for (const t of tabs) {
      const on = t === tab;
      t.button.setAttribute("aria-selected", String(on));
      t.button.tabIndex = on ? 0 : -1;
      t.panel.hidden = !on;
    }
    if (!tab.drawn) {
      tab.drawn = true;
      if (tab.id === "card") drawCard(tab.panel);
      else drawWorld(tab.panel);
      refresh();
    }
    if (focus) tab.button.focus();
  };

  tablist.addEventListener("keydown", (event) => {
    const at = tabs.findIndex((t) => t.button === document.activeElement);
    if (at < 0) return;
    const to = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: tabs.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    select(tabs[(to + tabs.length) % tabs.length], true);
  });
  for (const t of tabs) t.button.addEventListener("click", () => select(t));

  const choose = () => {
    if (!picked.length) return;
    chosen = true;
    const picks = picked.map((key) => {
      const cut = key.lastIndexOf("/");
      return { card_id: key.slice(0, cut), image_id: key.slice(cut + 1) };
    });
    dialog.close("");
    onChoose(picks);
  };
  const upload = (files) => {
    if (!files.length) return;
    chosen = true;
    dialog.close("");
    onUpload(files);
  };

  addButton.addEventListener("click", choose);
  cancel.addEventListener("click", () => dialog.close(""));
  uploadButton.addEventListener("click", () => input.click());
  input.addEventListener("change", () => {
    const files = [...input.files];
    input.value = "";
    upload(files);
  });
  dialog.addEventListener("dragover", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    dialog.classList.add("is-dropping");
  });
  dialog.addEventListener("dragleave", (event) => {
    if (!dialog.contains(event.relatedTarget)) dialog.classList.remove("is-dropping");
  });
  dialog.addEventListener("drop", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    dialog.classList.remove("is-dropping");
    upload([...event.dataTransfer.files]);
  });
  dialog.addEventListener("close", () => {
    if (!chosen) setTimeout(() => returnFocus?.focus?.(), 0);
  });

  document.body.append(dialog);
  dialog.showModal();
  // A card with no pictures of its own starts on "This world".
  select((card?.images || []).length ? tabs[0] : tabs[1], true);
  return dialog;
}
