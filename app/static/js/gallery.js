// A card's attached images (P1): the gallery under its sections. The card's JSON
// holds the list, its order and the hero; files and thumbnails are on the server
// (app/storage/images.py). The hero slot at the top of the card is separate and
// works as it did; this is every image the card has, the hero among them.
//
// Keyboard: each tile is a button that opens the larger view. Alt+Left and
// Alt+Right move it and Delete deletes it, only while the tile itself has focus,
// so the browser's Back shortcut works everywhere else and is blocked only there.
import { api, urls } from "./api.js";
import { dialogShell } from "./dialogs.js";
import { announce, h, icon, iconButton, uid } from "./dom.js";
import { openMenu } from "./menu.js";
import { registerContextMenu } from "./contextmenu.js";
import { restoreFromTrash } from "./trash.js";
import { offerUndo } from "./undo.js";

export const IMAGE_TYPES = "image/png,image/jpeg,image/webp,image/gif";
const MAX_CAPTION = 300;     // the server's limit (storage/images.py): longer is refused, never cut
const CAPTION_SETTLE = 700;  // ms after typing stops before a caption saves
const DRAG_START = 6;        // px the pointer moves before a press becomes a drag

const hasFiles = (event) => [...(event.dataTransfer?.types || [])].includes("Files");
const errorText = (error) => (error.detail?.errors ? Object.values(error.detail.errors)[0] : error.message);
const nameOf = (image) => image.caption || image.original_name || "no caption";
const tooLong = (length) => `Captions can be up to ${MAX_CAPTION} characters, and this one has ${length}. It wasn't saved; your text is still here.`;

export class Gallery {
  constructor(view) {
    this.view = view;
    this.images = [];
    this.items = new Map();     // image id -> the tile's parts
    this.signature = null;
    this.queue = Promise.resolve();  // moves wait their turn, so quick key presses all count
    this.input = h("input", { type: "file", accept: IMAGE_TYPES, multiple: true, hidden: true, tabindex: "-1" });
    this.addButton = h("button", { type: "button", class: "button ghost gallery-add" }, icon("image", "icon small"), "Add images");
    this.heading = h("h3", { id: uid("gl-") });
    this.hint = h("p", { id: uid("gl-"), class: "visually-hidden" },
      "Enter opens the image larger. Alt+Left and Alt+Right move it. Delete deletes it, with Undo.");
    this.list = h("ul", { class: "gallery-list" });
    // Right-click an image: its options. The gallery's background is the card's.
    registerContextMenu(this.list, (target) => {
      const item = this.items.get(target.closest(".gallery-item")?.dataset.image);
      return item ? { target: item.root, focus: item.button, open: (options) => this.openOptions(item, options) } : null;
    });
    this.root = h("section", { class: "gallery", "aria-labelledby": this.heading.id },
      h("div", { class: "gallery-head" }, this.heading, this.addButton), this.hint, this.list, this.input);

    this.addButton.addEventListener("click", () => this.input.click());
    this.input.addEventListener("change", () => {
      const files = [...this.input.files];
      this.input.value = "";
      if (files.length) this.upload(files);
    });
    this.root.addEventListener("dragover", (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      this.root.classList.add("is-dropping");
    });
    this.root.addEventListener("dragleave", (event) => {
      if (!this.root.contains(event.relatedTarget)) this.root.classList.remove("is-dropping");
    });
    this.root.addEventListener("drop", (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      this.root.classList.remove("is-dropping");
      if (event.dataTransfer.files.length) this.upload([...event.dataTransfer.files]);
    });
    // Leaving the page: what's typed goes now, in a request that outlives the page.
    this.onHidden = () => {
      if (document.visibilityState === "hidden") this.flushCaptions({ leaving: true });
    };
    this.onPageHide = () => this.flushCaptions({ leaving: true });
    document.addEventListener("visibilitychange", this.onHidden);
    window.addEventListener("pagehide", this.onPageHide);
  }

  get ctx() { return this.view.ctx; }
  get cardUrl() { return urls.card(this.ctx.store.worldId, this.view.id); }
  get ids() { return this.images.map((image) => image.id); }

  destroy() {
    this.flushCaptions({ leaving: true });
    this.endDrag(false);
    for (const item of this.items.values()) clearTimeout(item.timer);
    document.removeEventListener("visibilitychange", this.onHidden);
    window.removeEventListener("pagehide", this.onPageHide);
  }

  // --- drawing: tiles are kept by id, so a save never moves focus or the caret ---

  update(card) {
    this.card = card;
    this.images = card.images || [];
    const signature = JSON.stringify([card.hero_image, this.images.map((i) => [i.id, i.caption])]);
    if (signature === this.signature) return;
    this.signature = signature;
    const focused = document.activeElement;
    const count = this.images.length;
    this.root.classList.toggle("is-empty", !count);
    this.heading.textContent = `Images (${count})`;
    this.heading.hidden = !count;
    const wanted = new Set(this.ids);
    for (const [id, item] of this.items) {
      if (!wanted.has(id)) {
        clearTimeout(item.timer);
        item.root.remove();
        this.items.delete(id);
      }
    }
    this.images.forEach((image, index) => {
      const item = this.items.get(image.id) || this.tile(image);
      this.paint(item, image, index, count);
      if (this.list.children[index] !== item.root) this.list.insertBefore(item.root, this.list.children[index] || null);
    });
    // Moving a node drops its focus; the person's place stays where it was.
    if (focused && focused !== document.activeElement && this.list.contains(focused)) focused.focus();
  }

  tile(image) {
    const item = { id: image.id, saved: image.caption, dirty: false, timer: null, sending: null };
    const thumb = h("img", { src: urls.image(this.ctx.store.worldId, this.view.id, image.id, true),
      alt: "", draggable: "false", loading: "lazy", decoding: "async" });
    // An older image may have no thumbnail: try the file itself, then say it's missing.
    thumb.addEventListener("error", () => {
      const full = urls.image(this.ctx.store.worldId, this.view.id, image.id);
      if (!thumb.src.endsWith(full)) {
        thumb.src = full;
        return;
      }
      item.missing = true;
      item.button.classList.add("is-missing");
      item.button.replaceChildren(icon("alert", "icon"), h("span", {}, "File missing"));
      this.label(item);
    });
    item.button = h("button", { type: "button", class: "gallery-tile", "aria-describedby": this.hint.id,
      "aria-keyshortcuts": "Alt+ArrowLeft Alt+ArrowRight Delete", title: "Open larger. Alt+Left or Alt+Right moves it." }, thumb);
    item.main = h("span", { class: "gallery-main" }, "Main image");
    item.more = iconButton("more", "Image options", { class: "icon-button gallery-more", "aria-haspopup": "menu" });
    item.caption = h("textarea", { class: "gallery-caption", rows: 1, placeholder: "Add a caption", spellcheck: "true" });
    item.error = h("p", { class: "form-error gallery-error", role: "alert" });
    item.root = h("li", { class: "gallery-item", dataset: { image: image.id } },
      item.button, h("div", { class: "gallery-tools" }, item.main, item.more), item.caption, item.error);
    item.caption.value = image.caption;

    item.button.addEventListener("click", () => {
      if (this.justDragged) {
        this.justDragged = false;
        return;
      }
      this.openViewer(item.id);
    });
    item.button.addEventListener("keydown", (event) => this.onTileKey(event, item));
    item.button.addEventListener("pointerdown", (event) => this.onPointerDown(event, item));
    item.more.addEventListener("click", () => this.openOptions(item));
    item.caption.addEventListener("input", () => this.onCaptionInput(item));
    item.caption.addEventListener("blur", () => {
      // A caption that changed elsewhere while this field had focus shows now.
      if (!item.dirty && item.caption.value !== item.image.caption) item.caption.value = item.image.caption;
      this.saveCaption(item, { said: true });
    });
    item.caption.addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      event.preventDefault();  // a caption is one paragraph
      this.saveCaption(item, { said: true });
    });
    this.items.set(image.id, item);
    return item;
  }

  paint(item, image, index, count) {
    item.position = index + 1;
    item.count = count;
    item.image = image;
    const main = this.card.hero_image === image.id;
    item.main.hidden = !main;
    item.root.classList.toggle("is-main", main);
    item.more.setAttribute("aria-label", `Options for image ${index + 1}`);
    item.more.title = `Options for image ${index + 1}`;
    item.caption.setAttribute("aria-label", `Caption for image ${index + 1} of ${count}`);
    item.saved = item.dirty ? item.saved : image.caption;
    // What's being typed stays until it's saved; a caption from elsewhere shows after.
    if (!item.dirty && document.activeElement !== item.caption && item.caption.value !== image.caption) {
      item.caption.value = image.caption;
    }
    this.label(item);
  }

  label(item) {
    const { image, position, count } = item;
    const main = this.card.hero_image === image.id ? ", main image" : "";
    const missing = item.missing ? ", its file is missing" : "";
    item.button.setAttribute("aria-label", `Image ${position} of ${count}${main}${missing}: ${nameOf(image)}`);
  }

  // --- keys on a tile: only here does Alt+Left or Alt+Right mean anything ---

  onTileKey(event, item) {
    const plain = !event.ctrlKey && !event.metaKey && !event.shiftKey;
    if (event.altKey && plain && (event.key === "ArrowLeft" || event.key === "ArrowRight")) {
      // Always, even at the ends of the list: this is what keeps the browser from going Back.
      event.preventDefault();
      event.stopPropagation();
      this.move(item.id, event.key === "ArrowLeft" ? -1 : 1);
    } else if (event.key === "Delete" && plain && !event.altKey) {
      event.preventDefault();
      this.remove(item.id);
    } else if (event.key === "ContextMenu" || (event.key === "F10" && event.shiftKey)) {
      event.preventDefault();
      this.openOptions(item);
    }
  }

  openOptions(item, options = {}) {
    const { position, count } = item;
    const main = this.card.hero_image === item.id;
    openMenu(item.more, [
      { label: "Open larger", icon: "maximize", onSelect: () => this.openViewer(item.id) },
      { label: main ? "This is the main image" : "Set as main image", icon: "star", disabled: main, onSelect: () => this.setMain(item.id) },
      { separator: true },
      { label: "Move earlier", icon: "arrow-left", disabled: position === 1, onSelect: () => this.move(item.id, -1) },
      { label: "Move later", icon: "chevron-right", disabled: position === count, onSelect: () => this.move(item.id, 1) },
      { separator: true },
      { label: "Delete image", icon: "trash", danger: true, onSelect: () => this.remove(item.id) },
    ], { label: `Options for image ${position}`, ...options });
  }

  publish(card) {
    this.ctx.store.setCard(card, "server");
  }

  // --- moving ---

  move(id, by) {
    this.queue = this.queue.then(() => this.moveNow(id, by)).catch(() => {});
    return this.queue;
  }

  async moveNow(id, by) {
    const ids = this.ids;
    const from = ids.indexOf(id);
    if (from < 0) return;
    const to = from + by;
    if (to < 0 || to >= ids.length) {
      announce(to < 0 ? "It's already the first image." : "It's already the last image.");
      return;
    }
    ids.splice(to, 0, ids.splice(from, 1)[0]);
    await this.saveOrder(ids, to);
  }

  async saveOrder(ids, at) {
    try {
      this.publish(await api.put(`${this.cardUrl}/images/order`, { ids }));
      announce(`Moved to position ${at + 1} of ${ids.length}.`);
    } catch (error) {
      if (error.status === 409 && error.detail?.card) {
        this.publish(error.detail.card);
        this.ctx.notify("The images changed in another window, so it didn't move. Look again and try once more.");
      } else {
        this.ctx.notify(`Couldn't move the image. ${errorText(error)}`);
      }
    }
  }

  // Dragging a tile: a marker shows where it lands; Escape cancels.
  onPointerDown(event, item) {
    if (event.button !== 0 || this.images.length < 2) return;
    const start = { x: event.clientX, y: event.clientY };
    const moved = (e) => {
      if (this.drag) return this.dragTo(e);
      if (Math.hypot(e.clientX - start.x, e.clientY - start.y) < DRAG_START) return undefined;
      return this.startDrag(item, e);
    };
    const up = () => this.endDrag(true);
    const key = (e) => {
      if (e.key !== "Escape" || !this.drag) return;
      e.preventDefault();
      e.stopPropagation();
      this.endDrag(false);
      announce("Move cancelled.");
    };
    this.dragListeners = { moved, up, key };
    window.addEventListener("pointermove", moved);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
    window.addEventListener("keydown", key, true);
  }

  startDrag(item, event) {
    const rect = item.button.getBoundingClientRect();
    const ghost = item.button.cloneNode(true);
    ghost.classList.add("gallery-ghost");
    ghost.setAttribute("aria-hidden", "true");
    ghost.removeAttribute("aria-describedby");
    ghost.style.width = `${rect.width}px`;
    ghost.style.height = `${rect.height}px`;
    document.body.append(ghost);
    item.root.classList.add("is-dragged");
    this.drag = { item, ghost, offset: { x: event.clientX - rect.left, y: event.clientY - rect.top }, at: null };
    this.dragTo(event);
  }

  dragTo(event) {
    const { drag } = this;
    drag.ghost.style.transform = `translate(${event.clientX - drag.offset.x}px, ${event.clientY - drag.offset.y}px)`;
    // The tile nearest the pointer; before or after it, by which half it's over.
    let best = null;
    let bestDistance = Infinity;
    for (const item of this.items.values()) {
      const r = item.button.getBoundingClientRect();
      const distance = Math.hypot(event.clientX - (r.left + r.width / 2), event.clientY - (r.top + r.height / 2));
      if (distance < bestDistance) {
        bestDistance = distance;
        best = { item, after: event.clientX > r.left + r.width / 2 };
      }
    }
    this.clearMarker();
    drag.at = best;
    if (best) best.item.root.classList.add(best.after ? "is-drop-after" : "is-drop-before");
  }

  clearMarker() {
    for (const item of this.items.values()) item.root.classList.remove("is-drop-before", "is-drop-after");
  }

  endDrag(commit) {
    const listeners = this.dragListeners;
    if (listeners) {
      window.removeEventListener("pointermove", listeners.moved);
      window.removeEventListener("pointerup", listeners.up);
      window.removeEventListener("pointercancel", listeners.up);
      window.removeEventListener("keydown", listeners.key, true);
      this.dragListeners = null;
    }
    const { drag } = this;
    if (!drag) return;
    this.drag = null;
    drag.ghost.remove();
    drag.item.root.classList.remove("is-dragged");
    this.clearMarker();
    this.justDragged = true;  // the click that ends the press isn't an open
    setTimeout(() => { this.justDragged = false; }, 0);
    if (!commit || !drag.at) return;
    const ids = this.ids.filter((id) => id !== drag.item.id);
    const target = ids.indexOf(drag.at.item.id);
    const to = target < 0 ? this.ids.indexOf(drag.item.id) : target + (drag.at.after ? 1 : 0);
    ids.splice(to, 0, drag.item.id);
    if (ids.join() === this.ids.join()) return;
    this.queue = this.queue.then(() => this.saveOrder(ids, to)).catch(() => {});
    drag.item.button.focus();
  }

  // --- the main image ---

  async setMain(id) {
    try {
      this.publish(await api.put(`${this.cardUrl}/hero`, { image_id: id }));
      await this.ctx.store.refreshDocuments();  // sidebar thumbnail
      announce(`Image ${this.items.get(id)?.position} is now the main image.`);
    } catch (error) {
      this.ctx.notify(`Couldn't set the main image. ${errorText(error)}`);
    }
  }

  // --- captions ---

  onCaptionInput(item) {
    item.dirty = true;
    clearTimeout(item.timer);
    const length = item.caption.value.trim().length;
    if (length > MAX_CAPTION) {
      this.showCaptionError(item, tooLong(length));
      return;
    }
    this.showCaptionError(item, "");
    item.timer = setTimeout(() => this.saveCaption(item), CAPTION_SETTLE);
  }

  showCaptionError(item, message) {
    if (item.error.textContent !== message) item.error.textContent = message;
    if (message) item.caption.setAttribute("aria-invalid", "true");
    else item.caption.removeAttribute("aria-invalid");
  }

  // One request at a time per caption; what's typed during one goes after it. A
  // refused or failed save keeps the text in the field and says so.
  async saveCaption(item, { said = false } = {}) {
    clearTimeout(item.timer);
    if (!item.dirty) return;
    const text = item.caption.value.trim();
    if (text.length > MAX_CAPTION) {
      this.showCaptionError(item, tooLong(text.length));
      return;
    }
    if (item.sending) {
      await item.sending;
      this.saveCaption(item, { said });
      return;
    }
    item.sending = api.patch(`${this.cardUrl}/images/${encodeURIComponent(item.id)}`, { caption: text });
    try {
      const card = await item.sending;
      item.saved = text;
      item.dirty = item.caption.value.trim() !== text;
      this.showCaptionError(item, "");
      this.publish(card);
      if (said) announce(text ? "Caption saved." : "Caption removed.");
    } catch (error) {
      this.showCaptionError(item, `${errorText(error)}${error.status === 422 ? " Your text is still here." : " It wasn't saved; your text is still here."}`);
    } finally {
      item.sending = null;
    }
  }

  flushCaptions({ leaving = false } = {}) {
    for (const item of this.items.values()) {
      if (!item.dirty || item.caption.value.trim().length > MAX_CAPTION) continue;
      clearTimeout(item.timer);
      if (leaving) {
        // No answer will be read: the page is going. keepalive lets the request finish.
        fetch(`${this.cardUrl}/images/${encodeURIComponent(item.id)}`, {
          method: "PATCH", headers: { "Content-Type": "application/json" }, keepalive: true,
          body: JSON.stringify({ caption: item.caption.value.trim() }),
        }).catch(() => {});
        item.dirty = false;
      } else {
        this.saveCaption(item);
      }
    }
  }

  // --- adding ---

  async upload(files) {
    const { store } = this.ctx;
    this.root.classList.add("is-uploading");
    this.root.setAttribute("aria-busy", "true");
    let added = 0;
    const failed = [];
    for (const file of files) {
      const form = new FormData();
      form.append("file", file);
      try {
        await api.post(`${this.cardUrl}/images`, form);
        added += 1;
      } catch (error) {
        failed.push(`${file.name}: ${error.message}`);
      }
    }
    this.root.classList.remove("is-uploading");
    this.root.removeAttribute("aria-busy");
    if (added) {
      await store.refreshCard(this.view.id);
      await store.refreshDocuments();  // sidebar thumbnail, if it became the main image
      announce(added === 1 ? "One image added." : `${added} images added.`);
    }
    if (failed.length) {
      this.ctx.notify(`Couldn't add ${failed.length === 1 ? "this image" : "these images"}. ${failed.join("; ")}`, { icon: "alert" });
    }
  }

  // --- deleting: to the trash, with Undo ---

  async remove(id) {
    const { ctx } = this;
    const position = this.items.get(id)?.position || 1;  // focus goes to whatever takes its place
    const item = this.items.get(id);
    if (!item) return;
    await this.saveCaption(item);  // the trash keeps the caption as it was typed
    try {
      const { card, trash } = await api.delete(`${this.cardUrl}/images/${encodeURIComponent(id)}`);
      this.publish(card);
      await ctx.store.refreshDocuments();
      const next = this.images[Math.min(position - 1, this.images.length - 1)];
      (next ? this.items.get(next.id).button : this.addButton).focus();
      offerUndo(ctx.notify, "Image deleted.", async () => {
        try {
          await restoreFromTrash(ctx, trash);
          await ctx.store.refreshCard(this.view.id);
          this.items.get(id)?.button.focus();
        } catch (error) {
          ctx.notify(`Couldn't bring the image back. ${error.message}`);
        }
      });
    } catch (error) {
      ctx.notify(`Couldn't delete the image. ${errorText(error)}`);
    }
  }

  // --- the larger view ---

  openViewer(id) {
    openImageViewer({ worldId: this.ctx.store.worldId, cardId: this.view.id, cardTitle: () => this.card.title,
      images: () => this.images, start: id, onClose: (current) => this.items.get(current)?.button.focus() });
  }
}

/**
 * The larger view of a card's pictures: one at a time, Previous / Next (and the
 * arrow keys) through `images()`, live. `onClose(id)` gets the last one shown.
 * Shared by the gallery and media blocks (spec 12).
 */
export function openImageViewer({ worldId, cardId, cardTitle, images, start, onClose }) {
  const ids = () => images().map((image) => image.id);
  let current = start;
  const dialog = dialogShell("Image");
  dialog.classList.add("gallery-viewer");
  const title = dialog.querySelector("h2");
  const missing = h("p", { class: "dialog-message", hidden: true }, "This image's file is missing.");
  const picture = h("img", { class: "gallery-viewer-image", alt: "" });
  const caption = h("p", { class: "gallery-viewer-caption" });
  const previous = h("button", { type: "button", class: "button ghost" }, icon("arrow-left", "icon small"), "Previous");
  const next = h("button", { type: "button", class: "button ghost" }, "Next", icon("chevron-right", "icon small"));
  picture.addEventListener("error", () => {
    picture.hidden = true;
    missing.hidden = false;
  });
  const show = (speak) => {
    const index = ids().indexOf(current);
    if (index < 0) {
      dialog.close("");
      return;
    }
    const image = images()[index];
    const place = `Image ${index + 1} of ${images().length}`;
    title.textContent = place;
    picture.hidden = false;
    missing.hidden = true;
    picture.alt = image.caption || image.original_name || `${place} of ${cardTitle()}`;
    if (image.width && image.height) {
      picture.width = image.width;
      picture.height = image.height;
    }
    picture.src = urls.image(worldId, cardId, image.id);
    caption.textContent = image.caption;
    caption.hidden = !image.caption;
    previous.disabled = index === 0;
    next.disabled = index === images().length - 1;
    if (speak) announce(`${place}. ${image.caption || "No caption."}`);
  };
  const step = (by) => {
    const to = images()[ids().indexOf(current) + by];
    if (!to) return;
    current = to.id;
    show(true);
    // A button that has just been disabled would drop focus out of the dialog.
    if ((by < 0 ? previous : next).disabled) (by < 0 ? next : previous).focus();
  };
  previous.addEventListener("click", () => step(-1));
  next.addEventListener("click", () => step(1));
  dialog.addEventListener("keydown", (event) => {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    if (event.key === "ArrowLeft") { event.preventDefault(); step(-1); }
    if (event.key === "ArrowRight") { event.preventDefault(); step(1); }
  });
  dialog.append(h("div", { class: "dialog-body gallery-viewer-body" }, picture, missing, caption,
    h("div", { class: "dialog-foot gallery-viewer-foot" }, previous, next)));
  dialog.addEventListener("close", () => {
    // Back to the tile of the image last shown, not the one it opened from.
    setTimeout(() => onClose?.(current), 0);
  });
  document.body.append(dialog);
  dialog.showModal();
  show(false);
  (next.disabled ? (previous.disabled ? dialog.querySelector(".dialog-close") : previous) : next).focus();
}
