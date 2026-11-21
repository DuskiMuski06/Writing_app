// Copying and pasting blocks (spec 10).
//   Copy puts the block on the system clipboard as JSON under a private type (a
//   Chromium "web " custom format), with its text as text/plain, so pasting it
//   into anything else gives its words. It's also kept here, in memory and in
//   localStorage, so "Paste block" works where the system clipboard is refused,
//   and in this app's other windows.
//   Paste reads the system clipboard's block only where reading is already
//   allowed (no prompt is ever raised for it), else the kept copy. What comes
//   back is always a fresh copy: new ids (ops.withNewIds).
import { blockParts } from "../cardtext.js";
import { withNewIds } from "./ops.js";

export const BLOCK_MIME = "web application/x-worldbuilder-block+json";
const STORE_KEY = "worldbuilder:block-clipboard";
const CHANGED = "block-clipboard";

let held = null;  // { block, world, card, images }

export const clipboardEvents = new EventTarget();

function readKept() {
  try {
    const raw = localStorage.getItem(STORE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

// Another window copied a block.
window.addEventListener("storage", (event) => {
  if (event.key !== STORE_KEY) return;
  held = readKept();
  clipboardEvents.dispatchEvent(new Event(CHANGED));
});

export function hasBlock() {
  if (!held) held = readKept();
  return Boolean(held?.block);
}

// The block's text in reading order, as one plain text.
export function plainText(block) {
  const parts = blockParts(block);
  return parts.map((p) => p.text).filter((t) => t && t.trim()).join("\n\n");
}

/**
 * Copy `block` from `card` (the card's images go with it, for media blocks).
 * Returns whether the system clipboard took it (the kept copy always does).
 */
export async function copyBlock(block, { world, card, images = [] }) {
  held = { block: structuredClone(block), world, card, images: structuredClone(images) };
  try { localStorage.setItem(STORE_KEY, JSON.stringify(held)); } catch { /* kept in memory only */ }
  clipboardEvents.dispatchEvent(new Event(CHANGED));
  const text = plainText(block);
  try {
    if (window.ClipboardItem && ClipboardItem.supports?.(BLOCK_MIME)) {
      await navigator.clipboard.write([new ClipboardItem({
        "text/plain": new Blob([text], { type: "text/plain" }),
        [BLOCK_MIME]: new Blob([JSON.stringify(held)], { type: BLOCK_MIME }),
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
      if (!item.types.includes(BLOCK_MIME)) continue;
      const parsed = JSON.parse(await (await item.getType(BLOCK_MIME)).text());
      return parsed?.block ? parsed : null;
    }
  } catch { /* refused or not there */ }
  return null;
}

/** What a paste would give: { block (with new ids), world, card, images }, or null. */
export async function pasteBlock() {
  const found = (await readSystem()) || (hasBlock() ? held : null);
  if (!found?.block) return null;
  return { ...found, block: withNewIds(found.block) };
}
