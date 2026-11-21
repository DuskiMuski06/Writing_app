// Templates (spec 14): structure the user saved from a card. The app ships none
// and writes no text into one; every name in a template is the user's.
//   saveTemplate     the card's ⋯ menu, "Save as template…": a name and a type
//   openTemplateMenu the quick-add bar's "Templates": this type's, then any type's,
//                    then "Manage templates…"
//   applyTemplate    adds, never removes (the server's card_templates.py); Undo
//                    puts the card back in one step
//   manageTemplates  rename, delete, and "Use for new cards" (one a type)
import { api, urls } from "../api.js";
import { confirmDialog, dialogShell, formDialog } from "../dialogs.js";
import { announce, h, iconButton, uid } from "../dom.js";
import { offerUndo } from "../undo.js";
import { openPopMenu } from "./popmenu.js";

const templatesUrl = (store) => `${urls.world(store.worldId)}/templates`;
const errorText = (error) => (error.detail?.errors ? Object.values(error.detail.errors)[0] : error.message);

export const templatesOf = (store) => store.world?.templates || [];
export const templatesFor = (store, typeId) => templatesOf(store).filter((t) => t.type_id === typeId);

function setWorld(store, world) {
  if (!world) return;
  store.world = world;
  store.emit("world", {});
}

/** The card's structure as a new template (the card's ⋯ menu). */
export async function saveTemplate(ctx, cardId) {
  const { store } = ctx;
  await store.sessions.get(cardId)?.flush();  // what's on screen, not an older save
  const card = store.getDoc("card", cardId);
  const type = store.cardType(card?.type);
  const selectId = uid("f-");
  const select = h("select", { id: selectId, name: "type_id" },
    type ? h("option", { value: type.id, selected: true }, type.name) : null,
    h("option", { value: "" }, "Any type"));
  const control = h("div", { class: "form-field" }, h("label", { for: selectId }, "For cards of type"), select,
    h("p", { class: "form-hint" }, "Kept: which properties show and where, and the blocks with their titles and settings. Not kept: anything written in them."));
  let saved = null;
  await formDialog({
    title: "Save as template",
    submitLabel: "Save",
    fields: [{ name: "name", label: "Name", required: true, value: "" }, { control }],
    onSubmit: async ({ name, type_id: typeId }) => {
      try {
        saved = await api.post(templatesUrl(store), { card_id: cardId, name, type_id: typeId ?? select.value });
      } catch (error) {
        throw new Error(errorText(error));
      }
    },
  });
  if (!saved) return;
  setWorld(store, saved.world);
  const left = saved.skipped ? ` ${saved.skipped === 1 ? "1 block of a kind this version doesn't know wasn't" : `${saved.skipped} blocks of kinds this version doesn't know weren't`} included.` : "";
  ctx.notify(`Saved the template “${saved.template.name}”.${left}`, { icon: "check" });
}

/** Add a template to the card; Undo puts it back as it was, in one step. */
export async function applyTemplate(ctx, cardId, template, { focus = null } = {}) {
  const { store } = ctx;
  const session = store.sessions.get(cardId);
  try {
    await session?.flush();
    const answer = await api.post(`${urls.card(store.worldId, cardId)}/apply-template`,
      { template_id: template.id, base_revision: session?.base?.revision ?? null });
    store.setCard(answer.card, "server");
    announce(`Added the template “${template.name}”.`);
    focus?.(answer.card);
    offerUndo(ctx.notify, `Added the template “${template.name}”.`, async () => {
      try {
        const current = store.sessions.get(cardId);
        await current?.flush();
        const back = await api.patch(urls.card(store.worldId, cardId), { ...answer.undo, base_revision: current?.base?.revision ?? undefined });
        store.setCard(back, "server");
        announce("Template taken back.");
      } catch (error) {
        ctx.notify(`Couldn't take the template back. ${errorText(error)}`, { icon: "alert" });
      }
    });
  } catch (error) {
    ctx.notify(`Couldn't add the template. ${errorText(error)}`, { icon: "alert" });
  }
}

/** The quick-add bar's Templates menu. */
export function openTemplateMenu(anchor, ctx, cardId, typeId) {
  const { store } = ctx;
  const mine = templatesFor(store, typeId);
  const any = templatesFor(store, "");
  const item = (t) => ({ label: t.name, icon: "file", onSelect: () => applyTemplate(ctx, cardId, t) });
  const type = store.cardType(typeId);
  const items = [];
  if (mine.length) items.push({ heading: type?.name || "This type" }, ...mine.map(item));
  if (any.length) items.push({ heading: "Any type" }, ...any.map(item));
  if (!mine.length && !any.length) {
    items.push({ label: "No templates yet", disabled: true, hint: "Save one from a card's ⋯ menu" });
  }
  items.push({ separator: true }, { label: "Manage templates…", icon: "settings", onSelect: () => manageTemplates(ctx, anchor) });
  openPopMenu(anchor, items, { label: "Templates", returnFocus: anchor });
}

/** Rename, delete, and "Use for new cards". */
export function manageTemplates(ctx, returnFocus = null) {
  const { store } = ctx;
  const dialog = dialogShell("Manage templates");
  dialog.classList.add("template-manager");
  const list = h("ul", { class: "tm-list" });
  const empty = h("p", { class: "dialog-message" }, "No templates yet. Save one from a card's ⋯ menu, “Save as template…”.");
  const call = async (method, url, body, said) => {
    try {
      const answer = await api[method](url, body);
      setWorld(store, answer.world);
      if (said) announce(said);
      draw();
    } catch (error) {
      ctx.notify(`Couldn't change the template. ${errorText(error)}`, { icon: "alert" });
      draw();
    }
  };
  const draw = () => {
    const focusedId = document.activeElement?.closest?.(".tm-row")?.dataset.id;
    const focusedRole = document.activeElement?.dataset?.role;
    const all = templatesOf(store);
    empty.hidden = all.length > 0;
    list.replaceChildren(...all.map((t) => {
      const url = `${templatesUrl(store)}/${encodeURIComponent(t.id)}`;
      const type = t.type_id ? store.cardType(t.type_id) : null;
      const nameId = uid("tm-");
      const name = h("input", { id: nameId, type: "text", class: "input tm-name", value: t.name, maxlength: 80, "aria-label": `Name of the template ${t.name}`, dataset: { role: "name" } });
      name.addEventListener("change", () => {
        const next = name.value.trim();
        if (next && next !== t.name) call("patch", url, { name: next }, `Renamed to ${next}.`);
        else name.value = t.name;
      });
      const forNew = t.type_id ? h("label", { class: "tm-new" },
        h("input", { type: "checkbox", checked: t.use_for_new, dataset: { role: "new" } }), "Use for new cards") : null;
      forNew?.querySelector("input").addEventListener("change", (event) => call("patch", url, { use_for_new: event.target.checked },
        event.target.checked ? `New ${type?.name || "cards"} cards start with ${t.name}.` : `New cards no longer start with ${t.name}.`));
      const remove = iconButton("trash", `Delete the template ${t.name}`, { class: "icon-button tm-delete", dataset: { role: "delete" } });
      remove.addEventListener("click", async () => {
        const sure = await confirmDialog({ title: "Delete template?", confirmLabel: "Delete", message: `Delete “${t.name}”? Cards made with it keep what they have.` });
        if (sure) call("delete", url, undefined, `Deleted ${t.name}.`);
      });
      return h("li", { class: "tm-row", dataset: { id: t.id } },
        name, h("span", { class: "tm-type" }, type ? type.name : "Any type"), forNew, remove);
    }));
    if (focusedId) list.querySelector(`.tm-row[data-id="${focusedId}"] [data-role="${focusedRole}"]`)?.focus();
  };
  const done = h("button", { type: "button", class: "button primary" }, "Done");
  done.addEventListener("click", () => dialog.close(""));
  dialog.append(h("div", { class: "dialog-body" }, empty, list, h("div", { class: "dialog-foot" }, done)));
  dialog.addEventListener("close", () => setTimeout(() => returnFocus?.focus?.(), 0));
  document.body.append(dialog);
  dialog.showModal();
  draw();
  (list.querySelector("input") || done).focus();
  return dialog;
}

