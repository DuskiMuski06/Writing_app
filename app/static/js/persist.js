// Remembers each world's workspace in localStorage: open tabs and their order, the
// columns of panes with their widths and heights, which pane is active or maximized,
// and the sidebar (collapsed, sort, filters, closed folders). Restored on the next
// visit; documents that no longer exist are dropped quietly.
//
// Each window of a world keeps its own layout (workspace-drag P3), under its
// window id (windows.js): `worldbuilder:workspace:<world>:<window id>`, with when
// it was last saved and, once the window closed, when that was. Which one a
// window starts with is windowlayouts.js chooseLayout(). The per-world display
// settings (card names marked in writing, and opened with a click) have their
// own key, `worldbuilder:prefs:<world>`.
//
// v: 2 (P2) holds columns of panes; a v: 1 layout (one row of panes) is read as
// one column per pane, with the same order and widths. The single key used
// before per-window layouts (`worldbuilder:workspace:<world>`) is read once, as
// a closed window's, and removed when its layout has been saved again.
//
// Storage can be missing or full (private windows, quotas): every access is
// wrapped, and the app works the same without it.
import { migrateV1 } from "./panelayout.js";
import { chooseLayout, staleEntries } from "./windowlayouts.js";

const VERSION = 2;
const LEGACY = "legacy";
const legacyKey = (worldId) => `worldbuilder:workspace:${worldId}`;
const prefix = (worldId) => `worldbuilder:workspace:${worldId}:`;
const keyFor = (worldId, windowId) => windowId === LEGACY ? legacyKey(worldId) : prefix(worldId) + windowId;
const prefsKey = (worldId) => `worldbuilder:prefs:${worldId}`;

function read(key) {
  try {
    return JSON.parse(localStorage.getItem(key) || "null");
  } catch {
    return null;
  }
}

const upgrade = (state) => (state?.v === 1 ? migrateV1(state) : state?.v === VERSION ? state : null);

function forget(worldId, windowId) {
  try {
    localStorage.removeItem(keyFor(worldId, windowId));
  } catch {
    // Left for the next clean-up.
  }
}

// Every window's saved layout for this world ([{ windowId, state }]), and the
// one saved before per-window layouts, while no window has saved its own.
export function savedLayouts(worldId) {
  const entries = [];
  try {
    for (let i = 0; i < localStorage.length; i += 1) {
      const key = localStorage.key(i);
      if (!key?.startsWith(prefix(worldId))) continue;
      const state = upgrade(read(key));
      if (state) entries.push({ windowId: key.slice(prefix(worldId).length), state });
    }
  } catch {
    return entries;
  }
  if (!entries.length) {
    const legacy = upgrade(read(legacyKey(worldId)));
    if (legacy) entries.push({ windowId: LEGACY, state: legacy });
  }
  return entries;
}

// The layout this window starts with, and the window it came from when that was
// another (closed) window's: that entry is removed once this one has saved.
// Entries past keeping go now (windowlayouts.js staleEntries()).
export function pickLayout(worldId, { ownId, liveIds = [], othersOpen = false }) {
  const entries = savedLayouts(worldId);
  const chosen = chooseLayout(entries, { ownId, liveIds, othersOpen });
  const keep = [ownId, ...liveIds, ...(chosen ? [chosen.windowId] : [])];
  for (const windowId of staleEntries(entries, { keepIds: keep })) forget(worldId, windowId);
  return { state: chosen?.state || null, from: chosen && chosen.windowId !== ownId ? chosen.windowId : null };
}

// Just this window's own saved layout, if it has one (a reload).
export function ownLayout(worldId, windowId) {
  return upgrade(read(keyFor(worldId, windowId)));
}

// The world's display settings; before they had their own key, they were in
// the saved layout (`fallback`).
export function loadPrefs(worldId, fallback = null) {
  return read(prefsKey(worldId)) || fallback?.prefs || null;
}

// `windows.id` names this window's entry (read at each save: it can change once,
// when a copied window takes an id of its own). `adopted`: the entry this window
// started from, removed after its first save. `prefs()` returns the world's
// display settings to keep.
export function startPersistence({ worldId, windows, workspace, sidebar, prefs = null, adopted = null }) {
  let timer = null;
  let from = adopted;
  const write = (closed = null) => {
    clearTimeout(timer);
    timer = null;
    try {
      localStorage.setItem(keyFor(worldId, windows.id), JSON.stringify({
        v: VERSION,
        saved: Date.now(),
        closed,
        ...workspace.serialize(),
        sidebar: sidebar.serialize(),
      }));
      if (prefs) localStorage.setItem(prefsKey(worldId), JSON.stringify(prefs()));
      if (from && from !== windows.id) forget(worldId, from);
      from = null;
    } catch {
      // Not saved this time; the workspace itself is unaffected.
    }
  };
  const schedule = () => {
    clearTimeout(timer);
    timer = setTimeout(() => write(), 250);
  };
  workspace.addEventListener("change", schedule);
  workspace.addEventListener("tab-state", schedule);
  workspace.addEventListener("layout", schedule);
  sidebar.addEventListener("change", schedule);
  // The page going (closed or reloaded; it can't tell which): saved, and marked
  // as closed when that was. A reload clears the mark at its next save.
  window.addEventListener("pagehide", () => write(Date.now()));
  return { write };
}
