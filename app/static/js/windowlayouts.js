// Several windows of one world (workspace-drag P3): pure helpers, tested under
// Node (tests/js/windowlayouts_test.mjs). Each window saves its own layout
// (persist.js); these decide which saved layout a window starts with, which
// entries are old enough to go, a window's number and its name.

export const KEEP_MS = 30 * 24 * 60 * 60 * 1000;   // a closed window's layout is kept 30 days…
export const KEEP_CLOSED = 8;                       // …and at most this many of them per world

// When an entry was last true: closed, else last saved (a window that crashed
// never said it closed).
export const stamp = (entry) => Number(entry?.state?.closed || entry?.state?.saved || 0);

// The layout a window starts with, from `entries` ([{ windowId, state }]):
// - its own (a reload, or the browser bringing the window back), else
// - nothing, when another window of the world is open (a fresh window there
//   starts with the new-tab page, the user's answer), else
// - the newest one no open window holds (the first window after a restart).
export function chooseLayout(entries, { ownId, liveIds = [], othersOpen = false } = {}) {
  const own = entries.find((entry) => entry.windowId === ownId);
  if (own) return own;
  if (othersOpen) return null;
  const free = entries.filter((entry) => !liveIds.includes(entry.windowId));
  return free.sort((a, b) => stamp(b) - stamp(a))[0] || null;
}

// Entries to remove: older than KEEP_MS, or beyond the newest KEEP_CLOSED. Open
// windows' entries (`keepIds`) always stay.
export function staleEntries(entries, { now = Date.now(), keepIds = [] } = {}) {
  const others = entries.filter((entry) => !keepIds.includes(entry.windowId));
  const old = others.filter((entry) => now - stamp(entry) > KEEP_MS);
  const recent = others.filter((entry) => now - stamp(entry) <= KEEP_MS).sort((a, b) => stamp(b) - stamp(a));
  return [...old, ...recent.slice(KEEP_CLOSED)].map((entry) => entry.windowId);
}

// The lowest window number nobody holds (from 1).
export function lowestFree(taken) {
  let n = 1;
  while (taken.includes(n)) n += 1;
  return n;
}

// What "Move to window…" calls a window: its active document's title, and how
// many other documents it has open. Never a made-up title.
export function windowName({ active = "", count = 0 } = {}) {
  if (!active) return "New tab";
  return count > 1 ? `${active} and ${count - 1} more` : active;
}
