// Connectors on a canvas (§25, P2): lines a person draws between any two items
// (or from an item to a point), separate from the relation lines, which come
// from the cards' own relations and keep their toggle. A connector is an item
// (app/canvases.py: from_id/to_id, or a free end at from_x/from_y, to_x/to_y;
// label, arrow none/end/both, shape straight/curved/elbow, dashed, tone).
//
// On the board it's two elements, in the drawing order: the line (an <svg> with
// a wide, invisible stroke to press) and its handle, a small tile at the line's
// middle showing its label. The handle is the connector for the keyboard and
// screen readers: it takes focus, is selected, named ("Connector from A to B")
// and has the menus. Its ends follow the items as they move (drawConnectors reads
// where the tiles are drawn now).
//
// Keys on a handle: Enter edits the label in place, F goes to the other end
// (again: back), and the right-click menu (Shift+F10) has the rest. On an item, F
// goes to its connectors in turn. C joins two selected items.
import { api, urls } from "../api.js";
import { dialogShell } from "../dialogs.js";
import { announce, h, svg, uid } from "../dom.js";
import { boxExit } from "./relations.js";

export const DIRECTIONS = { none: "No arrows", end: "One way", both: "Two way" };
export const SHAPES = { straight: "Straight", curved: "Curved", elbow: "Elbow" };

export const isConnector = (item) => item?.type === "connector";

// A free end's point, or the item it's on.
const endOf = (item, end) => ({ id: item[`${end}_id`] || "", x: item[`${end}_x`] || 0, y: item[`${end}_y`] || 0 });

// Whether the connector can be drawn: each end a point, or an item that's drawn.
export function drawable(view, item, shown) {
  return ["from", "to"].every((end) => !item[`${end}_id`] || shown.has(item[`${end}_id`]));
}

// The connector's name, in words.
export function connectorName(view, item) {
  const end = (which) => {
    const id = item[`${which}_id`];
    const other = id && view.item(id);
    return other ? view.titleOf(other) : "a point";
  };
  const arrow = item.arrow || "end";
  const how = arrow === "both" ? ", two way" : arrow === "none" ? ", no arrows" : "";
  return `Connector from ${end("from")} to ${end("to")}${item.label ? `: ${item.label}` : ""}${how}`;
}

// The elements for one connector: [line, handle].
export function connectorEls(view, item, { selected, current }) {
  const line = svg("svg", { class: `cv-conn${item.dashed ? " is-dashed" : ""}${item.tone ? " has-tone" : ""}`, "aria-hidden": "true", "data-id": item.id });
  if (item.tone) line.style.setProperty("--item-tone", `var(--tone-${item.tone})`);
  line.append(svg("path", { class: "cv-conn-hit" }), svg("path", { class: "cv-conn-line" }), svg("g", { class: "cv-conn-arrows" }));
  const name = connectorName(view, item);
  const handle = h("div", {
    role: "button",
    class: `cv-tile cv-conn-handle${item.label ? "" : " is-empty"}${selected ? " is-selected" : ""}${item.locked ? " is-locked" : ""}${item.tone ? " has-tone" : ""}`,
    tabindex: current ? "0" : "-1",
    dataset: { id: item.id, connector: "1" },
    "aria-label": `${name}${item.locked ? ", locked" : ""}${selected ? ", selected" : ""}`,
    "aria-pressed": String(selected),
  }, item.label || "");
  if (item.tone) handle.style.setProperty("--item-tone", `var(--tone-${item.tone})`);
  return [line, handle];
}

// Where a connector's end is: an item's box (where it's drawn now), or its point.
function anchor(view, end) {
  if (!end.id) return { point: { x: end.x, y: end.y } };
  const el = view.itemEls.get(end.id);
  if (!el) return null;
  const x = parseFloat(el.style.left);
  const y = parseFloat(el.style.top);
  // A handle sits on its centre (transform); tiles at their top-left corner.
  if (el.classList.contains("cv-conn-handle")) return { point: { x, y } };
  return { box: { x, y, w: el.offsetWidth, h: el.offsetHeight } };
}

const centreOf = (a) => (a.point ? a.point : { x: a.box.x + a.box.w / 2, y: a.box.y + a.box.h / 2 });
const exit = (a, toward) => {
  if (a.point) return a.point;
  const c = centreOf(a);
  return boxExit(c, { w: a.box.w / 2 + 4, h: a.box.h / 2 + 4 }, toward.x - c.x, toward.y - c.y);
};

/**
 * The line's geometry: { d, mid, arrows: [{ at, angle }] }, or null when an end
 * isn't drawn. `override` puts an end elsewhere (an end being dragged).
 */
export function geometry(view, item, override = {}) {
  const from = override.from ? { point: override.from } : anchor(view, endOf(item, "from"));
  const to = override.to ? { point: override.to } : anchor(view, endOf(item, "to"));
  if (!from || !to) return null;
  const shape = item.shape || "straight";
  let s;
  let e;
  let d;
  let mid;
  let startAngle;
  let endAngle;
  if (shape === "elbow") {
    const a = centreOf(from);
    const b = centreOf(to);
    const across = Math.abs(b.x - a.x) >= Math.abs(b.y - a.y);
    const side = (box, c, sign) => (box.point ? box.point
      : across ? { x: c.x + sign * (box.box.w / 2 + 4), y: c.y } : { x: c.x, y: c.y + sign * (box.box.h / 2 + 4) });
    s = side(from, a, across ? Math.sign(b.x - a.x) || 1 : Math.sign(b.y - a.y) || 1);
    e = side(to, b, across ? Math.sign(a.x - b.x) || 1 : Math.sign(a.y - b.y) || 1);
    if (across) {
      const mx = (s.x + e.x) / 2;
      d = `M${s.x},${s.y} H${mx} V${e.y} H${e.x}`;
      mid = { x: mx, y: (s.y + e.y) / 2 };
      startAngle = Math.atan2(0, s.x - mx);
      endAngle = Math.atan2(0, e.x - mx);
    } else {
      const my = (s.y + e.y) / 2;
      d = `M${s.x},${s.y} V${my} H${e.x} V${e.y}`;
      mid = { x: (s.x + e.x) / 2, y: my };
      startAngle = Math.atan2(s.y - my, 0);
      endAngle = Math.atan2(e.y - my, 0);
    }
  } else {
    s = exit(from, centreOf(to));
    e = exit(to, centreOf(from));
    if (shape === "curved") {
      const dx = e.x - s.x;
      const dy = e.y - s.y;
      const bend = 0.25;
      const c = { x: (s.x + e.x) / 2 - dy * bend, y: (s.y + e.y) / 2 + dx * bend };
      d = `M${s.x},${s.y} Q${c.x},${c.y} ${e.x},${e.y}`;
      mid = { x: (s.x + 2 * c.x + e.x) / 4, y: (s.y + 2 * c.y + e.y) / 4 };
      startAngle = Math.atan2(s.y - c.y, s.x - c.x);
      endAngle = Math.atan2(e.y - c.y, e.x - c.x);
    } else {
      d = `M${s.x},${s.y} L${e.x},${e.y}`;
      mid = { x: (s.x + e.x) / 2, y: (s.y + e.y) / 2 };
      startAngle = Math.atan2(s.y - e.y, s.x - e.x);
      endAngle = Math.atan2(e.y - s.y, e.x - s.x);
    }
  }
  const arrow = item.arrow || "end";
  const arrows = [];
  if (arrow !== "none") arrows.push({ at: e, angle: endAngle });
  if (arrow === "both") arrows.push({ at: s, angle: startAngle });
  return { d, mid, start: s, end: e, arrows };
}

const arrowPath = ({ at, angle }) => {
  const p1 = { x: at.x - 9 * Math.cos(angle - 0.45), y: at.y - 9 * Math.sin(angle - 0.45) };
  const p2 = { x: at.x - 9 * Math.cos(angle + 0.45), y: at.y - 9 * Math.sin(angle + 0.45) };
  return `M${at.x},${at.y} L${p1.x},${p1.y} L${p2.x},${p2.y} Z`;
};

// Every connector drawn again from where its ends are now (a drag, a nudge).
export function drawConnectors(view) {
  for (const [id, { line, handle }] of view.connEls) {
    const item = view.item(id);
    const geo = item && geometry(view, item, view.endDrag?.id === id ? view.endDrag.override : {});
    line.style.display = geo ? "" : "none";
    handle.style.display = geo ? "" : "none";
    if (!geo) continue;
    for (const path of line.querySelectorAll(".cv-conn-hit, .cv-conn-line")) path.setAttribute("d", geo.d);
    line.querySelector(".cv-conn-arrows").replaceChildren(...geo.arrows.map((a) => svg("path", { d: arrowPath(a), class: "cv-conn-arrow" })));
    handle.style.left = `${geo.mid.x}px`;
    handle.style.top = `${geo.mid.y}px`;
  }
  drawGrips(view);
}

// The two ends of the one selected connector, as grips the mouse can drag onto
// another item or the board (the keyboard has the menu's Attach and Let go).
function drawGrips(view) {
  view.grips?.forEach((g) => g.remove());
  view.grips = [];
  if (view.selected.size !== 1 || view.embed) return;
  const [id] = view.selected;
  const item = view.item(id);
  if (!isConnector(item) || item.locked || !view.connEls.has(id)) return;
  const geo = geometry(view, item, view.endDrag?.id === id ? view.endDrag.override : {});
  if (!geo) return;
  for (const [end, at] of [["from", geo.start], ["to", geo.end]]) {
    const grip = h("div", { class: "cv-conn-end", "aria-hidden": "true", dataset: { id, end }, style: { left: `${at.x}px`, top: `${at.y}px` } });
    view.layer.append(grip);
    view.grips.push(grip);
  }
}

// --- the mouse: drawing a new connector, and dragging an end ---

// The item (other than `except`) under a page point, or "".
function itemAt(view, clientX, clientY, except = "") {
  for (const el of document.elementsFromPoint(clientX, clientY)) {
    const tile = el.closest?.(".cv-tile");
    if (tile && view.layer.contains(tile) && tile.dataset.id !== except && !tile.classList.contains("cv-conn-handle")) return tile.dataset.id;
  }
  return "";
}

// In Connect mode, a press on an item draws a line to wherever it's let go: an
// item joins them, the board leaves a free end there.
export function pressConnect(view, event, tile) {
  const fromId = tile.dataset.id;
  const draft = svg("svg", { class: "cv-conn is-draft", "aria-hidden": "true" });
  const path = svg("path", { class: "cv-conn-line" });
  draft.append(path);
  view.layer.append(draft);
  const startEl = view.itemEls.get(fromId);
  const start = { x: parseFloat(startEl.style.left) + startEl.offsetWidth / 2, y: parseFloat(startEl.style.top) + startEl.offsetHeight / 2 };
  const move = (moveEvent) => {
    const { sx, sy } = view.pointIn(moveEvent);
    const at = view.toBoard(sx, sy);
    path.setAttribute("d", `M${start.x},${start.y} L${at.x},${at.y}`);
  };
  const end = async (upEvent) => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", end);
    window.removeEventListener("pointercancel", end);
    draft.remove();
    if (upEvent.type === "pointercancel") return;
    const toId = itemAt(view, upEvent.clientX, upEvent.clientY, fromId);
    const { sx, sy } = view.pointIn(upEvent);
    const at = view.toBoard(sx, sy);
    if (!toId && Math.hypot(at.x - start.x, at.y - start.y) < 20) return;  // a click, not a line
    await connect(view, fromId, toId ? { id: toId } : { x: Math.round(at.x), y: Math.round(at.y) });
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", end);
  window.addEventListener("pointercancel", end);
}

// Drag a selected connector's end onto an item (attach) or the board (let go).
export function pressGrip(view, event, grip) {
  const { id, end } = grip.dataset;
  const move = (moveEvent) => {
    const { sx, sy } = view.pointIn(moveEvent);
    view.endDrag = { id, override: { [end]: view.toBoard(sx, sy) } };
    drawConnectors(view);
  };
  const stop = async (upEvent) => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", stop);
    window.removeEventListener("pointercancel", stop);
    const moved = Boolean(view.endDrag);
    view.endDrag = null;
    if (!moved || upEvent.type === "pointercancel") {
      drawConnectors(view);
      return;
    }
    const item = view.item(id);
    const other = item?.[`${end === "from" ? "to" : "from"}_id`];
    const target = itemAt(view, upEvent.clientX, upEvent.clientY, other);
    const { sx, sy } = view.pointIn(upEvent);
    const at = view.toBoard(sx, sy);
    const fields = target
      ? { [`${end}_id`]: target }
      : { [`${end}_id`]: "", [`${end}_x`]: Math.round(at.x), [`${end}_y`]: Math.round(at.y) };
    await view.editItem(id, fields, target ? `attaching the connector to ${view.titleOf(view.item(target))}` : "letting go of the connector's end");
    drawConnectors(view);
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", stop);
  window.addEventListener("pointercancel", stop);
}

// --- making one ---

// A new connector from an item to another item ({ id }) or a point ({ x, y }): one step.
export async function connect(view, fromId, to) {
  const item = { type: "connector", from_id: fromId, ...(to.id ? { to_id: to.id } : { to_x: to.x, to_y: to.y }) };
  try {
    const result = await api.post(`${view.url}/items/insert`, { items: [item] });
    view.apply(result.document);
    const id = result.item_ids[0];
    const made = view.item(id);
    view.record(`connecting ${view.titleOf(view.item(fromId) || {})}${to.id ? ` and ${view.titleOf(view.item(to.id) || {})}` : ""}`,
      { op: "remove", ids: [id] }, { op: "insert", items: view.snapshot([id]) });
    view.select([id]);
    view.setCurrent(id);
    if (view.root.contains(document.activeElement)) view.itemEls.get(id)?.focus({ preventScroll: true });
    announce(`${made ? connectorName(view, made) : "Connector"}. Enter names it.`);
  } catch (error) {
    view.ctx.notify(`Couldn't join them. ${error.message}`);
  }
}

// C: join the two selected items (in the order they were selected), or the
// selected one and the focused one.
export function connectSelected(view) {
  const focused = view.layer.contains(document.activeElement) ? document.activeElement.closest(".cv-tile")?.dataset.id : "";
  const ids = [...view.selected].filter((id) => !isConnector(view.item(id)));
  if (ids.length === 1 && focused && focused !== ids[0] && !isConnector(view.item(focused))) ids.push(focused);
  if (ids.length !== 2) {
    announce("Select two items to join them with a connector.");
    return;
  }
  connect(view, ids[0], { id: ids[1] });
}

// --- following, editing in place ---

// F on a connector: to the end it didn't come from (first the far one). F on an
// item: to its connectors in turn.
export function follow(view, id) {
  const item = view.item(id);
  if (!item) return;
  if (isConnector(item)) {
    const ends = [item.to_id, item.from_id].filter((e) => e && view.itemEls.has(e));
    const target = ends.find((e) => e !== view.cameFrom) || ends[0];
    if (!target) {
      announce("Both ends of this connector are points, not items.");
      return;
    }
    view.cameFrom = id;
    view.itemEls.get(target).focus();
    view.reveal(target);
    return;
  }
  const mine = view.items.filter((i) => isConnector(i) && (i.from_id === id || i.to_id === id) && view.itemEls.has(i.id));
  if (!mine.length) {
    announce(`${view.titleOf(item)} has no connectors.`);
    return;
  }
  const at = mine.findIndex((c) => c.id === view.lastFollowed);
  const next = mine[(at + 1) % mine.length];
  view.lastFollowed = next.id;
  view.cameFrom = id;
  view.itemEls.get(next.id).focus();
  view.reveal(next.id);
}

// Enter on a connector: its label, typed where it shows. Enter keeps, Escape doesn't.
export function editLabel(view, id) {
  const item = view.item(id);
  const handle = view.itemEls.get(id);
  if (!item || !handle) return;
  if (item.locked) {
    announce("This connector is locked. Unlock it to change it.");
    return;
  }
  const input = h("input", { type: "text", class: "cv-conn-input", value: item.label || "", maxlength: 200, "aria-label": "Connector label", autocomplete: "off" });
  handle.replaceChildren(input);
  handle.classList.add("is-editing");
  view.labelEditing = true;
  input.focus();
  input.select();
  let done = false;
  const finish = async (keep) => {
    if (done) return;
    done = true;
    view.labelEditing = false;
    const label = input.value.trim();
    if (keep && label !== (item.label || "")) {
      await view.editItem(id, { label }, label ? "naming the connector" : "clearing the connector's label");
    } else {
      view.render();
    }
    view.itemEls.get(id)?.focus({ preventScroll: true });
  };
  input.addEventListener("keydown", (event) => {
    event.stopPropagation();
    if (event.key === "Enter") {
      event.preventDefault();
      finish(true);
    } else if (event.key === "Escape") {
      event.preventDefault();
      finish(false);
    }
  });
  input.addEventListener("blur", () => finish(true));
}

// --- the menu ---

export function connectorMenuItems(view, id) {
  const item = view.item(id);
  if (!item) return [];
  const locked = Boolean(item.locked);
  const set = (fields, label) => () => view.editItem(id, fields, label);
  const others = [...view.selected].filter((s) => s !== id && !isConnector(view.item(s)));
  const attachTo = others.length === 1 ? others[0] : "";
  const cards = [item.from_id, item.to_id].map((e) => e && view.item(e)).filter((e) => e?.card_id);
  return [
    { label: "Edit label", icon: "pen", hint: "Enter", disabled: locked, onSelect: () => editLabel(view, id) },
    { label: "Go to the other end", icon: "arrow-right", hint: "F", onSelect: () => follow(view, id) },
    { heading: "Arrows" },
    ...Object.entries(DIRECTIONS).map(([key, label]) => ({ label, checked: (item.arrow || "end") === key, disabled: locked, onSelect: set({ arrow: key }, `setting the connector to ${label.toLowerCase()}`) })),
    { label: "Reverse", disabled: locked, onSelect: set(reversed(item), "reversing the connector") },
    { heading: "Line" },
    ...Object.entries(SHAPES).map(([key, label]) => ({ label, checked: (item.shape || "straight") === key, disabled: locked, onSelect: set({ shape: key }, `making the connector ${label.toLowerCase()}`) })),
    { label: "Dashed", checkbox: true, checked: Boolean(item.dashed), disabled: locked, onSelect: set({ dashed: !item.dashed }, item.dashed ? "making the connector solid" : "making the connector dashed") },
    { heading: "Ends" },
    ...(["from", "to"].flatMap((end) => {
      const word = end === "from" ? "start" : "end";
      return [
        item[`${end}_id`] ? { label: `Let go of the ${word}`, disabled: locked, onSelect: () => letGo(view, id, end) } : null,
        attachTo && attachTo !== item[`${end === "from" ? "to" : "from"}_id`]
          ? { label: `Attach the ${word} to ${view.titleOf(view.item(attachTo))}`, disabled: locked, onSelect: set({ [`${end}_id`]: attachTo }, `attaching the connector's ${word}`) } : null,
      ].filter(Boolean);
    })),
    ...(cards.length === 2 ? [{ separator: true }, { label: "Make this a relation…", icon: "link", onSelect: () => makeRelation(view, id) }] : []),
  ];
}

const reversed = (item) => ({
  from_id: item.to_id || "", to_id: item.from_id || "",
  from_x: item.to_x || 0, from_y: item.to_y || 0, to_x: item.from_x || 0, to_y: item.from_y || 0,
});

// An end let go stays where it's drawn now.
function letGo(view, id, end) {
  const item = view.item(id);
  const geo = item && geometry(view, item);
  if (!geo) return;
  const at = end === "from" ? geo.start : geo.end;
  view.editItem(id, { [`${end}_id`]: "", [`${end}_x`]: Math.round(at.x), [`${end}_y`]: Math.round(at.y) }, `letting go of the connector's ${end === "from" ? "start" : "end"}`);
}

// --- "Make this a relation…": a real relation between the two cards it joins ---

export function makeRelation(view, id) {
  const item = view.item(id);
  const from = view.item(item?.from_id);
  const to = view.item(item?.to_id);
  if (!from?.card_id || !to?.card_id) return;
  const { store } = view.ctx;
  const types = store.world?.relation_types || [];
  const title = (i) => store.getDoc("card", i.card_id)?.title || "a card";
  const fid = uid("mr-");
  const dialog = dialogShell("Make this a relation");
  const select = h("select", { id: `${fid}-type`, name: "relation" },
    ...types.map((t) => h("option", { value: t.id }, t.label)));
  const reverse = h("input", { type: "checkbox", id: `${fid}-rev` });
  const keep = h("input", { type: "radio", name: "line", value: "keep", id: `${fid}-keep`, checked: true });
  const drop = h("input", { type: "radio", name: "line", value: "remove", id: `${fid}-drop` });
  const reads = h("p", { class: "form-hint", "aria-live": "polite" });
  const update = () => {
    const type = types.find((t) => t.id === select.value);
    const [a, b] = reverse.checked ? [to, from] : [from, to];
    reads.textContent = type ? `${title(a)} ${type.label} ${title(b)}.` : "";
  };
  select.addEventListener("change", update);
  reverse.addEventListener("change", update);
  const error = h("p", { class: "form-error", role: "alert" });
  const submit = h("button", { type: "submit", class: "button primary", disabled: !types.length }, "Make relation");
  const cancel = h("button", { type: "button", class: "button ghost" }, "Cancel");
  cancel.addEventListener("click", () => dialog.close(""));
  const form = h("form", { class: "dialog-body" },
    types.length ? h("div", { class: "form-field" }, h("label", { for: `${fid}-type` }, "Relation"), select)
      : h("p", {}, "This world has no relation types yet."),
    h("div", { class: "form-check" }, reverse, h("label", { for: `${fid}-rev` }, "The other way round")),
    reads,
    h("fieldset", { class: "form-field cv-fieldset" }, h("legend", {}, "The canvas line"),
      h("div", { class: "form-check" }, keep, h("label", { for: `${fid}-keep` }, "Keep it")),
      h("div", { class: "form-check" }, drop, h("label", { for: `${fid}-drop` }, "Take it off (the relation's own line shows instead)"))),
    error,
    h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }), cancel, submit));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const type = types.find((t) => t.id === select.value);
    if (!type) return;
    const [a, b] = reverse.checked ? [to, from] : [from, to];
    const link = { card: a.card_id, target: b.card_id, relation: type.id };
    submit.disabled = true;
    try {
      const card = await api.post(`${urls.card(store.worldId, link.card)}/links`, { target_card_id: link.target, relation: link.relation });
      store.setCard(card, "server");
      const ops = [{ op: "link", ...link, add: true }];
      const undo = [{ op: "link", ...link, add: false }];
      if (drop.checked) {
        const back = view.snapshot([id]);
        await view.runOp({ op: "remove", ids: [id] });
        ops.push({ op: "remove", ids: [id] });
        undo.unshift({ op: "insert", items: back });
      }
      view.record(`making a “${type.label}” relation`, { op: "batch", ops: undo }, { op: "batch", ops });
      if (!view.doc.data.show_relations) view.ctx.notify("Relation lines are hidden on this canvas: Relation lines shows them.");
      announce(`Made a relation: ${title(a)} ${type.label} ${title(b)}.`);
      dialog.close("ok");
    } catch (failure) {
      error.textContent = failure.message || "Something went wrong.";
      submit.disabled = false;
    }
  });
  // Back on the board: the line if it's kept, else the card it started from.
  dialog.addEventListener("close", () => setTimeout(() => {
    if (view.root.contains(document.activeElement) && document.activeElement !== view.surface) return;
    const back = view.itemEls.get(id) || view.itemEls.get(from.id);
    if (back) back.focus({ preventScroll: true });
    else view.focusBoard();
  }, 0));
  dialog.append(form);
  document.body.append(dialog);
  update();
  dialog.showModal();
  (types.length ? select : cancel).focus();
}
