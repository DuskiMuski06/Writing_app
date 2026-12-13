// Right-click menus for the items inside panes (P3 of §19): canvas tiles and
// notes, timeline entries, card dates and scenes, relation nodes, filter rows,
// words, matrix rows, card names, tag chips, a chapter's side rows, recent
// documents. Each menu gathers only what the item already does through its click,
// its buttons and its keys, mostly by pressing those same buttons, so an action
// can't drift from its button. An item that stands for a document then gets a
// separator and that document's own ⋯ menu, unchanged. Anything that removes
// something comes last in its group, in the danger style, and does exactly what
// its × button or Delete key does, Undo included.
//
// workspace.js asks `itemMenuFor(target, env)`; the innermost matching item
// decides first. A menu is { label, target, focus, items() }, or { run } for an
// item whose own button already opens a list (a tag naming several cards).
// null lets an outer item (or the pane) decide; false keeps the browser's menu.
import { getKind } from "./kinds/index.js";

// A click as the item's own handler expects it; Ctrl+click is its other way of opening.
const press = (el, { ctrl = false } = {}) => el?.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, ctrlKey: ctrl, view: window }));
const split = (value) => {
  const at = value.indexOf(":");
  return [value.slice(0, at), value.slice(at + 1)];
};
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

function docItems(env, kind, id, anchor) {
  if (kind !== "chapter" && !env.ctx.store.getDoc(kind, id)) return [];
  return getKind(kind)?.menuItems?.(id, { ...env.ctx, anchor }) || [];
}

const withDoc = (place, more) => (more.length ? [...place, { separator: true }, ...more] : place);
const titleOf = (env, kind, id) => env.ctx.store.getDoc(kind, id)?.title || "";
const menu = (label, el, items, focus = el) => ({ label, target: el, focus, items });

// "Open" and "Open beside" when a plain click opens it here; "Open beside" alone
// when a plain click already opens it beside.
function openItems(el, here, noun = "") {
  const what = noun ? ` ${noun}` : "";
  return here
    ? [{ label: `Open${what}`, icon: "file", onSelect: () => press(el) },
      { label: `Open${what} beside`, icon: "columns", hint: "Ctrl+click", onSelect: () => press(el, { ctrl: true }) }]
    : [{ label: `Open${what} beside`, icon: "columns", onSelect: () => press(el) }];
}

// --- card names, and the other names (.ref) that open something ---

function refMenu(el, env, target = el) {
  if (el.dataset.card) {
    const id = el.dataset.card;
    const place = openItems(el, el.dataset.opens === "here");
    // In a card's Links, the row's × takes the link away.
    const remove = el.closest("li")?.querySelector(".link-remove");
    if (remove) place.push({ label: "Remove link", icon: "trash", danger: true, onSelect: () => press(remove) });
    return menu(`Actions for ${titleOf(env, "card", id)}`, target, () => withDoc(place, docItems(env, "card", id, el)), el);
  }
  if (el.dataset.doc) {
    const [kind, id] = split(el.dataset.doc);
    return menu(`Actions for ${titleOf(env, kind, id)}`, target,
      () => withDoc(openItems(el, el.dataset.opens === "here", getKind(kind)?.singular?.toLowerCase() || ""), docItems(env, kind, id, el)), el);
  }
  const fk = el.dataset.fk || "";
  if (fk.startsWith("plan:")) {  // "Appears in": the plan
    const id = fk.slice(5);
    return menu(`Actions for ${titleOf(env, "plan", id)}`, target, () => withDoc(openItems(el, true, "plan"), docItems(env, "plan", id, el)), el);
  }
  if (fk.startsWith("open:")) {
    const parts = fk.slice(5).split(":");
    if (parts.length === 1) {  // "Written in chapters": plan~chapter
      return menu("Chapter actions", target, () => withDoc(openItems(el, true, "chapter"), docItems(env, "chapter", parts[0], el)), el);
    }
    const [, kind, id] = parts;  // "Mentioned in": via, the source's kind and id
    return menu("Mentioned in", target,
      () => withDoc(openItems(el, true), kind === "card" ? docItems(env, "card", id, el) : []), el);
  }
  if (el.matches(".tl-scene, .ap-scene")) return sceneMenu(el, target);
  return false;  // a name with no menu of its own yet (see §19's report)
}

// A scene shown somewhere other than its plan: only the ways to open the plan there.
function sceneMenu(el, target = el) {
  const opensHere = el.matches(".ap-scene, .ap-cell");  // "Appears in" opens here, Ctrl+click beside
  return menu("Scene", target, () => (opensHere
    ? [{ label: "Open plan at this scene", icon: "plan", onSelect: () => press(el) },
      { label: "Open it beside", icon: "columns", hint: "Ctrl+click", onSelect: () => press(el, { ctrl: true }) }]
    : [{ label: "Open plan at this scene", icon: "plan", onSelect: () => press(el) },
      { label: "Open it here", icon: "file", hint: "Ctrl+click", onSelect: () => press(el, { ctrl: true }) }]));
}

// --- the canvas ---

function canvasMenu(el, env) {
  const view = env.view;
  const id = el.dataset.id;
  const item = view?.item?.(id);
  if (!item) return false;
  const connector = item.type === "connector";
  const frame = item.type === "frame";
  const checklist = item.type === "checklist";
  const stroke = item.type === "stroke";
  const note = !item.card_id && !connector && !frame && !checklist && !stroke;
  const selected = view.selected.has(id);
  // Inside a selection, Remove takes the whole selection, as Delete does; outside
  // it, only this tile, and the selection stays as it was.
  const ids = selected && view.selected.size > 1 ? [...view.selected] : [id];
  const toggle = {
    label: selected ? "Deselect" : "Select", hint: "Space",
    onSelect: () => {
      const next = new Set(view.selected);
      if (selected) next.delete(id);
      else next.add(id);
      view.select([...next], { announceIt: true });
    },
  };
  let what;
  if (ids.length > 1) {
    const kinds = ids.map((i) => view.item(i)).map((i) => (["connector", "frame", "checklist", "stroke"].includes(i?.type) ? i.type : i?.card_id ? "card" : "note"));
    const counted = ["card", "note", "checklist", "frame", "connector", "stroke"].map((k) => [k, kinds.filter((x) => x === k).length]).filter(([, n]) => n);
    what = `Remove ${counted.map(([k, n]) => plural(n, k === "stroke" ? "drawing" : k)).join(" and ")} from canvas`;
  } else {
    what = frame ? "Delete frame" : connector ? "Delete connector" : checklist ? "Delete checklist" : stroke ? "Delete drawing" : note ? "Delete note" : "Remove from canvas";
  }
  // Locked items stay on (§25); Remove is there, greyed, to say why.
  const allLocked = ids.every((i) => view.item(i)?.locked);
  const remove = { label: allLocked ? `${what} (locked)` : what, icon: "trash", danger: true, hint: "Delete", disabled: allLocked, onSelect: () => view.remove(ids) };
  // Copy, lock, arrange and the rest act on the same items as Remove (§25).
  const edit = () => (view.editItems ? [{ separator: true }, ...view.editItems(ids, { forItems: true }), { separator: true }] : []);
  if (frame) {
    return menu("Frame actions", el, () => [...view.frameMenu(id), toggle, ...edit(), remove]);
  }
  if (connector) {
    return menu("Connector actions", el, () => [...view.connectorMenu(id), { separator: true }, toggle, ...edit(), remove]);
  }
  if (stroke) {
    return menu("Drawing actions", el, () => [toggle, ...edit(), remove]);
  }
  if (checklist) {
    return menu("Checklist actions", el, () => [{ label: "Edit checklist", icon: "pen", hint: "Enter", disabled: Boolean(item.locked), onSelect: () => view.openItem(id) }, toggle, ...edit(), remove]);
  }
  if (note) {
    return menu("Note actions", el, () => [{ label: "Edit note", icon: "pen", hint: "Enter", disabled: Boolean(item.locked), onSelect: () => view.openItem(id) }, toggle, ...edit(), remove]);
  }
  return menu(`Actions for ${titleOf(env, "card", item.card_id)}`, el, () => withDoc(
    [{ label: "Open beside", icon: "columns", hint: "Enter", onSelect: () => view.openItem(id, { focus: true }) }, toggle, ...edit(), remove],
    docItems(env, "card", item.card_id, el)));
}

// --- timelines ---

function linkedCardItem(env, cardId) {
  return cardId && env.ctx.store.getDoc("card", cardId)
    ? [{ label: "Open linked card", icon: "link", onSelect: () => env.ctx.open("card", cardId, { beside: true }) }]
    : [];
}

function axisMenu(el, env) {
  const axis = env.view?.axis;
  const item = axis?.itemFor(el);
  if (!item) return false;
  if (item.card) {
    const id = item.card.card_id;
    return menu(`Actions for ${titleOf(env, "card", id)}`, el, () => withDoc(
      [{ label: "Open card beside", icon: "columns", hint: "Enter", onSelect: () => axis.activate(item, null) }], docItems(env, "card", id, el)));
  }
  if (item.sceneRef) {
    return menu("Scene", el, () => [
      { label: "Open plan at this scene", icon: "plan", hint: "Enter", onSelect: () => axis.activate(item, null) },
      { label: "Open it here", icon: "file", hint: "Ctrl+click", onSelect: () => axis.activate(item, { ctrlKey: true }) },
    ]);
  }
  return menu("Entry actions", el, () => [
    { label: "Edit entry…", icon: "pen", hint: "Enter", onSelect: () => axis.activate(item, null) },
    ...linkedCardItem(env, item.entry?.card_id),
  ]);
}

function undatedMenu(el, env) {
  if (el.dataset.scene) return sceneMenu(el);
  const entry = (env.view?.doc?.data.entries || []).find((e) => e.id === el.dataset.entry);
  return menu("Entry actions", el, () => [
    { label: "Edit entry…", icon: "pen", onSelect: () => press(el) },
    ...linkedCardItem(env, entry?.card_id),
  ]);
}

function rowMenu(el, env) {
  if (el.classList.contains("is-scene")) return sceneMenu(el.querySelector(".tl-scene"), el);
  if (el.classList.contains("is-card-date")) {
    const ref = el.querySelector(".ref");
    return ref ? refMenu(ref, env, el) : false;
  }
  const title = el.querySelector(".tl-title");
  if (!title) return false;
  const up = el.querySelector("[data-action='up']");
  const down = el.querySelector("[data-action='down']");
  const linked = el.querySelector(".tl-open") || el.querySelector(".tl-linked:not(.tl-place) .ref");
  return menu("Entry actions", el, () => [
    { label: "Edit entry…", icon: "pen", onSelect: () => press(title) },
    ...(up ? [{ label: "Move earlier", icon: "arrow-up", onSelect: () => press(up) }] : []),
    ...(down ? [{ label: "Move later", icon: "arrow-down", onSelect: () => press(down) }] : []),
    ...(linked ? [{ label: "Open linked card", icon: "link", onSelect: () => press(linked) }] : []),
  ], title);
}

// --- relation graphs and saved trees: nodes, and the selected card's name ---
// Read from outside the view (kinds/relations.js is unchanged): its nodes carry
// data-id, and centreOn and openCard are the view's own.

// The graph's view is the pane's view; a saved tree's pane hands it out as
// `.relations` (tree.js).
const relationsView = (env) => [env.view?.relations, env.view]
  .find((view) => typeof view?.centreOn === "function" && typeof view?.openCard === "function") || null;

function nodeMenu(el, env) {
  const view = relationsView(env);
  const id = el.dataset.id;
  if (!view || !id) return false;
  return menu(`Actions for ${titleOf(env, "card", id)}`, el, () => withDoc([
    { label: "Centre on this card", icon: "tree", hint: "Space", onSelect: () => view.centreOn(id, { keepFocus: true }) },
    { label: "Open card beside", icon: "columns", hint: "Enter", onSelect: () => view.openCard(id) },
  ], docItems(env, "card", id, el)));
}

function centreMenu(el, env) {
  const view = relationsView(env);
  const id = view?.state?.focus;
  if (!id) return false;
  return menu(`Actions for ${titleOf(env, "card", id)}`, el, () => withDoc(
    [{ label: "Open card beside", icon: "columns", onSelect: () => press(el) }], docItems(env, "card", id, el)));
}

// --- the rest ---

function tagCardMenu(el, env) {
  const id = el.dataset.cardId;
  if (!id) return { run: () => press(el) };  // a tag naming several cards: its own list
  return menu(`Actions for ${titleOf(env, "card", id)}`, el, () => withDoc(openItems(el, true), docItems(env, "card", id, el)));
}

function chipMenu(el) {
  const remove = el.querySelector(":scope > .chip-remove");
  if (!remove || !el.dataset.singular) return false;  // only a card's tag and alias chips have menus yet
  const link = el.querySelector(":scope > .chip-link");
  const singular = el.dataset.singular || "item";
  const value = el.querySelector(".chip-text")?.textContent || "";
  return menu(`${singular[0].toUpperCase()}${singular.slice(1)} ${value}`, el, () => [
    ...(link ? [
      { label: "Filter by this tag", icon: "filter", onSelect: () => press(link) },
      { label: "Add to the filter", icon: "plus", hint: "Ctrl+click", onSelect: () => press(link, { ctrl: true }) },
    ] : []),
    { label: `Remove ${singular}`, icon: "trash", danger: true, onSelect: () => press(remove) },
  ], link || remove);
}

function mentionRowMenu(el, env) {
  const id = el.dataset.card;
  const button = (start) => el.querySelector(`button[aria-label^='${start}']`);
  const prev = button("Previous");
  const next = button("Next");
  const open = button("Open");
  return menu(`Actions for ${titleOf(env, "card", id)}`, el, () => withDoc([
    ...(prev ? [{ label: "Previous mention", icon: "arrow-up", onSelect: () => press(prev) }] : []),
    ...(next ? [{ label: "Next mention", icon: "arrow-down", onSelect: () => press(next) }] : []),
    ...(open ? [{ label: "Open card beside", icon: "columns", onSelect: () => press(open) }] : []),
  ], id ? docItems(env, "card", id, el) : []), prev || el);
}

function linkRowMenu(el, env) {
  const jump = el.querySelector(".ms-link-jump");
  if (!jump) return false;
  if (el.dataset.jumps) {  // the chapter's own links: go to the next one in the text
    const id = el.dataset.card;
    return menu("Link actions", el, () => withDoc([{ label: "Go to the next one in the text", icon: "arrow-down", onSelect: () => press(jump) }],
      id ? docItems(env, "card", id, el) : []), jump);
  }
  if (!el.dataset.doc) return false;
  const [kind, id] = split(el.dataset.doc);
  return menu(kind === "plan" ? "Planner note" : "Chapter actions", el, () => withDoc(openItems(jump, true), docItems(env, kind, id, el)), jump);
}

const PROVIDERS = [
  [".cv-tile", canvasMenu],
  [".tla-item", axisMenu],
  [".tla-undated-item", undatedMenu],
  [".tl-row", rowMenu],
  [".rel-node", nodeMenu],
  [".rel-centre .ref", centreMenu],
  [".fl-row", (el, env) => menu(`Actions for ${titleOf(env, "card", el.dataset.id)}`, el, () => withDoc(openItems(el, true), docItems(env, "card", el.dataset.id, el)))],
  [".lx-row", (el) => menu("Word", el, () => [{ label: "Open word", icon: "language", onSelect: () => press(el) }])],
  [".mx-rowhead", (el, env) => (el.dataset.card ? menu(`Actions for ${titleOf(env, "card", el.dataset.card)}`, el, () => withDoc(
    [{ label: "Open card beside", icon: "columns", hint: "Enter", onSelect: () => env.ctx.open("card", el.dataset.card, { beside: true }) }],
    docItems(env, "card", el.dataset.card, el))) : false)],
  [".tag-card", tagCardMenu],
  [".ref", refMenu],
  [".ap-cell", (el) => sceneMenu(el)],
  [".mt-row", (el, env) => { const ref = el.querySelector(".ref"); return ref ? refMenu(ref, env, el) : false; }],
  [".link-list li", (el, env) => { const ref = el.querySelector(".ref"); return ref ? refMenu(ref, env, el) : false; }],
  [".wr-snippet", (el, env) => {
    const ref = el.closest(".mt-row")?.querySelector(".ref[data-fk^='open:']");
    const key = ref?.dataset.fk.slice(5);
    return menu("Chapter actions", el, () => withDoc(openItems(el, true, "at this place"), key ? docItems(env, "chapter", key, el) : []));
  }],
  [".chip", chipMenu],
  [".ms-mention-row", mentionRowMenu],
  [".ms-link-row", linkRowMenu],
  [".ms-scene", (el) => { const open = el.querySelector(".ms-scene-open"); return open ? menu("Scene", el, () => [{ label: "Open in planner", icon: "plan", onSelect: () => press(open) }], open) : false; }],
  [".quick-open-item", (el, env) => { const [kind, id] = split(el.dataset.doc || ":"); return id ? menu(`Actions for ${titleOf(env, kind, id)}`, el, () => withDoc(openItems(el, true), docItems(env, kind, id, el))) : false; }],
];

// Items inside panes that have actions of their own but no menu yet: they keep
// the browser's menu rather than show the pane's (see §19's report).
const WITHOUT = ".tla-ov-row, .tla-lane-head, .tla-ghost, .mx-cell, .rel-outline li, .tl-quick-card";

// The innermost item under `target` (inside `root`) that has a menu: a menu,
// { run }, false (the browser's menu), or null (none: the pane decides).
export function itemMenuFor(target, root, env) {
  const found = [];
  PROVIDERS.forEach(([selector, provide], order) => {
    const el = target.closest(selector);
    if (el && root.contains(el)) found.push({ el, provide, order });
  });
  // Deepest first; for the same element, the order above.
  found.sort((a, b) => (a.el === b.el ? a.order - b.order : a.el.contains(b.el) ? 1 : -1));
  for (const { el, provide } of found) {
    const result = provide(el, env);
    if (result) return result;
    if (result === false) return false;
  }
  return target.closest(WITHOUT) && root.contains(target.closest(WITHOUT)) ? false : null;
}
