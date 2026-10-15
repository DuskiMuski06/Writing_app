// Saved relation trees: named documents holding the relations view's settings
// (app/doc_kinds.py TreeData). Opening one shows the relations view; changing its
// layout, centre card, depth, filters or zoom saves to the server after a short
// pause, and other panes and windows showing it follow along.
import { api } from "../api.js";
import { createDoc, docMenuItems, docUrl, renameDoc } from "../docactions.js";
import { announce, h, icon } from "../dom.js";
import { openMenu } from "../menu.js";
import { registerKind } from "./index.js";
import { RelationsView, fromTreeData, openWorldRelations, toTreeData } from "./relations.js";

const SAVE_DELAY = 600;  // ms, as for cards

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
    get relations() { return self.view; },  // the relations view inside (checks reach it here)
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
  const doc = await createDoc(ctx, "tree", {
    dialogTitle: "Save as relation tree", suggested, placeholder: "Ksum family", data: toTreeData(snapshot),
  });
  if (doc) announce(`Saved as ${doc.title}.`);
}

const rename = (ctx, id) => renameDoc(ctx, "tree", id, "relation tree");

const menuItems = (id, ctx) => docMenuItems("tree", id, ctx, {
  noun: "tree", deleteMessage: "Only the saved view goes; the cards and their relationships stay.",
});

// Quick-create: the live view of the whole world, or a new saved tree.
function create(ctx, anchor) {
  openMenu(anchor, [
    { label: "Show relations", icon: "globe", hint: "whole world", onSelect: () => openWorldRelations(ctx) },
    {
      label: "New relation tree…", icon: "plus",
      // A new tree starts as the live view does: sized by connections.
      onSelect: () => saveAs(ctx, fromTreeData({ size_by_degree: true }), `${ctx.store.world?.name || "World"} relations`),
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
