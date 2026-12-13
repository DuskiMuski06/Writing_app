// Copying items between canvases (§25), as blocks are copied (blocks/clipboard.js):
// the copy goes on the system clipboard as JSON under a private type, with the
// items' words as plain text (so pasting into a chapter gives the titles and the
// notes' text), and it's also kept here, in memory and in localStorage, so it
// pastes in this app's other windows and where the system clipboard is refused.
// Paste reads the system clipboard only where reading is already allowed (no
// prompt is ever raised for it), else the kept copy.
//
// A copy: { world, canvas, at, origin, items } (canvasops.clipItems); `at` tells
// copies apart, so pasting the same one again steps further along.
export const CANVAS_MIME = "web application/x-worldbuilder-canvas+json";
const STORE_KEY = "worldbuilder:canvas-clipboard";

let held = null;

function readKept() {
  try {
    const raw = localStorage.getItem(STORE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

window.addEventListener("storage", (event) => {
  if (event.key === STORE_KEY) held = readKept();
});

export async function copyItems(clip, text) {
  held = clip;
  try { localStorage.setItem(STORE_KEY, JSON.stringify(clip)); } catch { /* kept in memory only */ }
  try {
    if (window.ClipboardItem && ClipboardItem.supports?.(CANVAS_MIME)) {
      await navigator.clipboard.write([new ClipboardItem({
        "text/plain": new Blob([text], { type: "text/plain" }),
        [CANVAS_MIME]: new Blob([JSON.stringify(clip)], { type: CANVAS_MIME }),
      })]);
    } else {
      await navigator.clipboard.writeText(text);
    }
    return true;
  } catch {
    return false;
  }
}

async function readSystem() {
  try {
    const state = await navigator.permissions?.query({ name: "clipboard-read" });
    if (state?.state !== "granted") return null;
    for (const item of await navigator.clipboard.read()) {
      if (!item.types.includes(CANVAS_MIME)) continue;
      const parsed = JSON.parse(await (await item.getType(CANVAS_MIME)).text());
      return Array.isArray(parsed?.items) ? parsed : null;
    }
  } catch { /* refused or not there */ }
  return null;
}

/** The copy a paste would bring, or null. */
export async function readClip() {
  const found = (await readSystem()) || held || (held = readKept());
  return Array.isArray(found?.items) && found.items.length ? found : null;
}
