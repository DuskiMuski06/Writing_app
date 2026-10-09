// "Detect in writing": a language's words marked wherever the user writes, with a
// tooltip giving their meaning. A display layer only: it never changes the text
// or anything saved.
//
// The editors are contenteditable="plaintext-only", so wrapping words in elements
// would break editing. Marks are instead CSS Custom Highlight API ranges
// (CSS.highlights), which paint over text without touching the DOM; the caret,
// undo and setText() are unaffected.
//
//   index    GET /api/worlds/{w}/lexicon: the languages with detection on and
//            their words (spelling, pronunciation, part of speech, two glosses).
//   pattern  one regular expression, longest spelling first, matching whole
//            words with Unicode boundaries, ignoring case.
//   editors  views call watch(el, {skip}) on the text they want marked. `skip()`
//            names a spelling never marked there (a word's own entry).
//
// Speed, measured in D6 on a 65,000-character section with 2,400 marks: the
// browser repaints every registered highlight range after any text change, so
// registering them all cost ~35 ms a keystroke (14 ms without). So:
//   - every mark is kept (live ranges, in document order), but only those within
//     a screen of the visible area are registered; scrolling swaps them in and out;
//   - typing inside a text node rescans only a window around the change: ranges
//     are live, so the browser has already shifted every mark after it. Anything
//     else (new lines, setText) rescans the whole editor;
//   - even so, the browser repaints the highlights of the text being typed in,
//     which grows with its length (+12 ms a keystroke at 11,000 characters, +45 ms
//     at 43,000, in headless Edge). So while the user types in an editor longer
//     than LONG_TEXT, its own marks pause, and come back TYPING_PAUSE after the
//     last keystroke. Other editors, and shorter ones, keep theirs throughout.
//
// The index is fetched again (debounced) whenever words, languages or their
// switches change, here or in another window (the store's events already carry
// news from sync.js). The tooltip shows on hover, or with TOOLTIP_SHORTCUT when the
// caret is inside a marked word; Escape closes it.
import { api, urls } from "./api.js";
import { announce, h } from "./dom.js";
import { writeWord } from "./scripts/index.js";

export const TOOLTIP_SHORTCUT = { key: ".", ctrlKey: true, label: "Ctrl+." };
const HOVER_DELAY = 350;    // ms the pointer rests on a word before its tooltip shows
const REBUILD_DELAY = 400;  // ms; a burst of word saves fetches the index once
const MAX_GLOSSES = 2;
const LONG_TEXT = 8000;     // characters; past this an editor's marks pause while it's typed in
const TYPING_PAUSE = 600;   // ms after the last keystroke before they come back
const BOUNDARY = "[\\p{L}\\p{M}\\p{N}]";

const keyOf = (text) => String(text || "").normalize("NFC").toLowerCase();
const escape = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const before = (a, b) => a.range.compareBoundaryPoints(Range.START_TO_START, b.range) < 0;

class Detector {
  constructor() {
    this.supported = typeof Highlight === "function" && Boolean(globalThis.CSS?.highlights);
    // element -> { skip, ranges: [{range, entries}] in document order, shown: Set of
    // registered ranges, observer, pending, full, edits }
    this.editors = new Map();
    this.entries = new Map();   // spelling key -> [{ word, language }]
    this.pattern = null;
    this.longest = 0;           // the longest spelling, in UTF-16 units
    this.lastScanMs = 0;        // recent rescan time, for the speed check
    if (!this.supported) return;
    this.marks = new Highlight();
    this.hovered = new Highlight();
    CSS.highlights.set("lexicon", this.marks);
    CSS.highlights.set("lexicon-hover", this.hovered);
  }

  // --- the index ---

  start(store) {
    if (!this.supported || this.store) return;
    this.store = store;
    const soon = () => {
      clearTimeout(this.rebuildTimer);
      this.rebuildTimer = setTimeout(() => this.load(), REBUILD_DELAY);
    };
    store.addEventListener("word", soon);
    store.addEventListener("word-removed", soon);
    store.addEventListener("lexicon", soon);
    store.addEventListener("documents-refreshed", soon);
    store.addEventListener("document", (event) => { if (event.detail.doc?.kind === "language") soon(); });
    this.buildTooltip();
    this.listen();
    this.load();
  }

  async load() {
    if (!this.store?.worldId) return;
    let index;
    try {
      index = await api.get(`${urls.world(this.store.worldId)}/lexicon`);
    } catch {
      return;  // keep the marks there are; the next change tries again
    }
    const languages = new Map(index.languages.map((language) => [language.id, language]));
    this.entries = new Map();
    for (const word of index.words) {
      const language = languages.get(word.language_id);
      const key = keyOf(word.spelling);
      if (!language || !key) continue;
      if (!this.entries.has(key)) this.entries.set(key, []);
      this.entries.get(key).push({ word, language });
    }
    // A tooltip lists same-spelled words by language name, the same every time.
    for (const list of this.entries.values()) list.sort((a, b) => a.language.title.localeCompare(b.language.title));
    const spellings = [...this.entries.keys()].sort((a, b) => b.length - a.length);
    this.longest = spellings[0]?.length || 0;
    this.pattern = spellings.length
      ? new RegExp(`(?<!${BOUNDARY})(?:${spellings.map(escape).join("|")})(?!${BOUNDARY})`, "giu")
      : null;
    this.hide();
    this.scanAll();
  }

  // --- editors ---

  /** Mark detected words in `el`. `skip()` returns a spelling not to mark there. */
  watch(el, { skip = null } = {}) {
    if (!this.supported) return () => {};
    this.prune();
    // `edits`: text nodes typed in since the last frame, with their text before.
    const editor = { skip, ranges: [], shown: new Set(), pending: false, full: false, edits: new Map(),
      length: 0, typing: false, resume: 0 };
    editor.observer = new MutationObserver((records) => {
      for (const record of records) {
        if (record.type !== "characterData") editor.full = true;
        else if (!editor.edits.has(record.target)) editor.edits.set(record.target, record.oldValue ?? "");
      }
      if (editor.length > LONG_TEXT && el.contains(document.activeElement)) this.pauseWhileTyping(el, editor);
      this.schedule(el, editor);
    });
    editor.observer.observe(el, { characterData: true, characterDataOldValue: true, childList: true, subtree: true });
    this.editors.set(el, editor);
    this.scan(el, editor);
    return () => this.unwatch(el);
  }

  // Long text being typed in: take its marks off screen until the typing stops.
  pauseWhileTyping(el, editor) {
    if (!editor.typing) {
      editor.typing = true;
      for (const range of editor.shown) this.marks.delete(range);
      editor.shown.clear();
    }
    clearTimeout(editor.resume);
    editor.resume = setTimeout(() => {
      editor.typing = false;
      if (this.editors.get(el) === editor) this.show(el, editor);
    }, TYPING_PAUSE);
  }

  unwatch(el) {
    const editor = this.editors.get(el);
    if (!editor) return;
    clearTimeout(editor.resume);
    editor.observer.disconnect();
    this.clear(editor);
    this.editors.delete(el);
  }

  // Editors whose element left the page (a closed card, a removed section).
  prune() {
    for (const el of [...this.editors.keys()]) if (!el.isConnected) this.unwatch(el);
  }

  schedule(el, editor) {
    if (editor.pending) return;
    editor.pending = true;
    requestAnimationFrame(() => {
      editor.pending = false;
      if (this.editors.get(el) !== editor) return;
      if (editor.full) {
        this.scan(el, editor);
      } else {
        const started = performance.now();
        for (const [node, old] of editor.edits) if (el.contains(node)) this.rescanAround(editor, node, old);
        this.show(el, editor);
        this.timed(started);
      }
      editor.full = false;
      editor.edits.clear();
    });
  }

  scanAll() {
    this.prune();
    for (const [el, editor] of this.editors) this.scan(el, editor);
  }

  clear(editor) {
    for (const { range } of editor.ranges) {
      this.marks.delete(range);
      this.hovered.delete(range);
    }
    editor.ranges = [];
    editor.shown.clear();
  }

  // The whole editor, from scratch.
  scan(el, editor) {
    const started = performance.now();
    this.clear(editor);
    if (!this.pattern || !el.isConnected) return;
    const skipped = editor.skip ? keyOf(editor.skip()) : "";
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    editor.length = 0;
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      editor.length += node.data.length;
      this.pattern.lastIndex = 0;
      let match;
      while ((match = this.pattern.exec(node.data))) {
        const mark = this.mark(node, match, skipped);
        if (mark) editor.ranges.push(mark);  // found in document order
      }
    }
    this.show(el, editor);
    this.timed(started);
  }

  // One text node changed from `old` to its current text: drop and redo the marks
  // that start within reach of the change; the rest were shifted by the browser.
  rescanAround(editor, node, old) {
    const now = node.data;
    editor.length += now.length - old.length;
    if (!this.pattern) return;
    const shortest = Math.min(old.length, now.length);
    let head = 0;
    while (head < shortest && old.charCodeAt(head) === now.charCodeAt(head)) head += 1;
    let tail = 0;
    while (tail < shortest - head && old.charCodeAt(old.length - 1 - tail) === now.charCodeAt(now.length - 1 - tail)) tail += 1;
    // A mark starting earlier than this ends before the change (no spelling is longer).
    const reach = this.longest + 1;
    const from = Math.max(0, head - reach);
    const to = Math.min(now.length, now.length - tail + reach);
    editor.ranges = editor.ranges.filter((mark) => {
      const { range } = mark;
      if (range.startContainer !== node) return true;
      if (!range.collapsed && (range.startOffset < from || range.startOffset >= to)) return true;
      this.marks.delete(range);
      this.hovered.delete(range);
      editor.shown.delete(range);
      return false;
    });
    const skipped = editor.skip ? keyOf(editor.skip()) : "";
    this.pattern.lastIndex = from;
    let match;
    while ((match = this.pattern.exec(now)) && match.index < to) {
      const mark = this.mark(node, match, skipped);
      if (!mark) continue;
      // Keep document order: the visible-window search depends on it.
      let lo = 0;
      let hi = editor.ranges.length;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (before(editor.ranges[mid], mark)) lo = mid + 1;
        else hi = mid;
      }
      editor.ranges.splice(lo, 0, mark);
    }
  }

  mark(node, match, skipped) {
    const key = keyOf(match[0]);
    const entries = this.entries.get(key) || [];
    if (!entries.length || key === skipped) return null;
    const range = new Range();
    range.setStart(node, match.index);
    range.setEnd(node, match.index + match[0].length);
    return { range, entries };
  }

  // Register the editor's marks within a screen of the visible area, and only
  // those (found by binary search, since marks are in document order).
  show(el, editor) {
    if (editor.typing) return;  // paused (long text being typed in); back after the pause
    const margin = window.innerHeight;
    const top = -margin;
    const bottom = window.innerHeight + margin;
    const box = el.getBoundingClientRect();
    let start = 0;
    let end = 0;
    if (box.height && box.bottom >= top && box.top <= bottom) {
      const rect = (i) => editor.ranges[i].range.getBoundingClientRect();
      let lo = 0;
      let hi = editor.ranges.length;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (rect(mid).bottom < top) lo = mid + 1;
        else hi = mid;
      }
      start = lo;
      hi = editor.ranges.length;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (rect(mid).top <= bottom) lo = mid + 1;
        else hi = mid;
      }
      end = lo;
    }
    const wanted = new Set(editor.ranges.slice(start, end).map((mark) => mark.range));
    for (const range of editor.shown) {
      if (wanted.has(range)) continue;
      this.marks.delete(range);
      editor.shown.delete(range);
    }
    for (const range of wanted) {
      if (editor.shown.has(range)) continue;
      editor.shown.add(range);
      if (range !== this.hoverMark?.range) this.marks.add(range);
    }
  }

  showAll() {
    for (const [el, editor] of this.editors) if (el.isConnected) this.show(el, editor);
  }

  timed(started) {
    this.lastScanMs = Math.max(performance.now() - started, this.lastScanMs * 0.9);
  }

  // The mark at a point in the page (node + offset), or null.
  markAt(node, offset) {
    const el = node?.nodeType === Node.TEXT_NODE ? node.parentElement : node;
    for (let n = el; n; n = n.parentElement) {
      const editor = this.editors.get(n);
      if (!editor) continue;
      return editor.ranges.find(({ range }) => range.startContainer === node
        && offset >= range.startOffset && offset <= range.endOffset) || null;
    }
    return null;
  }

  // --- hover, the keyboard and the tooltip ---

  listen() {
    document.addEventListener("pointermove", (event) => {
      if (this.moveFrame) return;
      this.moveFrame = requestAnimationFrame(() => {
        this.moveFrame = 0;
        this.hoverAt(event.clientX, event.clientY);
      });
    }, { passive: true });
    document.addEventListener("keydown", (event) => this.onKey(event), true);
    // Typing hides a tooltip that would now be in the way.
    document.addEventListener("input", () => this.hide(), true);
    // Scrolling moves the visible window (and hides the tooltip).
    const reveal = () => {
      if (this.scrollFrame) return;
      this.scrollFrame = requestAnimationFrame(() => {
        this.scrollFrame = 0;
        this.showAll();
      });
    };
    document.addEventListener("scroll", () => {
      this.hide();
      reveal();
    }, true);
    window.addEventListener("resize", reveal);
    window.addEventListener("blur", () => this.hide());
  }

  hoverAt(x, y) {
    const position = document.caretPositionFromPoint?.(x, y);
    const node = position?.offsetNode;
    const mark = node ? this.markAt(node, position.offset) : null;
    // The caret position is the nearest one, even past the end of a line: the
    // pointer must be on the word itself.
    const over = mark && [...mark.range.getClientRects()].some((r) => x >= r.left && x <= r.right && y >= r.top && y <= r.bottom);
    const hit = over ? mark : null;
    if (hit?.range === this.hoverMark?.range) return;
    this.setHover(hit);
    clearTimeout(this.hoverTimer);
    if (this.tipSource === "pointer") this.hide();
    if (hit) this.hoverTimer = setTimeout(() => this.tooltip(hit, "pointer"), HOVER_DELAY);
  }

  // The hovered word moves from the dotted marks to the brighter ones (one
  // underline, never two on top of each other).
  setHover(mark) {
    if (this.hoverMark) {
      const { range } = this.hoverMark;
      this.hovered.delete(range);
      for (const editor of this.editors.values()) if (editor.shown.has(range)) this.marks.add(range);
    }
    this.hoverMark = mark;
    if (mark) {
      this.marks.delete(mark.range);
      this.hovered.add(mark.range);
    }
  }

  onKey(event) {
    if (event.key === "Escape" && !this.tip.hidden) {
      this.hide();  // the key still does whatever else it does
      return;
    }
    const shortcut = event.key === TOOLTIP_SHORTCUT.key && event.ctrlKey === TOOLTIP_SHORTCUT.ctrlKey
      && !event.altKey && !event.metaKey && !event.shiftKey;
    if (!shortcut) return;
    const selection = window.getSelection();
    const mark = selection?.rangeCount ? this.markAt(selection.focusNode, selection.focusOffset) : null;
    if (!mark) return;  // anywhere else the key is left alone
    event.preventDefault();
    this.tooltip(mark, "keyboard");
    announce(this.spoken(mark));
  }

  buildTooltip() {
    this.tip = h("div", { class: "lx-tip", role: "tooltip", id: "lexicon-tooltip", hidden: true });
    document.body.append(this.tip);
  }

  tooltip(mark, source) {
    this.tip.replaceChildren(...mark.entries.map(({ word, language }) => {
      const drawn = writeWord(language, word.spelling, { worldId: this.store.worldId });
      drawn?.setAttribute("aria-hidden", "true");
      drawn?.removeAttribute("role");
      return h("div", { class: "lx-tip-entry" },
        drawn ? h("div", { class: "lx-tip-script" }, drawn) : null,
        h("div", { class: "lx-tip-head" },
          h("strong", { class: "lx-tip-spelling" }, word.spelling),
          word.pronunciation ? h("span", { class: "lx-tip-pron" }, `| ${word.pronunciation} |`) : null,
          word.part_of_speech ? h("span", { class: "lx-tip-pos" }, word.part_of_speech) : null),
        word.glosses.length
          ? h("ol", { class: "lx-tip-glosses" }, word.glosses.slice(0, MAX_GLOSSES).map((g) => h("li", {}, g)))
          : h("p", { class: "lx-tip-none" }, "No definition yet."),
        h("p", { class: "lx-tip-language" }, language.title));
    }));
    this.tip.hidden = false;
    this.tipSource = source;
    // Above the word, or below when there's no room; inside the window sideways.
    const rect = mark.range.getBoundingClientRect();
    const width = this.tip.offsetWidth;
    const height = this.tip.offsetHeight;
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
    const top = rect.top - height - 8 >= 8 ? rect.top - height - 8 : rect.bottom + 8;
    this.tip.style.setProperty("left", `${left}px`);
    this.tip.style.setProperty("top", `${top}px`);
  }

  spoken(mark) {
    return mark.entries.map(({ word, language }) => [
      `${word.spelling}, ${language.title}`,
      word.part_of_speech,
      word.glosses.slice(0, MAX_GLOSSES).join("; ") || "no definition yet",
    ].filter(Boolean).join(": ")).join(". Also ");
  }

  hide() {
    clearTimeout(this.hoverTimer);
    if (this.tip && !this.tip.hidden) this.tip.hidden = true;
    this.tipSource = "";
  }
}

export const detector = new Detector();

/** Mark detected words in an editable element; returns a function that stops. */
export function watch(el, options) {
  return detector.watch(el, options);
}

export function startDetection(store) {
  detector.start(store);
}
