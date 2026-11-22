// Workspace entry point: reads the server's bootstrap data and wires the shell.
// Registration order is the order of sidebar groups and quick-create buttons.
import "./kinds/card.js";
import "./kinds/block.js";
import "./kinds/relations.js";
import "./kinds/tree.js";
import "./kinds/timeline.js";
import "./kinds/canvas.js";
import "./kinds/map.js";
import "./kinds/language.js";
import "./kinds/filter.js";
import "./kinds/plan.js";
import "./kinds/chapter.js";
import "./kinds/newtab.js";
import { api, urls } from "./api.js";
import { openDataDialog } from "./backups.js";
import { openExportDialog } from "./export.js";
import { openHistory } from "./history.js";
import { openTrash } from "./trash.js";
import { offerUndo } from "./undo.js";
import { getKind } from "./kinds/index.js";
import { startDetection } from "./detect.js";
import { cardNames } from "./mentionmarks.js";
import { engine as marks } from "./marks.js";
import { confirmDialog, formDialog } from "./dialogs.js";
import { announce, h, icon } from "./dom.js";
import { menuButton } from "./menu.js";
import { loadPrefs, ownLayout, pickLayout, startPersistence } from "./persist.js";
import { Sidebar } from "./sidebar.js";
import { Store } from "./store.js";
import { applyStyle, stylePicker } from "./styles.js";
import { isShortcut, openSearch } from "./searchpalette.js";
import { startSync } from "./sync.js";
import { Windows, openWindowIds } from "./windows.js";
import { Workspace } from "./workspace.js";

const data = JSON.parse(document.getElementById("bootstrap").textContent);
const store = new Store(data);

// --- notifications ---

const toasts = h("div", { class: "toasts", role: "status", "aria-live": "polite" });
document.body.append(toasts);
// A short message in the corner; with `action` it offers one button (e.g. Undo).
// The icon defaults to a warning (most toasts report a problem); pass "check" for news.
function notify(message, { action, run, icon: iconName } = {}) {
  const toast = h("div", { class: "toast" }, icon(iconName || (action ? "check" : "alert"), "icon small"), h("span", {}, message));
  if (action) {
    const button = h("button", { type: "button", class: "toast-action" }, action);
    button.addEventListener("click", () => {
      toast.remove();
      run();
    });
    toast.append(button);
  }
  toasts.append(toast);
  setTimeout(() => toast.remove(), action ? 10000 : 6000);
  return toast;
}

// --- worlds ---

const worldUrl = (id) => `/worlds/${encodeURIComponent(id)}`;

function monogram(name) {
  const words = name.trim().split(/\s+/).filter(Boolean);
  const letters = words.length > 1 ? words[0][0] + words[1][0] : (words[0] || "?").slice(0, 2);
  return letters.toUpperCase();
}

function renderRail() {
  const list = document.getElementById("rail-worlds");
  list.replaceChildren(...store.worlds.map((world) => {
    const current = world.id === store.worldId;
    const link = h("a", {
      class: `rail-world${current ? " is-current" : ""}`,
      href: worldUrl(world.id),
      "aria-label": world.name,
      "aria-current": current ? "page" : null,
      title: world.name,
    }, h("span", { "aria-hidden": "true" }, monogram(world.name)));
    return h("li", {}, link);
  }));
}

async function newWorld() {
  await formDialog({
    title: "New world",
    submitLabel: "Create world",
    fields: [
      { name: "name", label: "Name", required: true, placeholder: "The Shattered Coast" },
      { name: "description", label: "Description", multiline: true, placeholder: "What is this world about?" },
    ],
    onSubmit: async (values) => {
      const world = await api.post("/api/worlds", values);
      window.location.href = worldUrl(world.id);
    },
  });
}

function worldSettings() {
  const world = store.world;
  const deleteButton = h("button", { type: "button", class: "button danger ghost" }, icon("trash", "icon small"), "Delete world");
  // Card types, relation types, calendar, folders and style: world.json's history.
  const historyButton = h("button", { type: "button", class: "button ghost" }, icon("restore", "icon small"), "Version history…");
  historyButton.addEventListener("click", () => openHistory({ store, notify }, { kind: "world", id: "world", title: `${world.name} (settings)` }));
  deleteButton.addEventListener("click", async () => {
    const sure = await confirmDialog({
      title: "Delete world?",
      message: `Delete “${world.name}” and everything in it? ${"It goes to the trash, where you can restore it for 60 days."}`,
      confirmLabel: "Delete world",
    });
    if (!sure) return;
    try {
      const result = await api.delete(urls.world(world.id));
      // The page changes, so the Undo is offered on the next one.
      try {
        sessionStorage.setItem("worldbuilder:undo-world", JSON.stringify({ entry: result.trash, title: world.name, until: Date.now() + 15000 }));
      } catch {
        // No session storage: the world is still in the trash (Trash…, or the start page, shows it).
      }
      window.location.href = "/";
    } catch (error) {
      notify(`Couldn't delete the world. ${error.message}`);
    }
  });

  // Picking a style previews it at once; only Save keeps it.
  formDialog({
    title: "World settings",
    fields: [
      { name: "name", label: "Name", value: world.name, required: true },
      { name: "description", label: "Description", value: world.description, multiline: true },
      { control: stylePicker(world.style, applyStyle) },
    ],
    extras: [
      h("a", { class: "button ghost", href: `${worldUrl(world.id)}/types` }, "Card types…"),
      historyButton,
      deleteButton,
    ],
    onSubmit: async (values) => {
      const saved = await api.patch(urls.world(world.id), values);
      world.name = saved.name;
      world.description = saved.description;
      world.style = saved.style;
      const summary = store.worlds.find((w) => w.id === world.id);
      if (summary) summary.name = saved.name;
      document.querySelector(".world-menu-name").textContent = saved.name;
      document.title = `${saved.name} · Worldbuilder`;
      renderRail();
      announce("World settings saved.");
    },
  }).then((result) => {
    // Cancel, Escape or the close button: put back the style the world has.
    if (!result) applyStyle(world.style);
  });
}

renderRail();
document.getElementById("new-world").addEventListener("click", newWorld);

// A world deleted on the previous page: its Undo is offered here.
function offerWorldUndo() {
  try {
    const pending = JSON.parse(sessionStorage.getItem("worldbuilder:undo-world") || "null");
    sessionStorage.removeItem("worldbuilder:undo-world");
    if (pending && Date.now() < pending.until) {
      offerUndo(notify, `Moved the world “${pending.title}” to the trash.`, async () => {
        try {
          const result = await api.post(`/api/trash/worlds/${encodeURIComponent(pending.entry)}/restore`);
          window.location.href = worldUrl(result.id);
        } catch (error) {
          notify(`Couldn't restore the world. ${error.message}`);
        }
      });
    }
  } catch {
    // Nothing pending.
  }
}

if (!store.world) {
  // No worlds yet: an empty workspace that invites creating one.
  document.body.classList.add("no-world");
  const start = h("button", { type: "button", class: "button primary" }, icon("plus", "icon small"), "Create a world");
  start.addEventListener("click", newWorld);
  const welcome = h("div", { class: "welcome" },
    h("h1", {}, "Worldbuilder"),
    h("p", {}, "Worlds hold your cards: characters, places, items and anything else you invent."),
    start);
  document.getElementById("panes").append(welcome);
  // The last world was deleted: it can come back from here.
  api.get("/api/trash/worlds").then((trashed) => {
    if (!trashed.worlds.length) return;
    const deleted = h("button", { type: "button", class: "button ghost welcome-trash" }, icon("trash", "icon small"), "Deleted worlds…");
    deleted.addEventListener("click", () => openTrash({ store, notify, open: () => {} }));
    welcome.append(deleted);
  }).catch(() => {});
  offerWorldUndo();
} else {
  const workspace = new Workspace({
    store,
    tabsEl: document.getElementById("tabs"),
    panesEl: document.getElementById("panes"),
    newTabButton: document.getElementById("new-tab"),
    notify,
  });
  const sidebar = new Sidebar({ store, workspace, root: document.getElementById("sidebar"), notify });
  // Clicking a tag chip anywhere filters the sidebar to it (Ctrl adds it).
  workspace.ctx.filterByTag = (tag, options) => sidebar.filterByTag(tag, options);
  workspace.addEventListener("change", () => sidebar.workspaceChanged());
  offerWorldUndo();

  // This world was replaced from a backup (here or in another window): what's on
  // screen is the old copy, so offer to reload. Saves meanwhile meet the new files.
  let restoredAsked = false;
  store.addEventListener("world-restored", async () => {
    if (restoredAsked) return;
    restoredAsked = true;
    const reload = await confirmDialog({
      title: "This world was restored from a backup",
      message: "What's on screen is the copy from before the restore. Reload to see the restored world. Anything you type before reloading may be refused as out of date.",
      confirmLabel: "Reload now", danger: false,
    });
    restoredAsked = false;
    if (reload) window.location.reload();
  });

  document.getElementById("open-settings").addEventListener("click", worldSettings);
  menuButton(document.getElementById("world-menu"), () => [
    { heading: "Switch world" },
    ...store.worlds.map((world) => ({
      label: world.name,
      checked: world.id === store.worldId,
      onSelect: () => { if (world.id !== store.worldId) window.location.href = worldUrl(world.id); },
    })),
    { separator: true },
    { label: "New world…", icon: "plus", onSelect: newWorld },
    { label: "World settings…", icon: "settings", onSelect: worldSettings },
    { label: "Card types…", icon: "shapes", onSelect: () => { window.location.href = `${worldUrl(store.worldId)}/types`; } },
    { label: "Relation types…", icon: "link", onSelect: () => { window.location.href = `${worldUrl(store.worldId)}/relation-types`; } },
    { label: "Calendar…", icon: "timeline", onSelect: () => { window.location.href = `${worldUrl(store.worldId)}/calendar`; } },
    { label: "Data and backups…", icon: "archive", onSelect: () => openDataDialog({ store, open: (kind, id) => workspace.open(kind, id, { focus: true }) }) },
    { label: "Export as Markdown…", icon: "download", onSelect: () => openExportDialog({ store, notify }) },
    { label: "Trash…", icon: "trash", onSelect: () => openTrash({ store, notify, open: (kind, id, options = {}) => workspace.open(kind, id, { focus: true, ...options }) }) },
    { separator: true },
    {
      label: "Mark card names in writing", checkbox: true, checked: cardNames.enabled,
      onSelect: () => {
        cardNames.setEnabled(!cardNames.enabled);
        workspace.changed();  // saved with the layout
        announce(cardNames.enabled ? "Card names are marked in writing." : "Card names are no longer marked.");
      },
    },
    {
      // F7: a plain click on a marked name opens the card. Nothing to click while
      // names aren't marked.
      label: "Open card names with a click", checkbox: true, checked: cardNames.clickOpens, disabled: !cardNames.enabled,
      onSelect: () => {
        cardNames.setClickOpens(!cardNames.clickOpens);
        workspace.changed();  // saved with the layout
        announce(cardNames.clickOpens ? "A click on a card name opens the card." : "A click on a card name places the cursor; Ctrl+click opens it beside.");
      },
    },
  ], { label: "World" });

  // Bring back this window's layout; a card link (?open= or /cards/<id>) then
  // opens on top of it. Each window of a world keeps its own (persist.js): after
  // a reload, its own; otherwise the new-tab page if another window of the world
  // is open, else the newest layout a closed window left (windowlayouts.js). A
  // window opened by "Move to new window" starts empty and waits for the pane it
  // was opened for (windows.js). Decided at once: nothing waits for an answer.
  const windows = new Windows({ store, workspace, notify });
  workspace.windows = windows;
  windows.hello();   // numbers and names, a moment later
  let picked = { state: windows.moveIn ? null : ownLayout(store.worldId, windows.id), from: null };
  if (!picked.state && !windows.moveIn) {
    const liveIds = openWindowIds(store.worldId, windows.id);
    picked = pickLayout(store.worldId, { ownId: windows.id, liveIds, othersOpen: liveIds.length > 0 });
  }
  const saved = picked.state;
  const prefs = loadPrefs(store.worldId, saved);
  sidebar.restore(saved?.sidebar);
  // Documents still exist if the store lists them; views that aren't documents
  // (relations) say for themselves.
  const exists = (kind, id) => getKind(kind)?.exists?.(id, store) ?? Boolean(store.getDoc(kind, id));
  const restored = workspace.restore(saved, exists);
  if (data.open && store.getDoc("card", data.open)) workspace.open("card", data.open);
  else if (!restored) workspace.newTab();
  // Card names in writing (F5): on unless this world's saved layout says off.
  cardNames.setEnabled(prefs?.cardNames !== false);
  cardNames.setClickOpens(prefs?.cardNameClicks !== false);  // F7: on unless saved off
  startPersistence({ worldId: store.worldId, windows, workspace, sidebar, adopted: picked.from,
    prefs: () => ({ cardNames: cardNames.enabled, cardNameClicks: cardNames.clickOpens }) });
  startSync(store);
  startDetection(store, workspace.ctx);  // marks dictionary words and card names in what the user writes
  workspace.addEventListener("layout", () => marks.refresh());  // panes moved: keep the marks

  // Save what's pending when the tab is hidden or closed, and warn before leaving
  // with edits that haven't reached the server yet.
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") store.flushAll();
  });
  window.addEventListener("beforeunload", (event) => {
    if (!store.hasUnsaved) return;
    store.flushAll();
    event.preventDefault();
    event.returnValue = "";
  });

  // Global search: Ctrl+K anywhere (the browser's own Ctrl+K is taken over), or
  // the search button in the top bar.
  const searchButton = document.getElementById("open-search");
  searchButton.addEventListener("click", () => openSearch(workspace.ctx, { opener: searchButton }));
  document.addEventListener("keydown", (event) => {
    if (!isShortcut(event)) return;
    event.preventDefault();
    openSearch(workspace.ctx);
  });

  window.worldbuilder = { store, workspace, sidebar, windows };  // handy from the devtools console
}
