// Saved relation trees: named documents holding the relations view's settings
// (app/doc_kinds.py TreeData). Opening one shows the relations view; changing its
// layout, centre card, depth, filters or zoom saves to the server after a short
// pause, and other panes and windows showing it follow along.
import { api, urls } from "../api.js";
import { confirmDialog, formDialog } from "../dialogs.js";
import { announce, h, icon } from "../dom.js";
import { moveToFolderMenu } from "../folders.js";
import { openMenu } from "../menu.js";
import { registerKind } from "./index.js";
import { RelationsView, fromTreeData, openWorldRelations, toTreeData } from "./relations.js";

const SAVE_DELAY = 600;  // ms, as for cards

const docUrl = (ctx, id) => `${urls.world(ctx.store.worldId)}/documents/${encodeURIComponent(id)}`;
const titleOf = (ctx, id) => ctx.store.getDoc("tree", id)?.title || "this tree";

function mount(container, id, ctx) {
  const { store } = ctx;
  const self = { view: null, alive: true, wantFocus: false };
  const message = h("p", { class: "pane-message" }, "Loading…");
  container.append(message);

  // Settings changes wait SAVE_DELAY, then go out as one PATCH. Last write wins:
  // a tree's settings are small and nothing is lost that can't be set again.
  let pending = null;
  let timer = null;
  const flush = async () => {
    clearTimeout(timer);
    if (!pending) return;
    const data = pending;
    pending = null;
    try {
      store.setDocument(await api.patch(docUrl(ctx, id), { data }), self);
    } catch (error) {
      ctx.notify(`Couldn't save “${titleOf(ctx, id)}”. ${error.message}`, {
        action: "Retry",
        run: () => {
          pending ??= data;
          flush();
        },
      });
    }
  };
  const flusher = { flush, get pending() { return Boolean(pending); } };
  store.flushers.add(flusher);

  const source = {
    live: false,
    save(snapshot) {
      pending = toTreeData(snapshot);
      clearTimeout(timer);
      timer = setTimeout(flush, SAVE_DELAY);
    },
  };

  // The same tree saved from another pane or window: follow it, unless this
  // view has its own change on the way (that one wins).
  const onDocument = (event) => {
    const { doc, origin } = event.detail;
    if (doc.id !== id || origin === self || pending || !self.view) return;
    self.view.applyRemote(fromTreeData(doc.data));
  };
  store.addEventListener("document", onDocument);

  api.get(docUrl(ctx, id))
    .then((doc) => {
      if (!self.alive) return;
      message.remove();
      self.view = new RelationsView(container, id, ctx, { ...source, state: fromTreeData(doc.data) });
      if (self.wantFocus) self.view.focus();
    })
    .catch((error) => {
      message.textContent = `Couldn't open this relation tree. ${error.message}`;
    });

  return {
    focus() {
      if (self.view) self.view.focus();
      else self.wantFocus = true;
    },
    centreOn: (cardId) => self.view?.centreOn(cardId),
    destroy() {
      self.alive = false;
      store.removeEventListener("document", onDocument);
      flush().finally(() => store.flushers.delete(flusher));  // closing a pane never drops a change
      self.view?.destroy();
      message.remove();
    },
  };
}

// Ask for a name, then create a tree with these settings and open it.
async function saveAs(ctx, snapshot, suggested) {
  let doc = null;
  await formDialog({
    title: "Save as relation tree",
    submitLabel: "Save",
    fields: [{ name: "title", label: "Name", required: true, value: suggested, placeholder: "Ksum family" }],
    onSubmit: async ({ title }) => {
      doc = await api.post(`${urls.world(ctx.store.worldId)}/documents`, { kind: "tree", title, data: toTreeData(snapshot) });
    },
  });
  if (!doc) return;
  await ctx.store.refreshDocuments();
  ctx.open("tree", doc.id, { focus: true });
  announce(`Saved as ${doc.title}.`);
}

async function rename(ctx, id) {
  await formDialog({
    title: "Rename relation tree",
    submitLabel: "Rename",
    fields: [{ name: "title", label: "Name", required: true, value: ctx.store.getDoc("tree", id)?.title || "" }],
    onSubmit: async ({ title }) => {
      ctx.store.setDocument(await api.patch(docUrl(ctx, id), { title }));
      announce(`Renamed to ${title.trim()}.`);
    },
  });
}

async function remove(ctx, id) {
  const sure = await confirmDialog({
    title: "Delete relation tree?",
    message: `Delete “${titleOf(ctx, id)}”? Only the saved view goes; the cards and their relationships stay.`,
    confirmLabel: "Delete tree",
  });
  if (!sure) return;
  try {
    await api.delete(docUrl(ctx, id));
    await ctx.store.refreshDocuments();  // closes its tabs here and, via sync, elsewhere
    announce("Relation tree deleted.");
  } catch (error) {
    ctx.notify(`Couldn't delete the tree. ${error.message}`);
  }
}

function menuItems(id, ctx) {
  return [
    { label: "Rename…", icon: "file", hint: "F2", onSelect: () => rename(ctx, id) },
    {
      label: "Duplicate tree", icon: "copy",
      onSelect: async () => {
        try {
          const copy = await api.post(`${docUrl(ctx, id)}/duplicate`);
          await ctx.store.refreshDocuments();
          ctx.open("tree", copy.id, { beside: true });
          announce(`Created ${copy.title}.`);
        } catch (error) {
          ctx.notify(`Couldn't duplicate the tree. ${error.message}`);
        }
      },
    },
    { label: "Move to folder…", icon: "folder", onSelect: () => moveToFolderMenu("tree", id, ctx) },
    { separator: true },
    { label: "Delete tree…", icon: "trash", danger: true, onSelect: () => remove(ctx, id) },
  ];
}

// Quick-create: the live view of the whole world, or a new saved tree.
function create(ctx, anchor) {
  openMenu(anchor, [
    { label: "Show relations", icon: "globe", hint: "whole world", onSelect: () => openWorldRelations(ctx) },
    {
      label: "New relation tree…", icon: "plus",
      onSelect: () => saveAs(ctx, fromTreeData({}), `${ctx.store.world?.name || "World"} relations`),
    },
  ], { label: "Relation trees" });
}

registerKind("tree", {
  label: "Relation trees",
  singular: "Relation tree",
  actionLabel: "Relation trees",
  icon: "tree",
  createMenu: true,
  fullBleed: true,
  mount,
  create,
  menuItems,
  rename,
  saveAs,
  docIcon: () => icon("tree", "icon small"),
});
