// Media blocks (spec 12): a card's own pictures, one or a grid, each with its
// caption under it (shown with "Show captions", edited in place).
//
// A block names pictures by their id on the card (`Card.images`); the files are
// the gallery's. A picture from another card is copied onto this one first
// (the server compares a content hash and uses an identical one it already
// holds), so no picture is ever shared between two cards. Removing a picture
// from the block leaves it on the card and in its gallery. One the card no
// longer holds (deleted from the gallery) stays named, drawn as missing, and
// shows again when it comes back from the trash.
import { api, urls } from "../api.js";
import { announce, h, icon, iconButton } from "../dom.js";
import { focusStart, makeEditable, setText } from "../editable.js";
import { openImageViewer } from "../gallery.js";
import { offerUndo } from "../undo.js";
import { openAssetBrowser } from "./assets.js";

export const MAX_MEDIA = 200;   // the server's limit (app/validation.py)
const MAX_CAPTION = 300;        // likewise: longer is refused, never cut

const hasFiles = (event) => [...(event.dataTransfer?.types || [])].includes("Files");
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

// Keys for a block's pictures: the id, and which time it's named (the same
// picture may be named twice in data from elsewhere).
function keysOf(images) {
  const seen = new Map();
  return images.map((image) => {
    const n = (seen.get(image.image_id) || 0) + 1;
    seen.set(image.image_id, n);
    return `${image.image_id}#${n}`;
  });
}

/** Upload files onto the card (the gallery's upload). Returns the new images' ids. */
export async function uploadImages(ctx, files) {
  const url = urls.card(ctx.store.worldId, ctx.cardId);
  const added = [];
  const failed = [];
  for (const file of files) {
    const form = new FormData();
    form.append("file", file);
    try {
      added.push((await api.post(`${url}/images`, form)).id);
    } catch (error) {
      failed.push(`${file.name}: ${error.message}`);
    }
  }
  if (added.length) {
    await ctx.store.refreshCard(ctx.cardId);
    ctx.store.refreshDocuments?.();  // the sidebar's thumbnail, if it became the main image
  }
  if (failed.length) {
    ctx.notify(`Couldn't add ${failed.length === 1 ? "this image" : "these images"}. ${failed.join("; ")}`, { icon: "alert" });
  }
  return added;
}

/**
 * Pictures of any card onto this one: [{ card_id, image_id }] from `fromWorld`.
 * This card's own are used as they are; others are copied (or matched to an
 * identical one this card holds). Returns { ids (null where it failed), failed }.
 */
export async function bringImages(ctx, picks, fromWorld = ctx.store.worldId) {
  const here = ctx.store.worldId;
  const url = urls.card(here, ctx.cardId);
  const ids = [];
  let failed = 0;
  let asked = false;
  for (const pick of picks) {
    if (fromWorld === here && pick.card_id === ctx.cardId) {
      ids.push(pick.image_id);
      continue;
    }
    asked = true;
    try {
      const answer = await api.post(`${url}/images/copy`, { from_card_id: pick.card_id, image_id: pick.image_id, from_world_id: fromWorld });
      ids.push(answer.image.id);
    } catch {
      ids.push(null);
      failed += 1;
    }
  }
  if (asked) {
    await ctx.store.refreshCard(ctx.cardId);
    ctx.store.refreshDocuments?.();
  }
  return { ids, failed };
}

/**
 * A pasted media block, made this card's (spec 10): its pictures copied in when
 * it came from another card. One that can't be had (no longer on the card it
 * was copied from) is left out and counted. Returns { block, left }.
 */
export async function adoptMediaBlock(ctx, found) {
  const block = found.block;
  const images = block.data?.images || [];
  if (!images.length) return { block, left: 0 };
  let kept;
  if (found.world === ctx.store.worldId && found.card === ctx.cardId) {
    const held = new Set((ctx.card()?.images || []).map((image) => image.id));
    kept = images.filter((image) => held.has(image.image_id));
  } else {
    const { ids } = await bringImages(ctx, images.map((image) => ({ card_id: found.card, image_id: image.image_id })), found.world || ctx.store.worldId);
    kept = images.map((image, i) => (ids[i] ? { ...image, image_id: ids[i] } : null)).filter(Boolean);
  }
  return { block: { ...block, data: { ...block.data, images: kept } }, left: images.length - kept.length };
}

export const media = {
  label: "Media", icon: "image",
  mount(ctx) {
    let images = structuredClone(ctx.block.data?.images || []);
    let showCaptions = ctx.block.data?.show_captions !== false;
    let applyNow = null;
    const made = new Map();     // key -> an item's parts
    const grid = h("ul", { class: "blk-media-grid" });
    const empty = h("button", { type: "button", class: "blk-media-empty" }, icon("image", "icon"),
      h("span", { class: "blk-media-empty-text" }, "Click to add media"), h("span", { class: "blk-media-empty-hint" }, "or drop images here"));
    const add = iconButton("plus", "Add images", { class: "icon-button blk-media-add", title: "Add images" });
    const root = h("div", { class: "blk-media" }, grid, empty, add);

    const card = () => ctx.card?.() || null;
    const record = (id) => (card()?.images || []).find((image) => image.id === id) || null;
    const save = (immediate = false) => ctx.change((data) => { data.images = structuredClone(images); }, { immediate });
    const indexOf = (key) => keysOf(images).indexOf(key);

    const append = (given) => {
      // One already in the block (an identical picture matched on the server) isn't added twice.
      const held = new Set(images.map((image) => image.image_id));
      const ids = [...new Set(given)].filter((id) => !held.has(id));
      if (given.length && !ids.length) {
        announce(given.length === 1 ? "That image is already in this block." : "Those images are already in this block.");
        return;
      }
      const room = MAX_MEDIA - images.length;
      const taken = ids.slice(0, Math.max(0, room));
      images.push(...taken.map((id) => ({ image_id: id, caption: "" })));
      if (taken.length) save(true);
      sync();
      if (taken.length < ids.length) ctx.notify(`A media block holds up to ${MAX_MEDIA} images, so ${plural(ids.length - taken.length, "wasn't", "weren't")} added here. They're in the card's images.`);
      if (taken.length) {
        announce(taken.length === 1 ? "Image added." : `${taken.length} images added.`);
        made.get(keysOf(images)[images.length - taken.length])?.open.focus();
      }
    };

    const upload = async (files) => {
      root.classList.add("is-uploading");
      root.setAttribute("aria-busy", "true");
      try {
        const ids = await uploadImages(ctx, files);
        if (ids.length) append(ids);
      } finally {
        root.classList.remove("is-uploading");
        root.removeAttribute("aria-busy");
      }
    };

    const browse = (from) => {
      openAssetBrowser({
        ctx, card: card(), inBlock: new Set(images.map((image) => image.image_id)), room: MAX_MEDIA - images.length,
        returnFocus: from,
        onUpload: (files) => upload(files),
        onChoose: async (picks) => {
          root.setAttribute("aria-busy", "true");
          try {
            const { ids, failed } = await bringImages(ctx, picks);
            append(ids.filter(Boolean));
            if (failed) ctx.notify(`${plural(failed, "image")} couldn't be copied onto this card: ${failed === 1 ? "it's" : "they're"} no longer where ${failed === 1 ? "it was" : "they were"}.`, { icon: "alert" });
          } finally {
            root.removeAttribute("aria-busy");
          }
        },
      });
    };

    const removeAt = (key) => {
      const index = indexOf(key);
      if (index < 0) return;
      const [gone] = images.splice(index, 1);
      save(true);
      sync();
      const keys = keysOf(images);
      (made.get(keys[Math.min(index, keys.length - 1)])?.open || (images.length ? add : empty)).focus();
      offerUndo(ctx.notify, "Removed from the block. It's still in the card's images.", () => {
        images.splice(Math.min(index, images.length), 0, gone);
        save(true);
        sync();
        made.get(keysOf(images)[Math.min(index, images.length - 1)])?.open.focus();
      });
    };

    const openAt = (key) => {
      const shown = () => images.map((image) => {
        const found = record(image.image_id);
        return found ? { ...found, id: found.id, caption: image.caption } : null;
      }).filter(Boolean);
      const start = images[indexOf(key)]?.image_id;
      if (!start || !record(start)) return;
      openImageViewer({
        worldId: ctx.store.worldId, cardId: ctx.cardId, cardTitle: () => card()?.title || "",
        images: shown, start, onClose: (current) => {
          const at = images.findIndex((image) => image.image_id === current);
          (made.get(keysOf(images)[at])?.open || made.get(key)?.open)?.focus();
        },
      });
    };

    const make = (key) => {
      const picture = h("img", { alt: "", draggable: "false", decoding: "async" });
      const missing = h("span", { class: "blk-media-missing" }, icon("alert", "icon small"), h("span", {}, "No longer on this card"));
      const open = h("button", { type: "button", class: "blk-media-open" }, picture);
      const remove = iconButton("trash", "Remove from this block", { class: "icon-button blk-media-remove", title: "Remove from this block. It stays in the card's images." });
      const error = h("p", { class: "form-error blk-media-error", role: "alert" });
      const caption = makeEditable(h("div", { class: "blk-media-caption" }), {
        label: "Caption", placeholder: "Caption",
        onChange: (text) => {
          const index = indexOf(parts.key);
          if (index < 0) return;
          const length = text.trim().length;
          error.textContent = length > MAX_CAPTION ? `Captions can be up to ${MAX_CAPTION} characters, and this one has ${length}. It isn't saved until it's shorter; your text is still here.` : "";
          if (length > MAX_CAPTION) return;
          images[index].caption = text;
          save();
        },
      });
      picture.addEventListener("error", () => {
        if (parts.full && !picture.src.endsWith(parts.full)) { picture.src = parts.full; return; }
        parts.broken = true;
        draw(parts);
      });
      const li = h("li", { class: "blk-media-item", dataset: { item: key } }, open, remove, caption, error);
      const parts = { root: li, key, picture, missing, open, remove, caption, error, src: "" };
      open.addEventListener("click", () => openAt(parts.key));
      remove.addEventListener("click", () => removeAt(parts.key));
      setText(caption, images[indexOf(key)]?.caption || "");
      return parts;
    };

    const draw = (parts) => {
      const index = indexOf(parts.key);
      const image = images[index];
      if (!image) return;
      const found = record(image.image_id);
      const single = images.length === 1;
      const label = `Image ${index + 1} of ${images.length}${image.caption ? `: ${image.caption}` : ""}`;
      if (found && !parts.broken) {
        const thumb = !single;
        const src = urls.image(ctx.store.worldId, ctx.cardId, found.id, thumb);
        parts.full = urls.image(ctx.store.worldId, ctx.cardId, found.id);
        if (parts.src !== src) { parts.src = src; parts.picture.src = src; }
        if (single && found.width && found.height) { parts.picture.width = found.width; parts.picture.height = found.height; }
        else { parts.picture.removeAttribute("width"); parts.picture.removeAttribute("height"); }
        if (parts.open.firstChild !== parts.picture) parts.open.replaceChildren(parts.picture);
        parts.open.disabled = false;
        parts.open.setAttribute("aria-label", `Open ${label}`);
        parts.open.title = "Open larger";
      } else {
        if (parts.open.firstChild !== parts.missing) parts.open.replaceChildren(parts.missing);
        parts.missing.lastChild.textContent = found ? "File missing" : "No longer on this card";
        parts.open.disabled = true;
        parts.open.removeAttribute("title");
        parts.open.setAttribute("aria-label", `${label}. ${found ? "Its file is missing." : "It's no longer on this card."}`);
      }
      parts.root.classList.toggle("is-missing", !found || Boolean(parts.broken));
      parts.remove.setAttribute("aria-label", `Remove image ${index + 1} from this block`);
      parts.caption.hidden = !showCaptions;
      parts.error.hidden = !showCaptions || !parts.error.textContent;
      applyNow?.(parts.caption, image.caption || "");
    };

    const sync = () => {
      const keys = keysOf(images);
      const keep = new Set(keys);
      for (const [key, parts] of made) {
        if (!keep.has(key)) { parts.root.remove(); made.delete(key); }
      }
      keys.forEach((key, index) => {
        let parts = made.get(key);
        if (!parts) { parts = make(key); made.set(key, parts); }
        draw(parts);
        if (grid.children[index] !== parts.root) grid.insertBefore(parts.root, grid.children[index] || null);
      });
      const count = images.length;
      root.dataset.count = count > 2 ? "many" : String(count);
      grid.hidden = !count;
      empty.hidden = Boolean(count);
      add.hidden = !count;
      root.classList.toggle("is-captioned", showCaptions);
    };

    empty.addEventListener("click", () => browse(empty));
    add.addEventListener("click", () => browse(add));
    root.addEventListener("dragover", (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      event.stopPropagation();
      root.classList.add("is-dropping");
    });
    root.addEventListener("dragleave", (event) => {
      if (!root.contains(event.relatedTarget)) root.classList.remove("is-dropping");
    });
    root.addEventListener("drop", (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      event.stopPropagation();  // not the card gallery's drop as well
      root.classList.remove("is-dropping");
      if (event.dataTransfer.files.length) upload([...event.dataTransfer.files]);
    });

    sync();
    return {
      root,
      update(block, apply) {
        if (apply) images = structuredClone(block.data?.images || []);
        showCaptions = block.data?.show_captions !== false;
        applyNow = apply;
        sync();  // the card's pictures too, which change elsewhere
        applyNow = null;
      },
      focus(at = "start") {
        const all = [...made.values()];
        const parts = at === "end" ? all.at(-1) : all[0];
        if (!parts) empty.focus();
        else if (at === "end" && showCaptions) focusStart(parts.caption);
        else parts.open.disabled ? parts.remove.focus() : parts.open.focus();
      },
    };
  },
};
