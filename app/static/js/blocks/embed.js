// Embedded documents (spec 13): a canvas, timeline, relation tree or map inside a
// card's block, drawn by the document's own view in its read-only `embed` mode.
//
// - Lazy: a view is built only once its block is near the screen (an
//   IntersectionObserver, then two frames and an idle moment, so opening the
//   card never waits for it), and taken down after it has been off-screen for a
//   while, or at once when its tab is hidden.
// - Inert until clicked: a shield over it says "Click to interact" on hover. A
//   click lets panning, zooming and hovering through (never editing); Escape or
//   a press outside makes it inert again.
// - Where it was left (data.view) and its height (data.height, dragged at the
//   bottom edge or stepped with the arrow keys) are the block's.
// - A document that's gone draws "Missing <kind>" with "Remove block".
import { api, readsWith, urls } from "../api.js";
import { docUrl } from "../docactions.js";
import { announce, fold, h, icon } from "../dom.js";
import { openPopover } from "../popover.js";

export const EMBED_KINDS = {
  map: { label: "Map", icon: "map" },
  canvas: { label: "Canvas", icon: "canvas" },
  timeline: { label: "Timeline", icon: "timeline" },
  tree: { label: "Relation tree", icon: "tree" },
};
export const HEIGHT = { min: 120, max: 2000, initial: 420 };   // app/validation.py EMBED_HEIGHT
const UNMOUNT_AFTER = 30_000;   // ms off-screen before a view is taken down (checks shorten it: worldbuilderEmbedUnmountMs)
const VIEW_SAVE = 600;          // ms after panning or zooming stops before the view is saved
const SETTLE_BEFORE_BUILD = 200;  // ms after the card has painted before a view is built
const KEY_STEP = 20;            // px an arrow key resizes (Shift: five times)

const noun = (kind) => (EMBED_KINDS[kind]?.label || "Document").toLowerCase();
const clampHeight = (n) => Math.round(Math.min(HEIGHT.max, Math.max(HEIGHT.min, Number(n) || HEIGHT.initial)));

// One observer for every embed in the page.
let observer = null;
const watched = new Map();
function watch(el, onChange) {
  observer ??= new IntersectionObserver((entries) => {
    for (const entry of entries) {
      // Not drawn at all (its tab is hidden): no size.
      const hidden = !entry.isIntersecting && !entry.boundingClientRect.width && !entry.boundingClientRect.height;
      watched.get(entry.target)?.(entry.isIntersecting, hidden);
    }
  }, { rootMargin: "300px 0px" });
  watched.set(el, onChange);
  observer.observe(el);
  return () => { observer.unobserve(el); watched.delete(el); };
}
// After the page has painted what it has (two frames: the card's text is on
// screen first), then at an idle moment: building a view never delays opening a card.
function whenIdle(run) {
  const job = { cancelled: false, handle: null };
  // An idle moment can come between two frames, and a view's build would then run
  // into the next one: so a short wait first, once the card has painted.
  requestAnimationFrame(() => requestAnimationFrame(() => {
    job.timer = setTimeout(() => {
      if (job.cancelled) return;
      job.handle = window.requestIdleCallback ? requestIdleCallback(run, { timeout: 500 }) : setTimeout(run, 50);
    }, SETTLE_BEFORE_BUILD);
  }));
  return job;
}
function cancelIdle(job) {
  job.cancelled = true;
  clearTimeout(job.timer);
  if (job.handle !== null) (window.cancelIdleCallback ? cancelIdleCallback(job.handle) : clearTimeout(job.handle));
}

// The document's own view, read-only, in `host`. Returns { destroy(), focus() }.
async function mountView(kind, host, id, ctx, embed) {
  if (kind === "canvas") {
    const { CanvasView } = await import("../kinds/canvas.js");
    return new CanvasView(host, id, ctx, { embed });
  }
  if (kind === "timeline") {
    const { TimelineView } = await import("../kinds/timeline.js");
    return new TimelineView(host, id, ctx, { embed });
  }
  if (kind === "map") {
    const { MapView } = await import("../map/view.js");
    return new MapView(host, id, ctx, { embed });
  }
  const { RelationsView, fromTreeData } = await import("../kinds/relations.js");
  const doc = await readsWith(embed.signal).get(docUrl(ctx, id));
  const state = fromTreeData(doc.data);
  return new RelationsView(host, id, ctx, {
    live: false, embed: true, signal: embed.signal, state: { ...state, view: embed.view || state.view },
    save: (snapshot) => { if (snapshot.view) embed.onView(snapshot.view); },
  });
}

/**
 * The picker for a new embed (spec 13): a search, "+ New <kind>" (an untitled
 * document in the card's folder) and the world's documents of that kind.
 * onPick(document summary).
 */
export function openEmbedPicker(anchor, { kind, ctx, folderId = "", onPick, returnFocus = anchor }) {
  const { store } = ctx;
  const label = EMBED_KINDS[kind]?.label || "Document";
  const docs = [...store.documents.values()].filter((d) => d.kind === kind).sort((a, b) => (a.title || "").localeCompare(b.title || ""));
  const search = h("input", { type: "search", class: "input embed-search", placeholder: `Search ${label.toLowerCase()}s`, "aria-label": `Search ${label.toLowerCase()}s`, autocomplete: "off" });
  const create = h("button", { type: "button", class: "embed-option embed-new" }, icon("plus", "icon small"), `New ${label.toLowerCase()}`);
  const rows = docs.map((doc) => {
    const button = h("button", { type: "button", class: "embed-option", dataset: { id: doc.id } }, icon(EMBED_KINDS[kind].icon, "icon small"), h("span", {}, doc.title || `Untitled ${noun(kind)}`));
    button.addEventListener("click", () => { popover.close(); onPick(doc); });
    return { button, key: fold(doc.title || "") };
  });
  const none = h("p", { class: "embed-none", hidden: Boolean(docs.length) }, docs.length ? `No ${label.toLowerCase()} by that name.` : `This world has no ${label.toLowerCase()}s yet.`);
  const list = h("div", { class: "embed-list", role: "group", "aria-label": `${label}s` }, rows.map((r) => r.button));
  const box = h("div", { class: "embed-picker" }, search, create, list, none);
  const popover = openPopover(anchor, box, { label: `Embed a ${label.toLowerCase()}`, className: "embed-popover", returnFocus });

  search.addEventListener("input", () => {
    const needle = fold(search.value.trim());
    let shown = 0;
    for (const row of rows) {
      row.button.hidden = Boolean(needle) && !row.key.includes(needle);
      if (!row.button.hidden) shown += 1;
    }
    none.hidden = rows.length ? shown > 0 : false;
  });
  const options = () => [create, ...rows.map((r) => r.button).filter((b) => !b.hidden)];
  box.addEventListener("keydown", (event) => {
    if (!["ArrowDown", "ArrowUp"].includes(event.key)) {
      if (event.key === "Enter" && event.target === search) {
        event.preventDefault();
        (rows.find((r) => !r.button.hidden && search.value.trim())?.button || create).click();
      }
      return;
    }
    event.preventDefault();
    const all = options();
    const at = all.indexOf(document.activeElement);
    const next = event.key === "ArrowDown" ? all[Math.min(all.length - 1, at + 1)] : at <= 0 ? search : all[at - 1];
    next?.focus();
  });
  create.addEventListener("click", async () => {
    create.disabled = true;
    const title = `Untitled ${noun(kind)}`;
    try {
      const made = kind === "map"
        ? await api.post(`${urls.world(store.worldId)}/maps`, { title, width: 512, height: 512, folder_id: folderId })
        : await api.post(`${urls.world(store.worldId)}/documents`, { kind, title, data: {}, folder_id: folderId });
      await store.refreshDocuments();
      popover.close();
      onPick(store.getDoc(kind, made.id) || made);
    } catch (error) {
      create.disabled = false;
      ctx.notify(`Couldn't make a new ${noun(kind)}. ${error.message}`, { icon: "alert" });
    }
  });
  search.focus();
  return popover;
}

export const embed = {
  label: "Embed", icon: "canvas",
  mount(ctx) {
    const { store } = ctx;
    let block = ctx.block;
    let data = block.data || {};
    let view = null;          // the document's view, once built
    let mounting = null;
    let reads = null;         // the AbortController of the view's own reads
    let idle = null;
    let offTimer = null;
    let viewTimer = null;
    let pendingView = null;
    let active = false;
    let height = clampHeight(data.height);

    const kindInfo = () => EMBED_KINDS[data.doc_kind] || { label: "Document", icon: "file" };
    const doc = () => store.getDoc(data.doc_kind, data.doc_id);
    const host = h("div", { class: "blk-embed-host", inert: "" });
    const placeholder = h("div", { class: "blk-embed-placeholder" }, icon(kindInfo().icon, "icon"), h("span", {}, kindInfo().label));
    const shield = h("button", { type: "button", class: "blk-embed-shield" }, h("span", { class: "blk-embed-hint" }, "Click to interact"));
    const resize = h("div", { class: "blk-embed-resize", role: "separator", tabindex: "0", "aria-orientation": "horizontal",
      "aria-valuemin": String(HEIGHT.min), "aria-valuemax": String(HEIGHT.max), title: "Drag to resize. Arrow keys step it." });
    const frame = h("div", { class: "blk-embed-frame" }, host, placeholder, shield);
    const remove = h("button", { type: "button", class: "button ghost small" }, icon("trash", "icon small"), "Remove block");
    const missing = h("div", { class: "blk-embed-missing", hidden: true }, icon("alert", "icon small"), h("span", {}), remove);
    const root = h("div", { class: "blk-embed" }, frame, resize, missing);
    remove.addEventListener("click", () => ctx.remove?.());

    const name = () => (block.title || "").trim() || doc()?.title || kindInfo().label;
    const saveView = () => {
      clearTimeout(viewTimer);
      if (!pendingView) return;
      const next = pendingView;
      pendingView = null;
      ctx.change((d) => { d.view = next; });
    };
    const embedOptions = () => ({
      view: data.view || null,
      signal: reads.signal,
      onView: (next) => {
        pendingView = next;
        clearTimeout(viewTimer);
        viewTimer = setTimeout(saveView, VIEW_SAVE);
      },
    });

    const build = async () => {
      if (view || mounting || !doc()) return;
      const token = {};
      mounting = token;
      reads = new AbortController();
      try {
        const made = await mountView(data.doc_kind, host, data.doc_id, ctx.ctx || ctx, embedOptions());
        if (mounting !== token) { made.destroy?.(); return; }
        view = made;
        placeholder.hidden = true;
        root.classList.add("is-mounted");
      } catch (error) {
        if (error.aborted || error.name === "AbortError") return;  // taken down while it loaded
        placeholder.lastChild.textContent = `Couldn't show this ${noun(data.doc_kind)}. ${error.message}`;
      } finally {
        if (mounting === token) mounting = null;
      }
    };
    const takeDown = () => {
      mounting = null;
      // Its own reads still on their way go too: their answers would only be thrown away.
      reads?.abort();
      reads = null;
      saveView();
      deactivate(false);
      view?.destroy?.();
      view = null;
      host.replaceChildren();
      placeholder.hidden = false;
      root.classList.remove("is-mounted");
    };
    // Scrolled away: taken down after a while. In a hidden tab: at once, since a
    // live view there still redraws on every change in the world.
    const unwatch = watch(frame, (near, hidden) => {
      clearTimeout(offTimer);
      if (near) {
        if (!view && !idle) idle = whenIdle(() => { idle = null; build(); });
      } else {
        if (idle) { cancelIdle(idle); idle = null; }
        if (hidden) takeDown();
        else offTimer = setTimeout(takeDown, globalThis.worldbuilderEmbedUnmountMs ?? UNMOUNT_AFTER);
      }
    });

    // --- inert until clicked ---
    const outside = (event) => {
      if (!root.contains(event.target)) deactivate(false);
    };
    // Escape anywhere while it's active (a pan leaves focus where it was).
    const escape = (event) => {
      if (event.key !== "Escape" || !active) return;
      if (document.activeElement?.closest?.("dialog, .popover") && !root.contains(document.activeElement)) return;
      event.preventDefault();
      event.stopPropagation();
      deactivate(true);
    };
    function activate() {
      if (active || !view) return;
      active = true;
      host.removeAttribute("inert");
      shield.hidden = true;
      root.classList.add("is-active");
      document.addEventListener("pointerdown", outside, true);
      document.addEventListener("keydown", escape, true);
      (host.querySelector("[tabindex='0'], canvas, .rel-canvas, .cv-surface") || host).focus?.({ preventScroll: true });
      announce(`Interacting with ${name()}. Escape to stop.`);
    }
    function deactivate(focusShield = true) {
      if (!active) return;
      active = false;
      host.setAttribute("inert", "");
      shield.hidden = false;
      root.classList.remove("is-active");
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("keydown", escape, true);
      if (focusShield) shield.focus({ preventScroll: true });
    }
    shield.addEventListener("click", () => {
      if (view) activate();
      else build().then(() => activate());
    });

    // --- height ---
    const setHeight = (next, save) => {
      height = clampHeight(next);
      frame.style.height = `${height}px`;
      resize.setAttribute("aria-valuenow", String(height));
      resize.setAttribute("aria-valuetext", `${height} pixels high`);
      if (save) ctx.change((d) => { d.height = height; }, { immediate: true });
    };
    resize.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      resize.setPointerCapture(event.pointerId);
      const startY = event.clientY;
      const start = height;
      root.classList.add("is-resizing");
      const move = (e) => setHeight(start + e.clientY - startY, false);
      const up = () => {
        resize.removeEventListener("pointermove", move);
        resize.removeEventListener("pointerup", up);
        resize.removeEventListener("pointercancel", up);
        root.classList.remove("is-resizing");
        if (height !== start) setHeight(height, true);
      };
      resize.addEventListener("pointermove", move);
      resize.addEventListener("pointerup", up);
      resize.addEventListener("pointercancel", up);
    });
    let keyTimer = null;
    resize.addEventListener("keydown", (event) => {
      const step = (event.shiftKey ? 5 : 1) * KEY_STEP;
      const by = { ArrowUp: -step, ArrowDown: step }[event.key];
      if (by === undefined) return;
      event.preventDefault();
      setHeight(height + by, false);
      clearTimeout(keyTimer);
      keyTimer = setTimeout(() => setHeight(height, true), 400);
    });

    // --- drawing ---
    const draw = () => {
      const info = kindInfo();
      const gone = !doc();
      missing.hidden = !gone;
      frame.hidden = gone;
      resize.hidden = gone;
      missing.children[1].textContent = `Missing ${noun(data.doc_kind)}`;
      remove.setAttribute("aria-label", `Remove the block of the missing ${noun(data.doc_kind)}`);
      if (gone && view) takeDown();
      if (placeholder.dataset.kind !== data.doc_kind) {
        placeholder.dataset.kind = data.doc_kind || "";
        placeholder.firstChild.replaceWith(icon(info.icon, "icon"));
      }
      if (!view) placeholder.lastChild.textContent = doc()?.title || info.label;
      shield.setAttribute("aria-label", `${name()}: ${info.label.toLowerCase()}. Click to interact.`);
      resize.setAttribute("aria-label", `Height of ${name()}`);
      if (frame.style.height !== `${height}px`) setHeight(height, false);
    };
    const onDocuments = () => draw();
    store.addEventListener("documents", onDocuments);
    draw();

    return {
      root,
      update(next) {
        const moved = next.data?.doc_id !== data.doc_id || next.data?.doc_kind !== data.doc_kind;
        block = next;
        data = next.data || {};
        if (moved) takeDown();
        if (!root.classList.contains("is-resizing")) height = clampHeight(data.height);
        draw();
      },
      focus() {
        (doc() ? shield : remove).focus();
      },
      destroy() {
        saveView();
        unwatch();
        clearTimeout(offTimer);
        if (idle) cancelIdle(idle);
        store.removeEventListener("documents", onDocuments);
        takeDown();
      },
    };
  },
};
