// Two pickers for a language's settings:
//   glyphPicker  a popover grid of a built-in script's 30 glyph slots, each with
//                the letters that currently map to it (letter map, fused pairs);
//   charPicker   a dialog of the characters an uploaded font contains, grouped by
//                Unicode block (the list cached on the server at upload).
// Both are keyboard-first: arrow keys move through the grid, Enter picks, Escape
// closes and returns focus to the button that opened them.
import { api, urls } from "../api.js";
import { dialogShell } from "../dialogs.js";
import { fold, h, uid } from "../dom.js";
import { glyphTile } from "../scripts/index.js";
import { SLOT_COUNT } from "../scripts/tokenize.js";

const GLYPH_COLUMNS = 6;
const CHAR_COLUMNS = 10;
const BLOCK_PREVIEW = 400;  // characters shown per block before "Show all"

// Arrow keys over a grid of buttons laid out in `columns` columns (roving focus).
function gridKeys(container, columns) {
  container.addEventListener("keydown", (event) => {
    const buttons = [...container.querySelectorAll("button.is-cell:not([hidden])")];
    const index = buttons.indexOf(document.activeElement);
    if (index < 0) return;
    const step = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: columns, ArrowUp: -columns }[event.key];
    let to = step === undefined ? (event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1 : -1) : index + step;
    if (to === -1 && step === undefined) return;
    event.preventDefault();
    to = Math.max(0, Math.min(buttons.length - 1, to));
    for (const button of buttons) button.tabIndex = -1;
    buttons[to].tabIndex = 0;
    buttons[to].focus();
  });
}

let openPopover = null;

export function closeGlyphPicker({ restoreFocus = false } = {}) {
  if (!openPopover) return;
  const { root, anchor, cleanup } = openPopover;
  openPopover = null;
  cleanup();
  root.remove();
  anchor.setAttribute("aria-expanded", "false");
  if (restoreFocus) anchor.focus();
}

/**
 * Open the glyph grid under `anchor`. `lettersFor(slot)` names what maps there;
 * `onPick(slot)` gets the choice.
 */
export function glyphPicker(anchor, { scriptId, current, label, lettersFor, onPick }) {
  closeGlyphPicker();
  const root = h("div", { class: "lx-glyph-picker", role: "dialog", "aria-label": label });
  const grid = h("div", { class: "lx-glyph-grid" });
  for (let slot = 0; slot < SLOT_COUNT; slot += 1) {
    const letters = lettersFor(slot);
    const button = h("button", {
      type: "button", class: `lx-glyph-cell is-cell${slot === current ? " is-current" : ""}`,
      tabindex: slot === (current ?? 0) ? "0" : "-1",
      "aria-label": `Glyph ${slot + 1}${letters ? `, now ${letters}` : ", unused"}`,
      "aria-pressed": String(slot === current),
    }, h("span", { class: "lx-glyph-cell-art" }, glyphTile(scriptId, slot)),
      h("span", { class: "lx-glyph-cell-letters", "aria-hidden": "true" }, letters || "·"));
    button.addEventListener("click", () => {
      closeGlyphPicker();
      anchor.focus();
      onPick(slot);
    });
    grid.append(button);
  }
  gridKeys(grid, GLYPH_COLUMNS);
  root.append(grid);
  document.body.append(root);

  // Under the anchor, kept inside the window.
  const rect = anchor.getBoundingClientRect();
  const width = root.offsetWidth;
  const height = root.offsetHeight;
  const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
  const top = rect.bottom + height + 8 < window.innerHeight ? rect.bottom + 4 : Math.max(8, rect.top - height - 4);
  root.style.setProperty("left", `${left}px`);
  root.style.setProperty("top", `${top}px`);

  const onKey = (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      closeGlyphPicker({ restoreFocus: true });
    } else if (event.key === "Tab") {
      event.preventDefault();  // one stop: the grid; Escape leaves
    }
  };
  const onDown = (event) => {
    if (!root.contains(event.target) && event.target !== anchor) closeGlyphPicker();
  };
  root.addEventListener("keydown", onKey);
  document.addEventListener("pointerdown", onDown, true);
  anchor.setAttribute("aria-expanded", "true");
  openPopover = { root, anchor, cleanup: () => document.removeEventListener("pointerdown", onDown, true) };
  (grid.querySelector('[tabindex="0"]') || grid.firstChild).focus();
}

// --- the character picker ---

const charLists = new Map();  // font id -> blocks (from GET …/font/chars)

/** The font's characters grouped by block: [{block, count, ranges}], cached per font file. */
export async function fontChars(worldId, languageId, font) {
  if (!charLists.has(font.id)) {
    charLists.set(font.id, api.get(`${urls.language(worldId, languageId)}/font/chars`)
      .then((data) => data.blocks)
      .catch((error) => {
        charLists.delete(font.id);
        throw error;
      }));
  }
  return charLists.get(font.id);
}

/** Every code point in the font, for "the font has no glyph for …" warnings. */
export async function fontCodepoints(worldId, languageId, font) {
  const blocks = await fontChars(worldId, languageId, font);
  const set = new Set();
  for (const block of blocks) for (const [from, to] of block.ranges) for (let cp = from; cp <= to; cp += 1) set.add(cp);
  return set;
}

const hex = (cp) => `U+${cp.toString(16).toUpperCase().padStart(4, "0")}`;

/** Resolves with the chosen character, or null. `family` draws the characters. */
export function charPicker({ worldId, languageId, font, family }) {
  return new Promise((resolve) => {
    const helpId = uid("chars-help-");
    const dialog = dialogShell(`Characters in ${font.family_name || font.original_name || "the font"}`, helpId);
    dialog.classList.add("lx-chars");
    const search = h("input", { type: "search", class: "lx-chars-search", autocomplete: "off", spellcheck: "false",
      "aria-label": "Find a character", placeholder: "Find: type a character or a code such as E000", "aria-describedby": helpId });
    const body = h("div", { class: "lx-chars-body" }, h("p", { class: "pane-message" }, "Loading…"));
    let result = null;
    let blocks = [];

    const cell = (cp) => {
      const char = String.fromCodePoint(cp);
      const button = h("button", { type: "button", class: "lx-char-cell is-cell", tabindex: "-1",
        "aria-label": `${hex(cp)}`, title: hex(cp), dataset: { cp: String(cp) } },
        h("span", { class: "lx-char-glyph", style: { "font-family": family ? `"${family}"` : "" } }, char));
      button.addEventListener("click", () => {
        result = char;
        dialog.close("ok");
      });
      return button;
    };

    const render = () => {
      const needle = search.value.trim();
      const code = /^(u\+)?[0-9a-f]{2,6}$/i.test(needle) ? parseInt(needle.replace(/^u\+/i, ""), 16) : null;
      const wanted = needle ? (cp) => cp === code || String.fromCodePoint(cp) === needle || fold(hex(cp)).includes(fold(needle)) : null;
      const sections = [];
      for (const block of blocks) {
        const all = [];
        for (const [from, to] of block.ranges) for (let cp = from; cp <= to; cp += 1) all.push(cp);
        const shown = wanted ? all.filter(wanted) : all;
        if (!shown.length) continue;
        const grid = h("div", { class: "lx-char-grid", role: "group", "aria-label": block.block });
        const limit = wanted ? shown.length : Math.min(shown.length, BLOCK_PREVIEW);
        grid.append(...shown.slice(0, limit).map(cell));
        const more = shown.length > limit
          ? h("button", { type: "button", class: "lx-link" }, `Show all ${shown.length}`)
          : null;
        more?.addEventListener("click", () => {
          grid.append(...shown.slice(limit).map(cell));
          more.remove();
        });
        sections.push(h("section", { class: "lx-char-block" },
          h("h3", {}, block.block, h("span", { class: "count" }, ` ${shown.length}`)), grid, more));
      }
      body.replaceChildren(...(sections.length ? sections : [h("p", { class: "pane-message" }, "No character matches.")]));
      const first = body.querySelector("button.is-cell");
      if (first) first.tabIndex = 0;
    };

    search.addEventListener("input", render);
    search.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        body.querySelector('button.is-cell[tabindex="0"]')?.focus();
      }
    });
    gridKeys(body, CHAR_COLUMNS);

    dialog.append(h("div", { class: "dialog-body" },
      h("p", { class: "lx-chars-help", id: helpId }, "Pick a character to add it to the row's output."),
      search, body));
    dialog.addEventListener("close", () => resolve(result));
    document.body.append(dialog);
    dialog.showModal();
    search.focus();

    fontChars(worldId, languageId, font)
      .then((list) => {
        blocks = list;
        render();
      })
      .catch((error) => body.replaceChildren(h("p", { class: "pane-message" }, `Couldn't load the characters. ${error.message}`)));
  });
}
