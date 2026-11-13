// The trash (app/storage/trash.py): restoring what was deleted, from an Undo
// toast or from the Trash view (world menu → Trash…), and deleting it for good.
// ctx: { store, open(kind, id), notify }. With no world open (the start page,
// after the last one was deleted), the view shows only deleted worlds.
//
// The manuscript (M5): a deleted chapter with written text is one entry (the
// chapter, its scenes and its text) and comes back into its plan. Text whose
// chapter is gone (a plan restored to an older version, a plan removed by hand)
// is listed apart, "Chapter text without a chapter": never deleted by the app,
// it can be attached to a new chapter of a plan, or exported.
import { api, urls } from "./api.js";
import { announce, h, icon, uid } from "./dom.js";
import { confirmDialog, dialogShell, formDialog } from "./dialogs.js";
import { download } from "./export.js";

const KIND_NAMES = { card: "Card", word: "Word", world: "World", chapter: "Chapter, with its written text" };
const DOC_NAMES = { plan: "Story plan", timeline: "Timeline", canvas: "Canvas", tree: "Relation tree", filter: "Saved filter", language: "Language", map: "Map" };
const when = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "");
const day = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { dateStyle: "medium" }) : "");
const kindName = (item) => {
  if (item.kind === "image") return item.card_title ? `Image from “${item.card_title}”` : "Image";
  return item.kind === "document" ? DOC_NAMES[item.doc_kind] || "Document" : KIND_NAMES[item.kind] || item.kind;
};

// Put an item back, refresh what shows it, reopen it, and say what happened.
export async function restoreFromTrash(ctx, entry) {
  const result = await api.post(`${urls.world(ctx.store.worldId)}/trash/${encodeURIComponent(entry)}/restore`);
  await ctx.store.refreshDocuments().catch(() => {});
  if (ctx.store.reloadCachedCards) await ctx.store.reloadCachedCards().catch(() => {});
  if (result.kind === "word" || result.doc_kind === "language") ctx.store.lexiconChanged(result.language_id || result.id);
  if (result.kind === "card") ctx.open("card", result.id);
  else if (result.kind === "image") ctx.open("card", result.card_id);
  else if (result.kind === "document") ctx.open(result.doc_kind, result.id);
  else if (result.kind === "chapter") {
    // Back in its plan: the plan as the server has it now, wherever it's shown.
    try {
      ctx.store.setDocument(await api.get(`${urls.world(ctx.store.worldId)}/documents/${encodeURIComponent(result.plan_id)}`));
      ctx.open("plan", result.plan_id, { focus: { chapter: result.id } });
    } catch {
      // Its plan isn't in this world: the text is listed without a chapter (said in the notes).
    }
  }
  else if (result.kind === "word") {
    // The language view isn't imported here (it imports this module).
    const pane = ctx.open("language", result.language_id, { state: { word: result.id } });
    pane?.view?.wordRestored?.(result.id);
  }
  const missed = result.missed || [];
  const parts = [`Restored “${result.title}”${result.kind === "chapter" && result.words ? ` and its written text (${result.words.toLocaleString()} words)` : ""}.`, ...(result.notes || [])];
  if (result.restored) parts.push(`${result.restored === 1 ? "One reference" : `${result.restored} references`} to it put back.`);
  if (missed.length) parts.push(`Not put back: ${missed.join("; ")}.`);
  const text = parts.join(" ");
  announce(text);
  if (missed.length || result.as_copy || (result.kind === "chapter" && result.notes?.length)) ctx.notify(text, { icon: "alert" });
  return result;
}

export function openTrash(ctx) {
  const intro = uid("tr-");
  const dialog = dialogShell("Trash", intro);
  dialog.classList.add("bk-dialog", "tr-dialog");
  const live = h("p", { class: "visually-hidden", role: "status", "aria-live": "polite" });
  const say = (text) => {
    live.textContent = "";
    setTimeout(() => { live.textContent = text; }, 30);
  };
  const list = h("div", { class: "bk-list" });
  const orphans = h("div", { class: "bk-list" });
  const worlds = h("div", { class: "bk-list" });
  const footer = h("div", { class: "tr-footer" });
  const emptyButton = h("button", { type: "button", class: "button danger ghost" }, icon("trash", "icon small"), "Empty trash…");
  const inWorld = Boolean(ctx.store.worldId);
  dialog.append(h("div", { class: "dialog-body bk-body" },
    inWorld ? [
      h("p", { id: intro, class: "dialog-message" },
        "Deleted cards, images, documents, languages and words wait here before they're removed for good. "
        + "Restoring puts back what the delete took out of other items, unless something newer is there."),
      h("p", { class: "bk-note" }, "Changes made in the tag manager don't come here; undo them there, straight after."),
      list, h("div", { class: "bk-actions" }, emptyButton), orphans,
    ] : h("p", { id: intro, class: "dialog-message" }, "Deleted worlds wait here before they're removed for good."),
    worlds, footer, live));

  let state = null;
  let unattached = [];

  async function refresh() {
    state = await api.get(inWorld ? `${urls.world(ctx.store.worldId)}/trash` : "/api/trash/worlds");
    unattached = inWorld ? (await api.get(`${urls.world(ctx.store.worldId)}/manuscript/orphans`).catch(() => ({ orphans: [] }))).orphans : [];
    render();
  }

  // Text whose chapter is gone: listed, never deleted; attach it or export it.
  function orphanTable() {
    if (!unattached.length) return null;
    const plans = [...ctx.store.documents.values()].filter((doc) => doc.kind === "plan").sort((a, b) => a.title.localeCompare(b.title));
    return h("section", { class: "tr-orphans" },
      h("table", { class: "bk-table" }, h("caption", {}, `Chapter text without a chapter (${unattached.length})`),
        h("thead", {}, h("tr", {}, ["Was in", "Text", "Words", "Why", "Actions"].map((t) => h("th", { scope: "col" }, t)))),
        h("tbody", {}, unattached.map((orphan) => {
          const start = orphan.start.replace(/\s+/g, " ").trim();
          const name = start ? `“${start.slice(0, 60)}${start.length > 60 ? "…" : ""}”` : "(empty)";
          const attach = h("button", { type: "button", class: "button ghost small", "aria-label": `Attach ${name} to a chapter`, disabled: !plans.length },
            icon("plus", "icon small"), "Attach to a chapter…");
          attach.addEventListener("click", () => attachOrphan(orphan, plans, attach));
          const keep = h("button", { type: "button", class: "button ghost small", "aria-label": `Export ${name}` }, icon("download", "icon small"), "Export");
          keep.addEventListener("click", async () => {
            try {
              const file = await download(`${urls.world(ctx.store.worldId)}/manuscript/orphans/${encodeURIComponent(orphan.plan_id)}/${encodeURIComponent(orphan.chapter_id)}/text`, "Chapter text.md");
              say(`Exported as ${file.name}.`);
            } catch (failure) {
              say(`Couldn't export it. ${failure.message}`);
            }
          });
          return h("tr", {},
            h("td", {}, orphan.plan_title || "A plan no longer here"),
            h("th", { scope: "row" }, name),
            h("td", {}, orphan.words.toLocaleString()),
            h("td", {}, orphan.reason),
            h("td", { class: "bk-row-actions" }, attach, keep));
        }))),
      h("p", { class: "bk-note" }, "This text is never deleted by the app. Attaching it gives it a new chapter at the end of the plan you choose."));
  }

  async function attachOrphan(orphan, plans, button) {
    const id = uid("tr-p-");
    const select = h("select", { id, name: "plan", class: "link-input" }, plans.map((plan) => h("option", { value: plan.id }, plan.title)));
    if (plans.some((plan) => plan.id === orphan.plan_id)) select.value = orphan.plan_id;
    const control = h("div", { class: "form-field" }, h("label", { for: id }, "Into the plan"), select);
    let answer = null;
    const chosen = await formDialog({
      title: "Attach to a chapter",
      submitLabel: "Attach",
      fields: [{ control }],
      onSubmit: async ({ plan }) => {
        answer = await api.post(`${urls.world(ctx.store.worldId)}/manuscript/orphans/${encodeURIComponent(orphan.plan_id)}/${encodeURIComponent(orphan.chapter_id)}/attach`, { plan_id: plan });
      },
    });
    if (!chosen || !answer) {
      button.focus();
      return;
    }
    ctx.store.setDocument(answer.document);
    say(`Attached as a new chapter at the end of “${answer.document.title}”.`);
    dialog.close("");
    ctx.open("plan", answer.document.id, { focus: { chapter: answer.chapter_id } });
  }

  function table(items, caption, restoreItem, deleteItem) {
    if (!items.length) return h("p", { class: "bk-note" }, `${caption}: nothing.`);
    return h("table", { class: "bk-table" }, h("caption", {}, `${caption} (${items.length})`),
      h("thead", {}, h("tr", {}, ["Kind", "Title", "Deleted", "Removed for good", "Actions"].map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", {}, items.map((item) => {
        const back = h("button", { type: "button", class: "button ghost small", "aria-label": `Restore ${item.title}`, disabled: item.left.length > 0 }, icon("retry", "icon small"), "Restore");
        back.addEventListener("click", () => restoreItem(item, back));
        const gone = h("button", { type: "button", class: "button ghost small", "aria-label": `Delete ${item.title} for good` }, icon("trash", "icon small"), "Delete for good…");
        gone.addEventListener("click", () => deleteItem(item));
        const detail = [kindName(item)];
        if (item.words) detail.push(`${item.words} words`);
        return h("tr", { dataset: { entry: item.entry } },
          h("td", {}, detail.join(" · ")),
          h("th", { scope: "row" }, item.title, item.complete ? null : h("span", { class: "bk-note" }, " (deleted part-way)"),
            item.left.length ? h("span", { class: "bk-note" }, ` (restored; these files couldn't go back: ${item.left.join(", ")})`) : null),
          h("td", {}, when(item.deleted_at)),
          h("td", {}, day(item.purge_at)),
          h("td", { class: "bk-row-actions" }, back, gone));
      })));
  }

  function render() {
    list.replaceChildren(table(state.items, "In this world", restoreItem, deleteItem));
    orphans.replaceChildren(...[orphanTable()].filter(Boolean));
    emptyButton.disabled = !state.items.length;
    worlds.replaceChildren(table(state.worlds, "Deleted worlds", restoreWorld, deleteWorld));
    footer.replaceChildren(
      h("p", { class: "bk-note" }, `Everything is removed for good ${state.purge_days} days after it was deleted.`),
      state.purged.length ? h("details", {}, h("summary", {}, `Removed for good recently (${state.purged.length})`),
        h("ul", {}, state.purged.map((p) => h("li", {}, `${kindName(p)} “${p.title}”, deleted ${day(p.deleted_at)}, removed ${day(p.purged_at)}`)))) : null,
    );
  }

  async function restoreItem(item, button) {
    button.disabled = true;
    try {
      const result = await restoreFromTrash(ctx, item.entry);
      say(`Restored “${result.title}”.${result.missed.length ? ` Not put back: ${result.missed.join("; ")}.` : ""}`);
      dialog.close("");
    } catch (failure) {
      button.disabled = false;
      say(`Couldn't restore it. ${failure.message}`);
      ctx.notify(`Couldn't restore “${item.title}”. ${failure.message}`);
    }
  }

  async function deleteItem(item) {
    const ok = await confirmDialog({
      title: "Delete for good?",
      message: `Delete “${item.title}” for good? It can't be restored after this.`,
      confirmLabel: "Delete for good",
    });
    if (!ok) return;
    await api.delete(`${urls.world(ctx.store.worldId)}/trash/${encodeURIComponent(item.entry)}`);
    say(`“${item.title}” was deleted for good.`);
    await refresh();
    emptyButton.focus();
  }

  async function restoreWorld(item, button) {
    button.disabled = true;
    try {
      const result = await api.post(`/api/trash/worlds/${encodeURIComponent(item.entry)}/restore`);
      if (!inWorld) {
        window.location.href = `/worlds/${encodeURIComponent(result.id)}`;
        return;
      }
      say(`Restored the world “${result.title}”.${result.as_copy ? " Its id was taken, so it came back as a copy." : ""}`);
      await refresh();
      ctx.notify(`Restored the world “${result.title}”. It's in the world menu after a reload.`, { icon: "check" });
    } catch (failure) {
      button.disabled = false;
      say(`Couldn't restore it. ${failure.message}`);
    }
  }

  async function deleteWorld(item) {
    const ok = await confirmDialog({
      title: "Delete a world for good?",
      message: `Delete the world “${item.title}” and everything in it for good? It can't be restored after this.`,
      confirmLabel: "Delete for good",
    });
    if (!ok) return;
    await api.delete(`/api/trash/worlds/${encodeURIComponent(item.entry)}`);
    say(`The world “${item.title}” was deleted for good.`);
    await refresh();
  }

  emptyButton.addEventListener("click", async () => {
    const ok = await confirmDialog({
      title: "Empty the trash?",
      message: `Delete the ${state.items.length} ${state.items.length === 1 ? "item" : "items"} in this world's trash for good? They can't be restored after this. Deleted worlds stay.`,
      confirmLabel: "Empty trash",
    });
    if (!ok) return;
    const answer = await api.delete(`${urls.world(ctx.store.worldId)}/trash`);
    say(`${answer.removed} ${answer.removed === 1 ? "item" : "items"} deleted for good.`);
    await refresh();
  });

  document.body.append(dialog);
  dialog.showModal();
  refresh().then(() => (dialog.querySelector("tbody button") || dialog.querySelector(".dialog-close"))?.focus())
    .catch((failure) => say(`Couldn't read the trash. ${failure.message}`));
}
