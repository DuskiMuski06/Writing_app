// The card body as rows of blocks (spec 8-11): drawn, edited, moved, resized.
//
// The editor owns no data: it reads `view.card.body` (the session's copy, with
// unsaved edits) and every change goes through session.edit("body", ...), so a
// card pane and a block pane showing the same card (spec 9, "Open in panel")
// stay in step through their shared session. Every element is built once and
// updated in place; a node is only moved when it's out of place, so typing never
// loses the caret to a redraw.
//
//   frame: drag handle (drag to move; click for the menu; Alt+arrows move;
//          Ctrl+C / Ctrl+V copy and paste), the title (hidden with "Hide title
//          bar"), then on hover and focus: delete, ⋮ (the menu), collapse.
//   rows:  up to 3 blocks side by side; the divider between two resizes them
//          (snaps at 1/3, 1/2, 2/3; double-click evens them; arrows step 5%).
//          Under about 640px of width rows stack (CSS container query).
//   the quick-add bar at the end: Paste block, then a button per kind; what
//          doesn't fit goes behind "More".
// `only`: a block id, for the block pane: just that block, no rows or bar.
import { announce, h, icon, iconButton } from "../dom.js";
import { makeEditable, setText, focusStart } from "../editable.js";
import { watch as detectWords } from "../detect.js";
import { offerUndo } from "../undo.js";
import { optionToneStyle, TONE_KEYS } from "../pickers.js";
import { copyBlock, pasteBlock, hasBlock, clipboardEvents } from "./clipboard.js";
import { adoptMediaBlock } from "./media.js";
import { EMBED_KINDS, HEIGHT as EMBED_HEIGHT, openEmbedPicker } from "./embed.js";
import { applyTemplate, openTemplateMenu, templatesFor } from "./templates.js";
import { openPopMenu } from "./popmenu.js";
import { kindLabel, kindOf, KINDS, OFFERED } from "./kinds.js";
import * as ops from "./ops.js";

const NARROW = 640;           // px of body width under which rows stack (matches the CSS)
const DRAG_START = 4;         // px the pointer moves before a press on the handle becomes a drag
const TITLE_SIZES = [1, 2, 3];
const TONE_PROPS = ["--tone", "--tone-ui", "--tone-text"];

const blockName = (block) => (block.title || "").trim()
  || (block.kind === "embed" ? EMBED_KINDS[block.data?.doc_kind]?.label || "Embed" : kindLabel(block.kind));

export class BodyEditor {
  constructor(view, { only = null } = {}) {
    this.view = view;
    this.only = only;
    this.blockEls = new Map();   // block id -> frame parts
    this.rowEls = new Map();     // row id -> { root, dividers: [] }
    this.root = h("div", { class: "sections card-body" });
    this.dropLine = h("div", { class: "block-drop", hidden: true, "aria-hidden": "true" });
    this.el = h("div", { class: `card-body-wrap${only ? " is-single" : ""}` }, this.root, this.dropLine);
    this.missing = null;
    if (!only) this.buildBar();
  }

  get ctx() { return this.view.ctx; }
  get body() { return this.view.card?.body || []; }

  // --- saving ---

  // Replace the body; `focus` (a block id) is focused once it's drawn.
  commit(body, { immediate = true, focus = null, where = "title" } = {}) {
    if (!body) return false;
    this.view.session.edit("body", body, this.view, { immediate });
    this.sync(null);
    if (focus) this.focusBlock(focus, where);
    return true;
  }

  changeBlock(id, change, { immediate = false } = {}) {
    const body = ops.updateBlock(this.body, id, change);
    if (!body) return;
    this.view.session.edit("body", body, this.view, { immediate });
  }

  // --- drawing ---

  // Bring the DOM up to date with the body. `apply(el, text)` sets text where
  // the user isn't typing; null for the view's own edits (text is left alone).
  sync(apply) {
    const body = this.body;
    let rows = body;
    if (this.only) {
      const block = ops.findBlock(body, this.only);
      rows = block ? [{ id: "only", blocks: [block], widths: [1] }] : [];
      this.showMissing(!block);
    }
    const seen = new Set();
    const wantedRows = rows.map((row) => {
      let parts = this.rowEls.get(row.id);
      if (!parts) {
        parts = { root: h("div", { class: "body-row", dataset: { row: row.id } }), dividers: [] };
        this.rowEls.set(row.id, parts);
      }
      this.drawRow(parts, row, apply, seen);
      return parts.root;
    });
    for (const [id, parts] of this.rowEls) {
      if (!rows.some((row) => row.id === id)) { parts.root.remove(); this.rowEls.delete(id); }
    }
    place(this.root, wantedRows);
    for (const [id, parts] of this.blockEls) {
      if (!seen.has(id)) { parts.content.destroy?.(); parts.root.remove(); this.blockEls.delete(id); }
    }
    // Watched once in the page: the word engine forgets what isn't connected.
    for (const parts of this.blockEls.values()) {
      if (!parts.titleWatched && parts.root.isConnected) {
        parts.titleWatched = true;
        detectWords(parts.title, { card: this.view.id, shortField: true });
      }
    }
    const empty = !body.some((row) => (row.blocks || []).length);
    this.view.root?.classList.toggle("has-no-sections", empty);
    if (this.start) this.start.hidden = !empty;
    this.drawGuided(empty);
    this.refreshPaste();
  }

  drawRow(parts, row, apply, seen) {
    const blocks = row.blocks || [];
    const widths = ops.fitWidths(row.widths, blocks.length);
    const wanted = [];
    blocks.forEach((block, index) => {
      if (index > 0) wanted.push(this.divider(parts, row, index - 1, widths).root);
      let frame = this.blockEls.get(block.id);
      if (frame && frame.kind !== block.kind) { frame.content.destroy?.(); frame.root.remove(); frame = null; }
      if (!frame) {
        frame = this.frame(block);
        this.blockEls.set(block.id, frame);
      } else {
        this.drawFrame(frame, block, apply);
        frame.content.update(block, apply);
      }
      frame.rowId = row.id;
      seen.add(block.id);
      wanted.push(frame.root);
    });
    parts.dividers.length = Math.max(0, blocks.length - 1);
    place(parts.root, wanted);
    parts.root.classList.toggle("is-shared", blocks.length > 1);
    parts.root.style.gridTemplateColumns = widths.map((w) => `minmax(0, ${w.toFixed(4)}fr)`).join(" var(--block-gutter) ");
  }

  frame(block) {
    const name = () => blockName(this.blockOf(block.id) || block);
    const handle = h("button", { type: "button", class: "block-handle", "aria-haspopup": "menu", "aria-expanded": "false" }, icon("grip", "icon small"));
    const title = makeEditable(h("span", { class: "section-heading-text" }), {
      label: `${kindLabel(block.kind)} title`,
      placeholder: block.kind === "text" ? "Heading" : kindLabel(block.kind),
      onChange: (text) => this.changeBlock(block.id, (b) => { b.title = text; }),
      onEnter: () => this.focusBlock(block.id, "content"),
    });
    const heading = h("h2", { class: "section-heading block-title" }, title);
    const remove = iconButton("trash", "Delete block", { class: "icon-button section-tool block-delete" });
    const more = iconButton("more", "Block menu", { class: "icon-button section-tool block-more", "aria-haspopup": "menu", "aria-expanded": "false" });
    const fold = h("button", { type: "button", class: "icon-button section-tool block-fold" }, icon("chevron-down", "icon"));
    // An embed opens its document as a tab of its own (spec 13).
    const ownTab = block.kind === "embed" ? iconButton("external", "Open in its own tab", { class: "icon-button section-tool block-own-tab", title: "Open in its own tab" }) : null;
    ownTab?.addEventListener("click", () => {
      const data = this.blockOf(block.id)?.data || {};
      this.ctx.open(data.doc_kind, data.doc_id, { focus: true });
    });
    const tools = h("div", { class: "section-tools block-tools", role: "group", "aria-label": "Block" }, ownTab, remove, more, fold);
    const head = h("div", { class: "section-head block-head" }, handle, heading, tools);
    const kind = kindOf(block.kind);
    const content = kind.mount({
      block, cardId: this.view.id, card: () => this.view.card, store: this.ctx.store, open: this.ctx.open, notify: this.ctx.notify, ctx: this.ctx,
      change: (edit, options) => this.changeBlock(block.id, (b) => { b.data = { ...(b.data || {}) }; edit(b.data); }, options),
      remove: () => this.deleteBlock(block.id),
    });
    const box = h("div", { class: "block-content" }, content.root);
    const root = h("section", { class: `block block-${KINDS[block.kind] ? block.kind : "unknown"}`, dataset: { id: block.id } }, head, box);
    const parts = { root, head, handle, heading, title, remove, more, fold, box, content, kind: block.kind, name };

    remove.addEventListener("click", () => this.deleteBlock(block.id));
    more.addEventListener("click", () => this.openMenu(block.id, more));
    fold.addEventListener("click", () => {
      const collapsed = !this.blockOf(block.id)?.collapsed;
      this.commit(ops.updateBlock(this.body, block.id, (b) => { b.collapsed = collapsed; }));
      fold.focus();
      announce(collapsed ? "Block collapsed." : "Block expanded.");
    });
    this.handleEvents(parts, block.id);
    setText(title, block.title || "");
    this.drawFrame(parts, block, null);
    return parts;
  }

  drawFrame(parts, block, apply) {
    apply?.(parts.title, block.title || "");
    const name = blockName(block);
    const size = TITLE_SIZES.includes(block.title_size) ? block.title_size : 2;
    // A collapsed block keeps its title bar, or nothing of it would show.
    const titled = block.show_title !== false || Boolean(block.collapsed);
    parts.root.classList.toggle("is-titleless", !titled);
    parts.root.classList.toggle("is-collapsed", Boolean(block.collapsed));
    for (const n of TITLE_SIZES) parts.root.classList.toggle(`title-size-${n}`, n === size);
    parts.heading.hidden = !titled;
    parts.box.hidden = Boolean(block.collapsed);
    parts.handle.setAttribute("aria-label", `${name}: move, or open the menu`);
    parts.handle.title = "Drag to move. Click for the menu. Alt+arrow keys move it.";
    parts.more.setAttribute("aria-label", `Menu of ${name}`);
    parts.remove.setAttribute("aria-label", `Delete ${name}`);
    parts.remove.title = "Delete block";
    parts.fold.setAttribute("aria-expanded", String(!block.collapsed));
    parts.fold.setAttribute("aria-label", `${block.collapsed ? "Expand" : "Collapse"} ${name}`);
    parts.fold.title = block.collapsed ? "Expand" : "Collapse";
    // A note's or stats block's tone: its own colour props, inside the block only.
    const tone = ["note", "stats"].includes(block.kind) && TONE_KEYS.includes(block.data?.tone) ? block.data.tone : "";
    parts.root.classList.toggle("has-tone", Boolean(tone));
    const style = optionToneStyle(tone);
    for (const prop of TONE_PROPS) {
      if (style[prop]) parts.root.style.setProperty(prop, style[prop]);
      else parts.root.style.removeProperty(prop);
    }
  }

  divider(parts, row, index, widths) {
    let divider = parts.dividers[index];
    if (!divider) {
      const root = h("div", { class: "block-divider", role: "separator", tabindex: "0", "aria-orientation": "vertical",
        "aria-valuemin": "0", "aria-valuemax": "100", "aria-label": "Resize the blocks beside it", title: "Drag to resize. Double-click to even them." });
      divider = { root, index };
      parts.dividers[index] = divider;
      this.dividerEvents(divider, parts);
    }
    divider.rowId = row.id;
    divider.index = index;
    divider.root.setAttribute("aria-valuenow", String(Math.round(ops.dividerPosition(widths, index) * 100)));
    divider.root.setAttribute("aria-valuetext", widths.map((w) => `${Math.round(w * 100)}%`).join(", "));
    return divider;
  }

  showMissing(missing) {
    if (!missing) { this.missing?.remove(); this.missing = null; return; }
    if (this.missing) return;
    this.missing = h("p", { class: "pane-message" }, "This block is no longer on the card.");
    this.root.before(this.missing);
  }

  blockOf(id) {
    return ops.findBlock(this.body, id);
  }

  isNarrow() {
    return this.root.clientWidth > 0 && this.root.clientWidth < NARROW;
  }

  // --- focus ---

  focusBlock(id, where = "title") {
    const parts = this.blockEls.get(id);
    const block = this.blockOf(id);
    if (!parts || !block) return;
    if (where === "handle" || (block.collapsed && where !== "title")) parts.handle.focus();
    else if (where === "title" && block.show_title !== false && !block.collapsed) focusStart(parts.title);
    else if (block.collapsed) parts.fold.focus();
    else parts.content.focus(where === "end" ? "end" : "start");
  }

  // The first block's content (Enter in the card's title), or a new text block.
  focusFirst() {
    const first = this.body.find((row) => row.blocks?.length)?.blocks[0];
    if (first) this.focusBlock(first.id, "content");
    else this.add("text");
  }

  // --- adding, deleting, moving ---

  add(kind, target = null, where = "end", anchor = null) {
    if (kind.startsWith("embed:")) {
      const docKind = kind.slice(6);
      const from = anchor || (target && this.blockEls.get(target)?.more) || this.barButtons?.[kind] || this.root;
      openEmbedPicker(from, {
        kind: docKind, ctx: this.ctx, folderId: this.view.card?.folder_id || "",
        onPick: (doc) => {
          const block = { ...ops.newBlock("embed"), title: doc.title || "", data: { doc_kind: docKind, doc_id: doc.id, view: null, height: EMBED_HEIGHT.initial } };
          const body = ops.insertBlock(this.body, block, target, where);
          if (!body) return;
          this.commit(body, { focus: block.id, where: "content" });
          announce(`${EMBED_KINDS[docKind].label} “${doc.title}” embedded.`);
        },
      });
      return;
    }
    const block = ops.newBlock(kind);
    const body = ops.insertBlock(this.body, block, target, where);
    if (!body) return;
    this.commit(body, { focus: block.id, where: kind === "text" ? "title" : "content" });
    announce(`${kindLabel(kind)} block added.`);
  }

  deleteBlock(id) {
    const taken = ops.removeBlock(this.body, id);
    if (!taken) return;
    const order = this.order();
    const at = order.indexOf(id);
    this.commit(taken.body);
    const rest = this.order();
    const next = rest[Math.min(at, rest.length - 1)];
    if (next) this.focusBlock(next, "handle");
    else (this.barButtons?.text || this.view.root)?.focus?.();
    const name = blockName(taken.removed.block);
    offerUndo(this.ctx.notify, `Deleted ${name}.`, () => {
      this.commit(ops.putBack(this.body, taken.removed), { focus: id, where: "handle" });
    });
  }

  order() {
    return this.body.flatMap((row) => (row.blocks || []).map((b) => b.id));
  }

  step(id, direction) {
    const body = ops.moveStep(this.body, id, direction);
    if (!body) return;
    this.commit(body, { focus: id, where: "handle" });
    announce(`Block moved ${direction}.`);
  }

  // --- copy and paste ---

  async copy(id) {
    const block = this.blockOf(id);
    if (!block) return;
    const card = this.view.card;
    await copyBlock(block, { world: this.ctx.store.worldId, card: card.id, images: [] });
    announce(`Copied ${blockName(block)}.`);
    this.ctx.notify?.(`Copied ${blockName(block)}. Paste it with “Paste block”.`, { icon: "check" });
  }

  // Below block `id`, or at the end.
  async paste(id = null) {
    const found = await pasteBlock();
    if (!found) {
      this.ctx.notify?.("There's no copied block to paste.");
      return;
    }
    let block = found.block;
    if (block.kind === "media") {
      // Its pictures become this card's own: copied in from the card it came from.
      const adopted = await adoptMediaBlock({ store: this.ctx.store, cardId: this.view.id, card: () => this.view.card }, found);
      block = adopted.block;
      if (adopted.left) {
        this.ctx.notify?.(`${adopted.left === 1 ? "1 image wasn't" : `${adopted.left} images weren't`} pasted: no longer on the card ${adopted.left === 1 ? "it was" : "they were"} copied from.`, { icon: "alert" });
      }
    }
    const body = ops.insertBlock(this.body, block, id, id ? "below" : "end");
    this.commit(body, { focus: block.id, where: "handle" });
    announce(`Pasted ${blockName(block)}.`);
  }

  refreshPaste() {
    if (this.pasteButton) this.pasteButton.disabled = !hasBlock();
  }

  // --- the block menu (spec 9) ---

  openMenu(id, anchor) {
    const block = this.blockOf(id);
    if (!block) return;
    const body = this.body;
    const kindItems = (where) => () => OFFERED.map((kind) => ({
      label: kindLabel(kind), icon: kindOf(kind).icon, onSelect: () => this.add(kind, id, where),
    }));
    const room = ops.rowHasRoom(body, id);
    const side = (where, label) => ({ label, icon: where === "left" ? "arrow-left" : "arrow-right", disabled: !room, hint: room ? "" : ops.FULL_ROW,
      submenu: kindItems(where), submenuLabel: `Add block ${label.toLowerCase()}` });
    const at = ops.locate(body, id);
    const shared = at && body[at.r].blocks.length > 1;
    const size = TITLE_SIZES.includes(block.title_size) ? block.title_size : 2;
    const titled = block.show_title !== false;
    const set = (change, focus = "handle") => this.commit(ops.updateBlock(this.body, id, change), { focus: id, where: focus });
    const items = [];
    if (this.only) {
      items.push({ label: "Open the card", icon: "card", onSelect: () => this.ctx.open("card", this.view.id, { beside: true }) });
    } else {
      if (block.kind === "embed") {
        items.push({ label: "Open in full view", icon: "panel-right", disabled: !this.ctx.store.getDoc(block.data?.doc_kind, block.data?.doc_id),
          onSelect: () => this.ctx.open(block.data.doc_kind, block.data.doc_id, { beside: true }) });
      } else {
        items.push({ label: "Open in panel", icon: "panel-right", onSelect: () => this.ctx.open("block", `${this.view.id}/${id}`, { beside: true }) });
      }
      items.push({ label: "Add block", icon: "plus", submenuLabel: "Add block", submenu: () => [
        { label: "Above", icon: "arrow-up", submenu: kindItems("above"), submenuLabel: "Add block above" },
        { label: "Below", icon: "arrow-down", submenu: kindItems("below"), submenuLabel: "Add block below" },
        side("left", "Left"), side("right", "Right"),
      ] });
      items.push({ separator: true });
      items.push({ label: "Move up", icon: "arrow-up", hint: "Alt+↑", disabled: !ops.canStep(body, id, "up"), onSelect: () => this.step(id, "up") });
      items.push({ label: "Move down", icon: "arrow-down", hint: "Alt+↓", disabled: !ops.canStep(body, id, "down"), onSelect: () => this.step(id, "down") });
      if (shared) {
        items.push({ label: "Move left", icon: "arrow-left", hint: "Alt+←", disabled: !ops.canStep(body, id, "left"), onSelect: () => this.step(id, "left") });
        items.push({ label: "Move right", icon: "arrow-right", hint: "Alt+→", disabled: !ops.canStep(body, id, "right"), onSelect: () => this.step(id, "right") });
      }
    }
    items.push({ separator: true });
    items.push({ label: titled ? "Hide title bar" : "Show title bar", icon: titled ? "eye-off" : "eye",
      onSelect: () => set((b) => { b.show_title = !titled; }, titled ? "handle" : "title") });
    items.push({ label: "Title size", icon: "heading", submenu: () => TITLE_SIZES.map((n) => ({
      label: `Heading ${n}`, checked: n === size, onSelect: () => set((b) => { b.title_size = n; }),
    })) });
    if (block.kind === "media") {
      const shown = block.data?.show_captions !== false;
      items.push({ label: shown ? "Hide captions" : "Show captions", icon: shown ? "eye-off" : "eye",
        onSelect: () => set((b) => { b.data = { ...b.data, show_captions: !shown }; }) });
    }
    if (block.kind === "note" || block.kind === "stats") {
      const current = TONE_KEYS.includes(block.data?.tone) ? block.data.tone : "";
      items.push({ label: "Tone", icon: "sparkle", submenu: () => [
        { label: "No tone", checked: !current, onSelect: () => set((b) => { b.data = { ...b.data, tone: "" }; }) },
        ...TONE_KEYS.map((tone, i) => ({
          label: `Tone ${i + 1}`, checked: current === tone,
          icon: h("span", { class: "pmenu-swatch", style: optionToneStyle(tone), "aria-hidden": "true" }),
          onSelect: () => set((b) => { b.data = { ...b.data, tone }; }),
        })),
      ] });
    }
    items.push({ separator: true });
    items.push({ label: "Copy block", icon: "copy", hint: "Ctrl+C", onSelect: () => this.copy(id) });
    if (!this.only) items.push({ label: "Paste block", icon: "clipboard", hint: "Ctrl+V", disabled: !hasBlock(), onSelect: () => this.paste(id) });
    items.push({ separator: true });
    items.push({ label: "Delete block", icon: "trash", danger: true, onSelect: () => this.deleteBlock(id) });
    openPopMenu(anchor, items, { label: `Menu of ${blockName(block)}`, returnFocus: anchor });
  }

  // --- the handle: click for the menu, drag to move, keys ---

  handleEvents(parts, id) {
    const { handle } = parts;
    let dragged = false;
    handle.addEventListener("click", () => {
      if (dragged) { dragged = false; return; }
      this.openMenu(id, handle);
    });
    handle.addEventListener("keydown", (event) => {
      const arrows = { ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right" };
      if (event.altKey && arrows[event.key] && !this.only) {
        event.preventDefault();
        this.step(id, arrows[event.key]);
      } else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "c") {
        event.preventDefault();
        this.copy(id);
      } else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "v" && !this.only) {
        event.preventDefault();
        this.paste(id);
      } else if (event.key === "Delete") {
        event.preventDefault();
        this.deleteBlock(id);
      }
    });
    if (this.only) return;
    handle.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      // Captured at once: a quick drag leaves the handle before it's a drag.
      handle.setPointerCapture(event.pointerId);
      const startX = event.clientX;
      const startY = event.clientY;
      let target = null;
      let moving = false;
      const move = (e) => {
        if (!moving && Math.hypot(e.clientX - startX, e.clientY - startY) < DRAG_START) return;
        if (!moving) {
          moving = true;
          parts.root.classList.add("is-dragging");
          this.root.classList.add("is-moving");
        }
        target = this.dropTarget(id, e.clientX, e.clientY);
        this.showDrop(target);
      };
      const end = (e) => {
        handle.removeEventListener("pointermove", move);
        handle.removeEventListener("pointerup", end);
        handle.removeEventListener("pointercancel", end);
        document.removeEventListener("keydown", cancel, true);
        if (!moving) return;
        dragged = true;  // the click that follows isn't one
        setTimeout(() => { dragged = false; }, 0);
        parts.root.classList.remove("is-dragging");
        this.root.classList.remove("is-moving");
        this.showDrop(null);
        if (e.type === "pointerup" && target) {
          const body = ops.moveBlock(this.body, id, target.id, target.where);
          if (body) {
            this.commit(body, { focus: id, where: "handle" });
            announce("Block moved.");
          }
        }
      };
      const cancel = (e) => {
        if (e.key !== "Escape") return;
        e.preventDefault();
        e.stopPropagation();
        target = null;
        end({ type: "cancel" });
      };
      handle.addEventListener("pointermove", move);
      handle.addEventListener("pointerup", end);
      handle.addEventListener("pointercancel", end);
      document.addEventListener("keydown", cancel, true);
    });
  }

  // Which edge of which block the pointer is over: { id, where, rect, rowRect }.
  // Left and right only where the row has room (or it's the block's own row) and
  // the rows sit side by side.
  dropTarget(id, x, y) {
    const frames = [...this.blockEls.entries()].filter(([other]) => other !== id);
    if (!frames.length) return null;
    let found = frames.find(([, p]) => { const r = p.root.getBoundingClientRect(); return x >= r.left && x <= r.right && y >= r.top && y <= r.bottom; });
    if (!found) {
      // Between blocks: the nearest by height.
      found = frames.map((f) => [f, f[1].root.getBoundingClientRect()])
        .map(([f, r]) => [f, y < r.top ? r.top - y : y > r.bottom ? y - r.bottom : 0, Math.abs((r.left + r.right) / 2 - x)])
        .sort((a, b) => a[1] - b[1] || a[2] - b[2])[0][0];
    }
    const [other, parts] = found;
    const rect = parts.root.getBoundingClientRect();
    const rowRect = parts.root.parentElement.getBoundingClientRect();
    const sideways = !this.isNarrow() && ops.rowHasRoom(this.body, other, id);
    const dist = {
      above: (y - rect.top) / rect.height, below: (rect.bottom - y) / rect.height,
      ...(sideways ? { left: (x - rect.left) / rect.width, right: (rect.right - x) / rect.width } : {}),
    };
    const where = Object.entries(dist).sort((a, b) => a[1] - b[1])[0][0];
    return { id: other, where, rect, rowRect };
  }

  showDrop(target) {
    const line = this.dropLine;
    if (!target) { line.hidden = true; return; }
    const base = this.el.getBoundingClientRect();
    const { rect, rowRect, where } = target;
    line.hidden = false;
    line.classList.toggle("is-vertical", where === "left" || where === "right");
    if (where === "above" || where === "below") {
      Object.assign(line.style, { left: `${rowRect.left - base.left}px`, width: `${rowRect.width}px`, height: "",
        top: `${(where === "above" ? rowRect.top - 14 : rowRect.bottom + 14) - base.top}px` });
    } else {
      Object.assign(line.style, { top: `${rect.top - base.top}px`, height: `${rect.height}px`, width: "",
        left: `${(where === "left" ? rect.left - 10 : rect.right + 10) - base.left}px` });
    }
  }

  // --- resizing (spec 8) ---

  dividerEvents(divider, parts) {
    const { root } = divider;
    const rowOf = () => this.body.find((row) => row.id === divider.rowId);
    const widthsOf = () => { const row = rowOf(); return row ? ops.fitWidths(row.widths, row.blocks.length) : null; };
    const save = (widths, immediate = true) => {
      const body = ops.setWidths(this.body, divider.rowId, widths);
      if (body) this.view.session.edit("body", body, this.view, { immediate });
      this.sync(null);
    };
    // The pointer's place across the row's blocks, gutters left out.
    const positionAt = (x) => {
      const rect = parts.root.getBoundingClientRect();
      const gutters = [...parts.root.querySelectorAll(":scope > .block-divider")];
      const gutter = gutters[0]?.getBoundingClientRect().width || 0;
      const free = rect.width - gutter * gutters.length;
      return (x - rect.left - gutter * (divider.index + 0.5)) / free;
    };
    root.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      root.setPointerCapture(event.pointerId);
      root.classList.add("is-active");
      let widths = widthsOf();
      if (!widths) return;
      const move = (e) => {
        widths = ops.dividerAt(widthsOf() || widths, divider.index, positionAt(e.clientX));
        parts.root.style.gridTemplateColumns = widths.map((w) => `minmax(0, ${w.toFixed(4)}fr)`).join(" var(--block-gutter) ");
        root.setAttribute("aria-valuenow", String(Math.round(ops.dividerPosition(widths, divider.index) * 100)));
      };
      const up = () => {
        root.removeEventListener("pointermove", move);
        root.removeEventListener("pointerup", up);
        root.removeEventListener("pointercancel", up);
        root.classList.remove("is-active");
        save(widths);
      };
      root.addEventListener("pointermove", move);
      root.addEventListener("pointerup", up);
      root.addEventListener("pointercancel", up);
    });
    root.addEventListener("dblclick", () => {
      const row = rowOf();
      if (!row) return;
      save(ops.equal(row.blocks.length));
      announce("Widths evened.");
    });
    root.addEventListener("keydown", (event) => {
      const widths = widthsOf();
      if (!widths) return;
      const delta = { ArrowLeft: -ops.KEY_STEP, ArrowRight: ops.KEY_STEP }[event.key];
      if (delta !== undefined) {
        event.preventDefault();
        const at = ops.dividerPosition(widths, divider.index) + delta;
        save(ops.dividerAt(widths, divider.index, at, { snap: false }), false);
        root.focus();
      } else if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        save(ops.equal(widths.length));
        root.focus();
        announce("Widths evened.");
      }
    });
  }

  // The guided row under "Get started with": this type's templates, then Freeform,
  // which closes the row and starts a text block. Drawn only when it changes.
  drawGuided(empty) {
    if (!this.guided) return;
    const list = this.freeform ? [] : templatesFor(this.ctx.store, this.view.card?.type);
    const show = empty && list.length > 0;
    const key = show ? list.map((t) => `${t.id}:${t.name}`).join("|") : "";
    this.guided.hidden = !show;
    if (key === this.guidedKey) return;
    this.guidedKey = key;
    if (!show) { this.guided.replaceChildren(); return; }
    const buttons = list.map((t) => {
      const b = h("button", { type: "button", class: "guided-button" }, icon("file", "icon small"), h("span", {}, t.name));
      b.addEventListener("click", () => applyTemplate(this.ctx, this.view.id, t, {
        focus: () => setTimeout(() => this.focusFirst(), 0),
      }));
      return b;
    });
    const free = h("button", { type: "button", class: "guided-button is-freeform" }, icon("pen", "icon small"), h("span", {}, "Freeform"));
    free.addEventListener("click", () => {
      this.freeform = true;
      this.drawGuided(false);
      this.add("text");
    });
    this.guided.replaceChildren(...buttons, free);
  }

  // --- the quick-add bar (spec 11) ---

  buildBar() {
    this.start = h("h2", { class: "quick-add-start", hidden: true }, "Get started with");
    // Spec 14: on an empty card, a button per template of its type, and Freeform.
    this.guided = h("div", { class: "guided-templates", role: "group", "aria-label": "Guided templates", hidden: true });
    this.templatesButton = h("button", { type: "button", class: "quick-add-button quick-add-templates", "aria-haspopup": "menu", "aria-expanded": "false" },
      icon("file", "icon small"), "Templates");
    this.templatesButton.addEventListener("click", () => openTemplateMenu(this.templatesButton, this.ctx, this.view.id, this.view.card?.type));
    this.pasteButton = h("button", { type: "button", class: "quick-add-button", disabled: true }, icon("clipboard", "icon small"), "Paste block");
    this.pasteButton.addEventListener("click", () => this.paste(null));
    this.barButtons = {};
    const kinds = OFFERED.map((kind) => {
      const b = h("button", { type: "button", class: "quick-add-button", dataset: { kind } }, icon(kindOf(kind).icon, "icon small"), kindLabel(kind));
      b.addEventListener("click", () => this.add(kind, null, "end", b));
      this.barButtons[kind] = b;
      return b;
    });
    this.moreButton = h("button", { type: "button", class: "quick-add-button quick-add-more", "aria-expanded": "false", hidden: true },
      icon("chevron-right", "icon small"), h("span", {}, "More"));
    this.moreButton.addEventListener("click", () => {
      this.barExpanded = !this.barExpanded;
      this.fitBar();
      this.moreButton.focus();
    });
    this.barKinds = kinds;
    this.bar = h("div", { class: "quick-add-bar", role: "group", "aria-label": "Add a block" }, this.templatesButton, this.pasteButton, ...kinds, this.moreButton);
    this.barWrap = h("div", { class: "quick-add" }, this.start, this.guided, this.bar);
    this.onWorld = () => this.drawGuided(!this.body.some((row) => (row.blocks || []).length));
    this.ctx.store.addEventListener("world", this.onWorld);
    this.el.append(this.barWrap);
    this.onClipboard = () => this.refreshPaste();
    clipboardEvents.addEventListener("block-clipboard", this.onClipboard);
    // On width changes only: wrapping changes the height, which mustn't refit.
    this.barObserver = new ResizeObserver(([entry]) => {
      const width = Math.round(entry.contentRect.width);
      if (width === this.barWidth) return;
      this.barWidth = width;
      this.fitBar();
    });
    this.barObserver.observe(this.bar);
  }

  // Buttons that don't fit on one line go behind "More"; open, the bar wraps onto
  // a second line and "More" becomes "Fewer" (◂).
  fitBar() {
    if (!this.bar?.isConnected) return;
    this.bar.classList.remove("is-expanded");
    for (const b of this.barKinds) { b.hidden = false; delete b.dataset.overflow; }
    this.moreButton.hidden = true;
    const over = () => this.bar.scrollWidth > this.bar.clientWidth + 1;
    if (!over()) { this.barExpanded = false; return; }
    this.moreButton.hidden = false;
    for (let i = this.barKinds.length - 1; i >= 0 && over(); i -= 1) {
      this.barKinds[i].hidden = true;
      this.barKinds[i].dataset.overflow = "true";
    }
    const expanded = Boolean(this.barExpanded);
    if (expanded) {
      this.bar.classList.add("is-expanded");
      for (const b of this.barKinds) b.hidden = false;
    }
    this.moreButton.setAttribute("aria-expanded", String(expanded));
    this.moreButton.replaceChildren(icon("chevron-right", `icon small${expanded ? " is-flipped" : ""}`), h("span", {}, expanded ? "Fewer" : "More"));
    this.moreButton.setAttribute("aria-label", expanded ? "Show fewer block kinds" : "Show more block kinds");
  }

  destroy() {
    for (const parts of this.blockEls.values()) parts.content.destroy?.();
    if (this.onWorld) this.ctx.store.removeEventListener("world", this.onWorld);
    this.barObserver?.disconnect();
    if (this.onClipboard) clipboardEvents.removeEventListener("block-clipboard", this.onClipboard);
    this.el.remove();
  }
}

// Put `nodes` in `parent` in this order: first take out what doesn't belong
// (so nothing that stays is moved, which would drop its focus), then insert
// only what's out of place.
function place(parent, nodes) {
  const wanted = new Set(nodes);
  for (const child of [...parent.children]) if (!wanted.has(child)) child.remove();
  nodes.forEach((node, index) => {
    if (parent.children[index] !== node) parent.insertBefore(node, parent.children[index] || null);
  });
}
