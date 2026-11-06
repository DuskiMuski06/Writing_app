// Marks in what the user writes: a display layer only. It never changes the text
// or anything saved. Shared by two sources: dictionary words (detect.js) and card
// names (mentionmarks.js).
//
// The editors are contenteditable="plaintext-only", so wrapping words in elements
// would break editing. Marks are instead CSS Custom Highlight API ranges
// (CSS.highlights), which paint over text without touching the DOM; the caret,
// undo and setText() are unaffected.
//
//   sources  each source has its own pattern, its own highlights (`name` and
//            `name-hover`), its marks per editor and its preview. A source
//            subclasses MarkSource and joins with engine.add(source).
//   editors  views call watch(el, options) on the text they want marked; every
//            source scans it. Options: `skip()` (a spelling the dictionary never
//            marks there), `card` (the card whose own names aren't marked there),
//            `exactCase` (card names only as spelled: a chapter's text) and
//            `links` (the text has [[links]]: a chapter's. Words and names inside
//            a link aren't marked; the link is, by the link source).
//   overlap  where a card name and a dictionary word overlap, one shows
//            (overlap.js): the same span, the card name; one inside the other, the
//            outer; partly overlapping, the longer, then the card name. Each
//            source still finds all its marks; the rule applies when marks are
//            registered and when one is hovered or reached from the keyboard.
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
//     than LONG_TEXT, its marks pause (every source's together) and come back
//     TYPING_PAUSE after the last keystroke. Other editors, and shorter ones,
//     keep theirs throughout.
//
// The tooltip shows on hover, or with TOOLTIP_SHORTCUT when the caret is inside a
// mark; Escape closes it. A source that can open what it marks (card names) does
// so with OPEN_SHORTCUT or Ctrl/Cmd+click, taking the key only inside its mark.
// When it also sets `clickOpens` (F7), a plain click opens it too, like a link,
// and the pointer is a hand over its marks. Only a real single click counts: the
// pointer moved less than CLICK_SLOP between press and release, nothing is
// selected afterwards, and no second click comes within OPEN_DELAY (a double
// click selects the word and opens nothing). The press is never prevented, so
// dragging to select from inside a mark works as before, and Alt+click just
// places the caret.
import { announce, h } from "./dom.js";
import { beats, hidden as hiddenByOverlap } from "./overlap.js";

export const TOOLTIP_SHORTCUT = { key: ".", ctrlKey: true, label: "Ctrl+." };
export const OPEN_SHORTCUT = { key: "Enter", label: "Ctrl+Enter" };  // Cmd+Enter on a Mac too
const HOVER_DELAY = 350;    // ms the pointer rests on a mark before its tooltip shows
const LONG_TEXT = 8000;     // characters; past this an editor's marks pause while it's typed in
const TYPING_PAUSE = 600;   // ms after the last keystroke before they come back
const OPEN_DELAY = 300;     // ms a plain click on a mark waits for a second click before it opens
const CLICK_SLOP = 4;       // px the pointer may move between press and release and still click
export const BOUNDARY = "[\\p{L}\\p{M}\\p{N}]";

export const keyOf = (text) => String(text || "").normalize("NFC").toLowerCase();
export const escapeRegExp = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const before = (a, b) => a.range.compareBoundaryPoints(Range.START_TO_START, b.range) < 0;
const LINK_CHARS = /[[\]|]/;

// Whether `index` in a line falls inside a [[link]]: an opening "[[" before it
// with no "]]" between, and a "]]" after it (a link never spans lines).
export function insideLink(text, index) {
  const open = text.lastIndexOf("[[", index - 1);
  if (open < 0) return false;
  const closedBefore = text.lastIndexOf("]]", index - 1);
  if (closedBefore > open) return false;
  return text.indexOf("]]", index) >= 0;
}
const span = (mark, kind) => ({ start: mark.range.startOffset, end: mark.range.endOffset, kind, mark });

// A whole-word pattern for these strings, longest first, ignoring case unless asked.
export function wordPattern(strings, { ignoreCase = true } = {}) {
  const sorted = [...strings].sort((a, b) => b.length - a.length);
  return sorted.length
    ? new RegExp(`(?<!${BOUNDARY})(?:${sorted.map(escapeRegExp).join("|")})(?!${BOUNDARY})`, ignoreCase ? "giu" : "gu")
    : null;
}

export class MarkSource {
  // kind: "word" or "name" (overlap.js).
  constructor(name, kind) {
    this.name = name;
    this.kind = kind;
    this.editors = new Map();  // element -> { ranges: [marks] in document order, shown: Set of registered ranges, … }
    this.pattern = null;
    this.longest = 0;          // the longest string matched, in UTF-16 units
    if (engine.supported) {
      this.marks = new Highlight();
      this.hovered = new Highlight();
      CSS.highlights.set(name, this.marks);
      CSS.highlights.set(`${name}-hover`, this.hovered);
    }
  }

  get lastScanMs() { return engine.lastScanMs; }
  set lastScanMs(value) { engine.lastScanMs = value; }

  // For subclasses.
  start(store) {}                      // begin loading the source's index
  editorState(options) { return {}; }  // extra per-editor fields from watch()'s options
  scanContext(editor) { return null; } // computed once per scan of an editor
  patternFor(editor) { return this.pattern; }  // the pattern used in this editor
  mark(node, match, context) { return null; }  // { range, … } or null
  render(mark, extra) { return []; }   // the tooltip's contents
  spoken(mark, extra) { return ""; }   // what Ctrl+. reads out
  // A source that can open what it marks defines open(mark, { beside, x, y, keyboard }),
  // and sets `clickOpens` for a plain click to open it too.
}

class MarkEngine {
  constructor() {
    this.supported = typeof Highlight === "function" && Boolean(globalThis.CSS?.highlights);
    this.sources = [];
    // element -> { options, observer, pending, full, edits, length, typing, resume }
    this.elements = new Map();
    this.lastScanMs = 0;        // recent rescan time, for the speed check
    this.hover = null;          // { source, mark } under the pointer
    this.press = null;          // the last primary-button press: { x, y }
    this.pending = 0;           // a plain click's open, waiting out OPEN_DELAY
    this.handOver = null;       // the editor showing the hand pointer (over a mark that opens)
  }

  add(source) {
    this.sources.push(source);
  }

  start(store, ctx = null) {
    if (this.store) return;
    this.store = store;
    this.ctx = ctx;
    this.buildTooltip();
    if (this.supported) this.listen();
    for (const source of this.sources) source.start(store);
  }

  // A source's index changed: scan every editor for it again.
  rescan(source) {
    this.hide();
    this.prune();
    for (const [el, state] of this.elements) {
      const editor = source.editors.get(el);
      if (editor) this.scanSource(el, state, source, editor);
      this.show(el, state);
    }
  }

  // --- editors ---

  watch(el, options = {}) {
    if (!this.supported) return () => {};
    this.prune();
    // `edits`: text nodes typed in since the last frame, with their text before.
    const state = { options, pending: false, full: false, edits: new Map(), length: 0, typing: false, resume: 0 };
    state.observer = new MutationObserver((records) => {
      for (const record of records) {
        if (record.type !== "characterData") state.full = true;
        else if (!state.edits.has(record.target)) state.edits.set(record.target, record.oldValue ?? "");
      }
      if (state.length > LONG_TEXT && el.contains(document.activeElement)) this.pauseWhileTyping(el, state);
      this.schedule(el, state);
    });
    state.observer.observe(el, { characterData: true, characterDataOldValue: true, childList: true, subtree: true });
    this.elements.set(el, state);
    for (const source of this.sources) {
      // A short field (a heading, a one-line property): card names only, as chosen in P3.
      if (options.shortField && source.kind !== "name") continue;
      source.editors.set(el, { ranges: [], shown: new Set(), links: Boolean(options.links), ...source.editorState(options) });
    }
    this.scan(el, state);
    return () => this.unwatch(el);
  }

  // Long text being typed in: take its marks (every source's) off screen until
  // the typing stops.
  pauseWhileTyping(el, state) {
    if (!state.typing) {
      state.typing = true;
      for (const source of this.sources) {
        const editor = source.editors.get(el);
        if (!editor) continue;
        for (const range of editor.shown) source.marks.delete(range);
        editor.shown.clear();
      }
    }
    clearTimeout(state.resume);
    state.resume = setTimeout(() => {
      state.typing = false;
      if (this.elements.get(el) === state) this.show(el, state);
    }, TYPING_PAUSE);
  }

  unwatch(el) {
    const state = this.elements.get(el);
    if (!state) return;
    clearTimeout(state.resume);
    state.observer.disconnect();
    for (const source of this.sources) {
      const editor = source.editors.get(el);
      if (editor) this.clear(source, editor);
      source.editors.delete(el);
    }
    this.elements.delete(el);
  }

  // Editors whose element left the page (a closed card, a removed section).
  prune() {
    for (const el of [...this.elements.keys()]) if (!el.isConnected) this.unwatch(el);
  }

  schedule(el, state) {
    if (state.pending) return;
    state.pending = true;
    requestAnimationFrame(() => {
      state.pending = false;
      if (this.elements.get(el) !== state) return;
      if (state.full) {
        this.scan(el, state);
      } else {
        const started = performance.now();
        for (const [node, old] of state.edits) {
          if (!el.contains(node)) continue;
          state.length += node.data.length - old.length;
          for (const source of this.sources) {
            const editor = source.editors.get(el);
            if (editor) this.rescanAround(source, editor, node, old);
          }
        }
        this.show(el, state);
        this.timed(started);
      }
      state.full = false;
      state.edits.clear();
    });
  }

  clear(source, editor) {
    for (const { range } of editor.ranges) {
      source.marks.delete(range);
      source.hovered.delete(range);
    }
    editor.ranges = [];
    editor.shown.clear();
  }

  // The whole editor, from scratch, for every source.
  scan(el, state) {
    const started = performance.now();
    if (!el.isConnected) return;
    state.length = 0;
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) state.length += node.data.length;
    for (const source of this.sources) {
      const editor = source.editors.get(el);
      if (editor) this.scanSource(el, state, source, editor);
    }
    this.show(el, state);
    this.timed(started);
  }

  scanSource(el, state, source, editor) {
    this.clear(source, editor);
    const pattern = source.patternFor(editor);
    if (!pattern || !el.isConnected) return;
    const context = source.scanContext(editor);
    const outside = this.outsideLinks(source, editor);
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (this.skips(source, node)) continue;
      pattern.lastIndex = 0;
      let match;
      while ((match = pattern.exec(node.data))) {
        if (outside && insideLink(node.data, match.index)) continue;
        const mark = source.mark(node, match, context);
        if (mark) editor.ranges.push(mark);  // found in document order
      }
    }
  }

  // One text node changed from `old` to its current text: drop and redo the
  // source's marks that start within reach of the change; the rest were shifted
  // by the browser.
  rescanAround(source, editor, node, old) {
    const pattern = source.patternFor(editor);
    if (!pattern || this.skips(source, node)) return;
    const now = node.data;
    const shortest = Math.min(old.length, now.length);
    let head = 0;
    while (head < shortest && old.charCodeAt(head) === now.charCodeAt(head)) head += 1;
    let tail = 0;
    while (tail < shortest - head && old.charCodeAt(old.length - 1 - tail) === now.charCodeAt(now.length - 1 - tail)) tail += 1;
    // A mark starting earlier than this ends before the change (no match is longer).
    const reach = source.longest + 1;
    let from = Math.max(0, head - reach);
    let to = Math.min(now.length, now.length - tail + reach);
    // In text with links, a bracket or bar typed or deleted can make or end a link
    // anywhere on its line (a block): the whole line is read again.
    if (editor.links && LINK_CHARS.test(old.slice(head, old.length - tail) + now.slice(head, now.length - tail))) {
      from = 0;
      to = now.length;
    }
    editor.ranges = editor.ranges.filter((mark) => {
      const { range } = mark;
      if (range.startContainer !== node) return true;
      if (!range.collapsed && (range.startOffset < from || range.startOffset >= to)) return true;
      source.marks.delete(range);
      source.hovered.delete(range);
      editor.shown.delete(range);
      return false;
    });
    const context = source.scanContext(editor);
    const outside = this.outsideLinks(source, editor);
    pattern.lastIndex = from;
    let match;
    while ((match = pattern.exec(now)) && match.index < to) {
      if (outside && insideLink(now, match.index)) continue;
      const mark = source.mark(node, match, context);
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

  // A marker's words ({right}, {first}) aren't the writer's. Letters in a script span
  // have that span's own mark, and only it reads them; it reads nothing else.
  skips(source, node) {
    const parent = node.parentElement;
    if (!parent) return false;
    if (parent.classList.contains("ms-mk")) return true;
    return parent.classList.contains("ms-script") ? source.kind !== "script" : source.kind === "script";
  }

  // Words and names aren't marked inside a link in text that has them.
  outsideLinks(source, editor) {
    return editor.links && source.kind !== "link";
  }

  // The marks of one source within a screen of the visible area (by binary
  // search, since marks are in document order).
  visible(editor, box) {
    const margin = window.innerHeight;
    const top = -margin;
    const bottom = window.innerHeight + margin;
    if (!box.height || box.bottom < top || box.top > bottom) return [];
    const rect = (i) => editor.ranges[i].range.getBoundingClientRect();
    let lo = 0;
    let hi = editor.ranges.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (rect(mid).bottom < top) lo = mid + 1;
      else hi = mid;
    }
    const start = lo;
    hi = editor.ranges.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (rect(mid).top <= bottom) lo = mid + 1;
      else hi = mid;
    }
    return editor.ranges.slice(start, lo);
  }

  // Register the editor's visible marks, and only those, leaving out marks that
  // lose where a card name and a dictionary word overlap.
  show(el, state) {
    if (state.typing) return;  // paused (long text being typed in); back after the pause
    const box = el.getBoundingClientRect();
    const wanted = this.sources.map((source) => {
      const editor = source.editors.get(el);
      return { source, editor, marks: editor ? this.visible(editor, box) : [] };
    });
    const losers = this.losers(wanted);
    for (const { source, editor, marks } of wanted) {
      if (!editor) continue;
      const ranges = new Set(marks.filter((mark) => !losers.has(mark)).map((mark) => mark.range));
      for (const range of editor.shown) {
        if (ranges.has(range)) continue;
        source.marks.delete(range);
        editor.shown.delete(range);
      }
      for (const range of ranges) {
        if (editor.shown.has(range)) continue;
        editor.shown.add(range);
        if (range !== this.hover?.mark.range) source.marks.add(range);
      }
    }
  }

  // Marks hidden by an overlapping mark of the other kind, among these lists
  // ([{ source, marks }]); compared within each text node.
  losers(lists) {
    const words = lists.filter((l) => l.source.kind === "word" && l.marks.length);
    const names = lists.filter((l) => l.source.kind === "name" && l.marks.length);
    const out = new Set();
    if (!words.length || !names.length) return out;
    const byNode = new Map();
    const add = (mark, kind) => {
      const node = mark.range.startContainer;
      if (!byNode.has(node)) byNode.set(node, { name: [], word: [] });
      byNode.get(node)[kind].push(span(mark, kind));
    };
    for (const list of names) for (const mark of list.marks) add(mark, "name");
    for (const list of words) for (const mark of list.marks) add(mark, "word");
    for (const { name, word } of byNode.values()) {
      if (!name.length || !word.length) continue;
      for (const lost of hiddenByOverlap(name, word)) out.add(lost.mark);
    }
    return out;
  }

  showAll() {
    for (const [el, state] of this.elements) if (el.isConnected) this.show(el, state);
  }

  // The workspace moved its panes (opening, closing, resizing). Moving an element
  // out of the page and back collapses every live range inside it, and the
  // editor's own observer doesn't see that (nothing inside it changed), so an
  // editor whose marks collapsed is scanned again; the rest only re-register what's
  // now visible. Before this, opening a pane beside wiped the dictionary's marks
  // until the next edit.
  refresh() {
    if (this.refreshFrame) return;
    this.refreshFrame = requestAnimationFrame(() => {
      this.refreshFrame = 0;
      this.prune();
      for (const [el, state] of this.elements) {
        const collapsed = this.sources.some((source) => source.editors.get(el)?.ranges.some(({ range }) => range.collapsed));
        if (collapsed) this.scan(el, state);
        else this.show(el, state);
      }
    });
  }

  timed(started) {
    this.lastScanMs = Math.max(performance.now() - started, this.lastScanMs * 0.9);
  }

  // --- finding the mark at a point ---

  // Each source's mark at a point in the page (node + offset).
  candidatesAt(node, offset) {
    const el = node?.nodeType === Node.TEXT_NODE ? node.parentElement : node;
    for (let n = el; n; n = n.parentElement) {
      if (!this.elements.has(n)) continue;
      return this.sources.map((source) => {
        const editor = source.editors.get(n);
        const mark = editor?.ranges.find(({ range }) => range.startContainer === node
          && offset >= range.startOffset && offset <= range.endOffset);
        return mark ? { source, mark, el: n } : null;
      }).filter(Boolean);
    }
    return [];
  }

  // The marks of the other kind that overlap this one, in its text node.
  rivals(hit) {
    const node = hit.mark.range.startContainer;
    const mine = span(hit.mark, hit.source.kind);
    const out = [];
    for (const source of this.sources) {
      if (source.kind === hit.source.kind) continue;
      for (const mark of source.editors.get(hit.el)?.ranges || []) {
        if (mark.range.startContainer !== node) continue;
        const theirs = span(mark, source.kind);
        if (theirs.start < mine.end && mine.start < theirs.end) out.push({ source, mark, el: hit.el, span: theirs });
      }
    }
    return out;
  }

  // The mark that shows at a point: candidates that lose to an overlapping mark
  // of the other kind don't count.
  markAt(node, offset) {
    for (const hit of this.candidatesAt(node, offset)) {
      const mine = span(hit.mark, hit.source.kind);
      if (!this.rivals(hit).some((rival) => beats(rival.span, mine))) return hit;
    }
    return null;
  }

  // What a shown mark hides (a card name hiding dictionary words), for its tooltip.
  hiddenBy(hit) {
    const mine = span(hit.mark, hit.source.kind);
    return this.rivals(hit).filter((rival) => beats(mine, rival.span));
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
    // A new press (the second of a double click, or the start of a drag) cancels a
    // plain click's open that's still waiting. Never prevented.
    document.addEventListener("pointerdown", (event) => {
      this.cancelOpen();
      this.press = event.button === 0 ? { x: event.clientX, y: event.clientY } : null;
    }, { capture: true, passive: true });
    document.addEventListener("click", (event) => this.onClick(event), true);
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

  // The shown mark under the pointer, if the pointer is on the word itself.
  hitAt(x, y) {
    const position = document.caretPositionFromPoint?.(x, y);
    const node = position?.offsetNode;
    const hit = node ? this.markAt(node, position.offset) : null;
    // The caret position is the nearest one, even past the end of a line: the
    // pointer must be on the word itself.
    const over = hit && [...hit.mark.range.getClientRects()].some((r) => x >= r.left && x <= r.right && y >= r.top && y <= r.bottom);
    return over ? hit : null;
  }

  // Ctrl/Cmd+click on a mark that opens something (a card name) opens it beside.
  // A plain single click opens it in place, once OPEN_DELAY has passed with no
  // second click, when its source says so (clickOpens).
  onClick(event) {
    if (event.button !== 0) return;
    const press = this.press;
    this.press = null;
    if (event.ctrlKey || event.metaKey) {
      const hit = this.hitAt(event.clientX, event.clientY);
      if (!hit?.source.open) return;
      event.preventDefault();
      this.hide();
      hit.source.open(hit.mark, { beside: true, x: event.clientX, y: event.clientY });
      return;
    }
    if (event.altKey || event.shiftKey || event.detail !== 1 || !press) return;
    if (Math.hypot(event.clientX - press.x, event.clientY - press.y) >= CLICK_SLOP) return;  // a drag
    if (!window.getSelection()?.isCollapsed) return;  // something was selected
    const hit = this.hitAt(event.clientX, event.clientY);
    if (!hit?.source.open || !this.clickOpensAt(hit)) return;
    const x = event.clientX;
    const y = event.clientY;
    this.pending = setTimeout(() => {
      this.pending = 0;
      if (!hit.mark.range.startContainer.isConnected || !window.getSelection()?.isCollapsed) return;
      this.hide();
      hit.source.open(hit.mark, { beside: false, x, y });
    }, OPEN_DELAY);
  }

  // In a short field a plain click edits: there's little else in it to click on.
  clickOpensAt(hit) {
    return hit.source.clickOpens && !this.elements.get(hit.el)?.options.shortField;
  }

  cancelOpen() {
    clearTimeout(this.pending);
    this.pending = 0;
  }

  // The hand pointer over a mark that opens with a click; the text cursor elsewhere.
  setHand(el) {
    if (el === this.handOver) return;
    this.handOver?.classList.remove("is-on-link-mark");
    this.handOver = el;
    el?.classList.add("is-on-link-mark");
  }

  hoverAt(x, y) {
    const hit = this.hitAt(x, y);
    this.setHand(hit?.source.open && this.clickOpensAt(hit) ? hit.el : null);
    if (hit?.mark.range === this.hover?.mark.range) return;
    this.setHover(hit);
    clearTimeout(this.hoverTimer);
    if (this.tipSource === "pointer") this.hide();
    if (hit) this.hoverTimer = setTimeout(() => this.tooltip(hit, "pointer"), HOVER_DELAY);
  }

  // The hovered mark moves from its source's marks to its brighter ones (one
  // underline, never two on top of each other).
  setHover(hit) {
    if (this.hover) {
      const { source, mark } = this.hover;
      source.hovered.delete(mark.range);
      for (const editor of source.editors.values()) if (editor.shown.has(mark.range)) source.marks.add(mark.range);
    }
    this.hover = hit;
    if (hit) {
      hit.source.marks.delete(hit.mark.range);
      hit.source.hovered.add(hit.mark.range);
    }
  }

  onKey(event) {
    // A key pressed while a click's open waits: the user is typing there instead.
    if (this.pending && !["Control", "Meta", "Shift", "Alt"].includes(event.key)) this.cancelOpen();
    if (event.key === "Escape" && this.tip && !this.tip.hidden) {
      this.hide();  // the key still does whatever else it does
      return;
    }
    const modifiers = !event.altKey && !event.shiftKey;
    const tooltipKey = event.key === TOOLTIP_SHORTCUT.key && event.ctrlKey === TOOLTIP_SHORTCUT.ctrlKey && !event.metaKey && modifiers;
    const openKey = event.key === OPEN_SHORTCUT.key && (event.ctrlKey || event.metaKey) && modifiers;
    if (!tooltipKey && !openKey) return;
    const selection = window.getSelection();
    const hit = selection?.rangeCount ? this.markAt(selection.focusNode, selection.focusOffset) : null;
    if (!hit) return;  // anywhere else the key is left alone
    if (openKey) {
      if (!hit.source.open) return;  // only marks that open something take it
      event.preventDefault();
      this.hide();
      const rect = hit.mark.range.getBoundingClientRect();
      hit.source.open(hit.mark, { beside: true, x: rect.left, y: rect.bottom, keyboard: true });
      return;
    }
    event.preventDefault();
    this.tooltip(hit, "keyboard");
    announce(hit.source.spoken(hit.mark, this.hiddenBy(hit)));
  }

  buildTooltip() {
    if (this.tip) return;
    this.tip = h("div", { class: "lx-tip", role: "tooltip", id: "lexicon-tooltip", hidden: true });
    document.body.append(this.tip);
  }

  tooltip(hit, source) {
    this.showTip(hit.source.render(hit.mark, this.hiddenBy(hit)), hit.mark.range.getBoundingClientRect(), source);
    this.tipFor = hit;
  }

  // Show tooltip contents beside a rectangle: above it, or below when there's no
  // room; inside the window sideways.
  showTip(contents, rect, source = "") {
    this.buildTooltip();
    this.tip.replaceChildren(...contents);
    this.tip.hidden = false;
    this.tipSource = source;
    const width = this.tip.offsetWidth;
    const height = this.tip.offsetHeight;
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
    const top = rect.top - height - 8 >= 8 ? rect.top - height - 8 : rect.bottom + 8;
    this.tip.style.setProperty("left", `${left}px`);
    this.tip.style.setProperty("top", `${top}px`);
  }

  hide() {
    clearTimeout(this.hoverTimer);
    if (this.tip && !this.tip.hidden) this.tip.hidden = true;
    this.tipSource = "";
    this.tipFor = null;
  }
}

export const engine = new MarkEngine();
