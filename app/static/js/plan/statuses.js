// Editing a plan's status list: rename, reorder, add and remove labels. A
// renamed status is renamed on its scenes too; a removed one stays on its
// scenes, shown as "other", until they're given another.
import { dialogShell } from "../dialogs.js";
import { announce, h, icon, iconButton, uid } from "../dom.js";

export function editStatuses(view) {
  const { data } = view.doc;
  const counts = new Map();
  for (const chapter of data.chapters) for (const scene of chapter.scenes) counts.set(scene.status, (counts.get(scene.status) || 0) + 1);
  // Each row remembers the label it started as, so an edit is a rename.
  let rows = data.statuses.map((label) => ({ key: uid("st-"), original: label, value: label }));

  const dialog = dialogShell("Statuses");
  dialog.classList.add("pl-status-dialog");
  const list = h("ol", { class: "pl-status-rows" });
  const note = h("p", { class: "hint" }, "Scenes keep a status that's removed, shown as “other”, until you give them another. Renaming a status renames it on its scenes.");
  const error = h("p", { class: "form-error", role: "alert" });
  const add = h("button", { type: "button", class: "button ghost small" }, icon("plus", "icon small"), "Add a status");
  const save = h("button", { type: "submit", class: "button primary" }, "Save");
  const cancel = h("button", { type: "button", class: "button ghost" }, "Cancel");
  cancel.addEventListener("click", () => dialog.close(""));
  const form = h("form", { class: "dialog-body" }, note, list, add, error,
    h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }), cancel, save));
  dialog.append(form);

  const render = (focusKey, part = "input") => {
    list.replaceChildren(...rows.map((row, i) => {
      const input = h("input", { type: "text", class: "link-input", maxlength: 40, value: row.value, "aria-label": `Status ${i + 1}`,
        dataset: { key: row.key }, "aria-describedby": `${row.key}-e` });
      input.addEventListener("input", () => { row.value = input.value; });
      const used = row.original ? counts.get(row.original) || 0 : 0;
      const up = iconButton("arrow-up", `Move ${row.value || "status"} up`, { class: "icon-button", disabled: i === 0, dataset: { part: "up" } });
      const down = iconButton("arrow-down", `Move ${row.value || "status"} down`, { class: "icon-button", disabled: i === rows.length - 1, dataset: { part: "down" } });
      const remove = iconButton("x", `Remove ${row.value || "status"}`, { class: "icon-button", disabled: rows.length === 1, dataset: { part: "remove" } });
      up.addEventListener("click", () => { [rows[i - 1], rows[i]] = [rows[i], rows[i - 1]]; render(row.key, i - 1 === 0 ? "down" : "up"); });
      down.addEventListener("click", () => { [rows[i + 1], rows[i]] = [rows[i], rows[i + 1]]; render(row.key, i + 1 === rows.length - 1 ? "up" : "down"); });
      remove.addEventListener("click", () => {
        rows = rows.filter((other) => other !== row);
        announce(`Removed ${row.value || "a status"}.${used ? ` Its ${used} ${used === 1 ? "scene keeps" : "scenes keep"} it as “other”.` : ""}`);
        render(rows[Math.min(i, rows.length - 1)]?.key);
      });
      return h("li", { class: "pl-status-row", dataset: { key: row.key } }, input,
        h("span", { class: "pl-status-used" }, row.original ? `${used} ${used === 1 ? "scene" : "scenes"}` : "new"),
        up, down, remove, h("p", { class: "form-error pl-field-error", id: `${row.key}-e` }));
    }));
    if (focusKey) {
      const li = list.querySelector(`li[data-key="${focusKey}"]`);
      (li?.querySelector(`[data-part="${part}"]:not(:disabled)`) || li?.querySelector("input"))?.focus();
    }
  };
  add.addEventListener("click", () => {
    const row = { key: uid("st-"), original: null, value: "" };
    rows.push(row);
    render(row.key);
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.textContent = "";
    for (const p of list.querySelectorAll(".pl-field-error")) p.textContent = "";
    const statuses = rows.map((row) => row.value);
    const renames = Object.fromEntries(rows.filter((row) => row.original && row.value.trim() && row.value.trim() !== row.original)
      .map((row) => [row.original, row.value.trim()]));
    save.disabled = true;
    try {
      const answer = await view.request("put", "/statuses", { statuses, renames }, { quiet: true });
      dialog.close("ok");
      announce(`Statuses saved.${answer.renamed ? ` ${answer.renamed} ${answer.renamed === 1 ? "scene" : "scenes"} renamed.` : ""}`);
    } catch (failure) {
      save.disabled = false;
      const errors = failure.detail?.errors || {};
      let first = null;
      for (const [key, message] of Object.entries(errors)) {
        const index = Number(key.split(".")[1]);
        const row = Number.isInteger(index) ? rows[index] : null;
        if (row) {
          list.querySelector(`#${row.key}-e`).textContent = message;
          first ||= list.querySelector(`li[data-key="${row.key}"] input`);
        } else {
          error.textContent = message;
        }
      }
      if (!Object.keys(errors).length) error.textContent = failure.message;
      first?.focus();
    }
  });

  document.body.append(dialog);
  dialog.showModal();
  render(rows[0]?.key);
}
