// Checklists and status labels on a canvas (§25, P5).
//
// A checklist is an item (app/doc_kinds.py: title, lines [{text, done}], w, tone,
// labels), drawn as a tile with its title and its lines, each ticked or not. Enter
// (or a double-click) opens it for editing in place: its title, and a row for each
// line with a checkbox and its text (Enter adds a line below, Backspace on an empty
// line takes it away, Escape or leaving it finishes). A click on a line's box on
// the tile ticks it. Each finished edit, and each tick, is one step of Undo.
//
// Status labels are the world's own (name and tone; none are built in), kept with
// the world (GET/PUT …/status-labels) and put on cards' tiles, notes and
// checklists from their menus. "Manage labels…" adds, renames, recolours and
// deletes them.
import { api, urls } from "../api.js";
import { dialogShell } from "../dialogs.js";
import { announce, h, icon, iconButton, uid } from "../dom.js";

export const isChecklist = (item) => item?.type === "checklist";
export const MAX_LINES = 100;
export const CHECKLIST_W = 240;
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export const checklistTitle = (item) => item.title?.trim() || "Untitled checklist";
const doneCount = (item) => (item.lines || []).filter((l) => l.done).length;

export function checklistTile(view, item, { selected, current }) {
  const lines = item.lines || [];
  const title = checklistTitle(item);
  const tile = h("div", {
    role: "button",
    class: `cv-tile cv-checklist${selected ? " is-selected" : ""}${item.locked ? " is-locked" : ""}${item.tone ? " has-tone" : ""}`,
    tabindex: current ? "0" : "-1",
    dataset: { id: item.id, checklist: "1" },
    style: { left: `${item.x}px`, top: `${item.y}px`, width: `${item.w || CHECKLIST_W}px`, ...(item.tone ? { "--item-tone": `var(--tone-${item.tone})` } : {}) },
    "aria-label": `Checklist: ${title}, ${doneCount(item)} of ${lines.length} done${labelWords(view, item)}${item.locked ? ", locked" : ""}${selected ? ", selected" : ""}`,
    "aria-pressed": String(selected),
  },
    h("span", { class: "cv-checklist-title" }, h("span", { class: "cv-checklist-name" }, title),
      h("span", { class: "cv-checklist-count" }, `${doneCount(item)}/${lines.length}`),
      item.locked ? icon("lock", "icon small cv-tile-flag cv-tile-lock") : null),
    h("span", { class: "cv-checklist-lines" }, ...lines.map((line, index) => h("span", { class: `cv-check-line${line.done ? " is-done" : ""}` },
      h("span", { class: "cv-check-box", dataset: { line: String(index) }, "aria-hidden": "true" }, line.done ? icon("check", "icon small") : null),
      h("span", { class: "cv-check-text" }, line.text || "​")))),
    labelChips(view, item));
  return tile;
}

// A click on a line's box on the tile: ticked or not, one step.
export function tickFromTile(view, id, index) {
  const item = view.item(id);
  if (!item || item.locked) {
    if (item?.locked) announce("This checklist is locked. Unlock it to change it.");
    return;
  }
  const lines = (item.lines || []).map((l, i) => (i === index ? { ...l, done: !l.done } : l));
  const line = lines[index];
  view.editItem(id, { lines }, `${line.done ? "ticking" : "unticking"} “${line.text || "a line"}”`,
    { said: `${line.done ? "Done" : "Not done"}: ${line.text || "a line"}. ${lines.filter((l) => l.done).length} of ${lines.length} done.` });
}

export async function addChecklist(view) {
  if (view.embed || !view.doc || !view.view) return;
  const middle = view.toBoard(view.surface.clientWidth / 2, view.surface.clientHeight / 2);
  const item = { type: "checklist", title: "", lines: [{ text: "", done: false }], x: Math.round(middle.x - CHECKLIST_W / 2), y: Math.round(middle.y - 60) };
  try {
    const result = await api.post(`${view.url}/items/insert`, { items: [item] });
    view.apply(result.document);
    const id = result.item_ids[0];
    view.record("adding a checklist", { op: "remove", ids: [id] }, { op: "insert", items: view.snapshot([id]) });
    view.select([id]);
    view.setCurrent(id);
    announce("Added a checklist. Type its title; Tab goes to its lines.");
    editChecklist(view, id, { isNew: true });
  } catch (error) {
    view.ctx.notify(`Couldn't add a checklist. ${error.message}`);
  }
}

// --- editing in place ---

export function editChecklist(view, id, { isNew = false } = {}) {
  const item = view.item(id);
  const tile = view.itemEls.get(id);
  if (!item || !tile) return;
  if (item.locked) {
    announce("This checklist is locked. Unlock it to change it.");
    return;
  }
  const fid = uid("cl-");
  const titleInput = h("input", { type: "text", class: "cv-checklist-input", value: item.title || "", maxlength: 200, placeholder: "Untitled checklist", "aria-label": "Checklist title", autocomplete: "off" });
  const list = h("ul", { class: "cv-check-edit", "aria-label": "Lines" });
  const status = h("p", { class: "visually-hidden", "aria-live": "polite" });
  const addButton = h("button", { type: "button", class: "button ghost small" }, icon("plus", "icon small"), "Add line");
  const editor = h("div", { class: "cv-tile cv-checklist cv-checklist-editor", role: "group", "aria-label": `Editing checklist ${checklistTitle(item)}`, dataset: { id },
    style: { left: tile.style.left, top: tile.style.top, width: tile.style.width } }, titleInput, list, addButton, status);
  if (item.tone) {
    editor.classList.add("has-tone");
    editor.style.setProperty("--item-tone", `var(--tone-${item.tone})`);
  }
  let count = 0;
  const row = (line = { text: "", done: false }) => {
    count += 1;
    const box = h("input", { type: "checkbox", id: `${fid}-${count}`, checked: Boolean(line.done) });
    const text = h("input", { type: "text", class: "cv-check-input", value: line.text, maxlength: 500, "aria-label": "Line", autocomplete: "off" });
    const remove = iconButton("x", "Remove this line", { class: "icon-button small" });
    const li = h("li", { class: "cv-check-row" }, box, text, remove);
    box.setAttribute("aria-label", "Done");
    remove.addEventListener("click", () => {
      const next = li.nextElementSibling || li.previousElementSibling;
      li.remove();
      (next?.querySelector(".cv-check-input") || addButton).focus();
      status.textContent = "Line removed.";
    });
    text.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        if (list.children.length >= MAX_LINES) {
          status.textContent = `A checklist holds at most ${MAX_LINES} lines.`;
          return;
        }
        const added = row();
        li.after(added);
        added.querySelector(".cv-check-input").focus();
      } else if (event.key === "Backspace" && !text.value && list.children.length > 1) {
        event.preventDefault();
        const previous = li.previousElementSibling || li.nextElementSibling;
        li.remove();
        const input = previous.querySelector(".cv-check-input");
        input.focus();
        input.setSelectionRange(input.value.length, input.value.length);
        status.textContent = "Line removed.";
      }
    });
    return li;
  };
  list.append(...(item.lines?.length ? item.lines : [{ text: "", done: false }]).map(row));
  titleInput.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    list.querySelector(".cv-check-input")?.focus();
  });
  addButton.addEventListener("click", () => {
    if (list.children.length >= MAX_LINES) return;
    const added = row();
    list.append(added);
    added.querySelector(".cv-check-input").focus();
  });
  tile.replaceWith(editor);
  view.itemEls.delete(id);
  view.labelEditing = true;
  // As a note's editor does, this holds the board's redraws until it's finished.
  view.editor = { pending: false, el: editor, save: async () => true, finish: async ({ focus } = {}) => { await finish(true, { focus }); return true; }, stop: () => {} };
  titleInput.focus();

  let done = false;
  const read = () => ({
    title: titleInput.value.trim(),
    lines: [...list.children].map((li) => ({ text: li.querySelector(".cv-check-input").value.trim(), done: li.querySelector("input[type=checkbox]").checked }))
      .filter((l, i, all) => l.text || all.length === 1 || l.done),
  });
  async function finish(keep, { focus = true } = {}) {
    if (done) return;
    done = true;
    view.labelEditing = false;
    view.editor = null;
    const next = read();
    if (!next.lines.length) next.lines = [{ text: "", done: false }];
    const same = next.title === (item.title || "") && JSON.stringify(next.lines) === JSON.stringify((item.lines || []).map((l) => ({ text: l.text, done: Boolean(l.done) })));
    editor.remove();
    if (keep && !same) await view.editItem(id, next, isNew ? "writing the new checklist" : `editing the checklist “${checklistTitle({ title: next.title })}”`, { said: "" });
    else view.render();
    if (focus) view.itemEls.get(id)?.focus({ preventScroll: true });
  }
  editor.addEventListener("keydown", (event) => {
    event.stopPropagation();
    if (event.key === "Escape") {
      event.preventDefault();
      finish(true);
    }
  });
  editor.addEventListener("pointerdown", (event) => event.stopPropagation());
  editor.addEventListener("focusout", () => setTimeout(() => {
    if (!done && !editor.contains(document.activeElement) && document.hasFocus()) finish(true, { focus: false });
  }, 0));
}

// --- status labels ---

export const worldLabels = (view) => view.ctx.store.world?.status_labels || [];

function labelWords(view, item) {
  const names = (item.labels || []).map((lid) => worldLabels(view).find((l) => l.id === lid)?.name).filter(Boolean);
  return names.length ? `, labelled ${names.join(", ")}` : "";
}

export const labelSuffix = labelWords;

export function labelChips(view, item) {
  const labels = (item.labels || []).map((lid) => worldLabels(view).find((l) => l.id === lid)).filter(Boolean);
  if (!labels.length) return null;
  return h("span", { class: "cv-labels", "aria-hidden": "true" }, ...labels.map((l) => h("span", {
    class: `cv-label${l.tone ? " has-tone" : ""}`, style: l.tone ? { "--item-tone": `var(--tone-${l.tone})` } : {},
  }, l.name)));
}

// Menu items: a checkbox for each of the world's labels, on the items given, and Manage labels….
export function labelItems(view, ids) {
  const items = ids.map((id) => view.item(id)).filter((i) => i && (i.card_id || !i.type || i.type === "note" || i.type === "checklist"));
  if (!items.length) return [];
  const free = items.filter((i) => !i.locked);
  const labels = worldLabels(view);
  return [
    { heading: "Status labels" },
    ...labels.map((label) => {
      const on = items.every((i) => (i.labels || []).includes(label.id));
      return {
        label: label.name, checkbox: true, checked: on, disabled: !free.length,
        onSelect: () => view.editMany(free.map((i) => i.id), (i) => ({
          labels: on ? (i.labels || []).filter((x) => x !== label.id) : [...new Set([...(i.labels || []), label.id])].slice(0, 12),
        }), `${on ? "taking the label “" : "labelling “"}${label.name}”${on ? " off " : " on "}${view.count(free)}`),
      };
    }),
    { label: labels.length ? "Manage labels…" : "Make a status label…", icon: "tag", onSelect: () => manageLabels(view) },
  ];
}

// Add, rename, recolour and delete the world's labels; saved together.
export function manageLabels(view) {
  const { store } = view.ctx;
  const dialog = dialogShell("Status labels");
  const list = h("ul", { class: "cv-label-edit" });
  const error = h("p", { class: "form-error", role: "alert" });
  const note = h("p", { class: "form-hint" }, "Labels belong to this world and show on canvas tiles, notes and checklists. None come built in.");
  let count = 0;
  const row = (label = { id: "", name: "", tone: 0 }) => {
    count += 1;
    const name = h("input", { type: "text", value: label.name, maxlength: 40, "aria-label": "Label name", placeholder: "Label name", autocomplete: "off" });
    const tone = h("select", { "aria-label": "Label colour" }, h("option", { value: "0" }, "No colour"),
      ...[1, 2, 3, 4, 5, 6].map((t) => h("option", { value: String(t) }, `Colour ${t}`)));
    tone.value = String(label.tone || 0);
    const swatch = h("span", { class: "cv-label has-tone cv-label-preview", "aria-hidden": "true" });
    const paint = () => {
      swatch.textContent = name.value.trim() || "Label";
      swatch.style.setProperty("--item-tone", Number(tone.value) ? `var(--tone-${tone.value})` : "var(--text-muted)");
    };
    name.addEventListener("input", paint);
    tone.addEventListener("change", paint);
    paint();
    const remove = iconButton("trash", "Delete this label", { class: "icon-button small" });
    const li = h("li", { class: "cv-label-row", dataset: { id: label.id } }, name, tone, swatch, remove);
    remove.addEventListener("click", () => {
      const next = li.nextElementSibling || li.previousElementSibling;
      li.remove();
      (next?.querySelector("input") || add).focus();
    });
    return li;
  };
  list.append(...worldLabels(view).map(row));
  const add = h("button", { type: "button", class: "button ghost small" }, icon("plus", "icon small"), "Add label");
  add.addEventListener("click", () => {
    const li = row();
    list.append(li);
    li.querySelector("input").focus();
  });
  const save = h("button", { type: "submit", class: "button primary" }, "Save labels");
  const cancel = h("button", { type: "button", class: "button ghost" }, "Cancel");
  cancel.addEventListener("click", () => dialog.close(""));
  const form = h("form", { class: "dialog-body" }, note, list, add, error, h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }), cancel, save));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const labels = [...list.children].map((li) => ({ id: li.dataset.id || "", name: li.querySelector("input").value.trim(), tone: Number(li.querySelector("select").value) }))
      .filter((l) => l.name);
    save.disabled = true;
    try {
      await api.put(`${urls.world(store.worldId)}/status-labels`, labels);
      await store.refreshWorld();
      view.render();
      announce(`Saved ${plural(labels.length, "status label")}.`);
      dialog.close("ok");
    } catch (failure) {
      error.textContent = failure.message || "Something went wrong.";
      save.disabled = false;
    }
  });
  dialog.addEventListener("close", () => setTimeout(() => { if (!view.root.contains(document.activeElement)) view.focusBoard(); }, 0));
  dialog.append(form);
  document.body.append(dialog);
  dialog.showModal();
  (list.querySelector("input") || add).focus();
}
