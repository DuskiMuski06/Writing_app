// Remembers each world's workspace in localStorage: open tabs and their order, the
// columns of panes with their widths and heights, which pane is active or maximized, and the sidebar
// (collapsed, sort, filters, closed folders). Restored on the next visit;
// documents that no longer exist are dropped quietly.
//
// Storage can be missing or full (private windows, quotas): every access is
// wrapped, and the app works the same without it.
//
// v: 2 (workspace-drag P2) holds columns of panes; a v: 1 layout (one row of
// panes) is read as one column per pane, with the same order and widths.
import { migrateV1 } from "./panelayout.js";

const VERSION = 2;
const keyFor = (worldId) => `worldbuilder:workspace:${worldId}`;

export function loadWorkspace(worldId) {
  try {
    const state = JSON.parse(localStorage.getItem(keyFor(worldId)) || "null");
    if (state?.v === 1) return migrateV1(state);
    return state?.v === VERSION ? state : null;
  } catch {
    return null;
  }
}

// `prefs()` returns other per-world display settings to keep (card names marked
// in writing, and opened with a click); they're saved under `prefs`.
export function startPersistence({ worldId, workspace, sidebar, prefs = null }) {
  let timer = null;
  const write = () => {
    clearTimeout(timer);
    timer = null;
    try {
      localStorage.setItem(keyFor(worldId), JSON.stringify({
        v: VERSION,
        ...workspace.serialize(),
        sidebar: sidebar.serialize(),
        ...(prefs ? { prefs: prefs() } : {}),
      }));
    } catch {
      // Not saved this time; the workspace itself is unaffected.
    }
  };
  const schedule = () => {
    clearTimeout(timer);
    timer = setTimeout(write, 250);
  };
  workspace.addEventListener("change", schedule);
  workspace.addEventListener("tab-state", schedule);
  workspace.addEventListener("layout", schedule);
  sidebar.addEventListener("change", schedule);
  // Don't lose the last change to the debounce when the page goes away.
  window.addEventListener("pagehide", () => { if (timer) write(); });
}
