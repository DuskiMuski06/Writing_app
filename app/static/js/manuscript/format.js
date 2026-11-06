// A chapter's formatting markers (expression, §18): what the text says, for Writing
// mode (text.js), Reading mode (reading.js) and the buttons (formatbar.js). The same
// rules as app/manuscript_format.py, checked against it by
// tests/test_manuscript_format.py on one table of cases (run under Node). Pure: no
// DOM, so it runs in Node too. Nothing here changes the text unless asked to by
// toggleText, and that only adds or removes markers.
//
// Inline markers never cross a line. They follow the printable page's rules, in its
// order, each stage seeing what earlier ones made as a single object:
//   **bold**       no rule about what's outside; may hold a *pair* of italic stars
//   *italic*       opens before a non-space; no letter, digit, _ or * outside
//   _italic_       the same, with _
//   ++underline++  hugs its text on both sides; no letter, digit, _ or + outside
// A [[link]] is one object, so markers inside it are never formatting.
//
// Line markers and passages (P2). A line may start {center}, {right}, {justify},
// {first}, {indent} or {indent 2} (levels 1 to 4), several in one: {justify first}.
// Passages are ::: center ... ::: with the same words. They don't nest: a fence inside
// a passage is plain text, and so is one that's never closed. Left is no marker.
//
// Blocks (P3). A fence may also hold one of verse, epigraph or document. In a verse every
// line stands as typed (a line starting "- " is just that line), though a line marker, a
// scene break or a page break on a line of its own still works. In an epigraph, the last
// line with text on it is the attribution, if it starts "-- " or "— " and quote comes
// before it. {pagebreak} on a line of its own is a page break, in print only.
//
// Script spans (P4). {{script:<language id>|letters}} on one line: one object, like a
// link, with nothing inside it formatted. The letters can't hold { } | [ or ]. A span
// that stops being valid (a "}" typed into it, its last letter deleted) is plain text.
import { LINK_SOURCE } from "./links.js";

const OBJECT = "￼";  // stands for an object in the text a stage's pattern reads
const W = "[\\p{L}\\p{N}_]";
const STAGES = [
  { kind: "b", size: 2, pattern: /\*\*((?:[^*\n]|\*[^*\s][^*\n]*\*)+?)\*\*/gu },
  { kind: "i", size: 1, pattern: new RegExp(`(?<!${W}|\\*)\\*[^*\\s][^*\\n]*\\*(?!${W}|\\*)`, "gu") },
  { kind: "i", size: 1, pattern: new RegExp(`(?<!${W})_[^_\\s][^_\\n]*_(?!${W})`, "gu") },
  { kind: "u", size: 2, pattern: new RegExp(`(?<!${W}|\\+)\\+\\+[^+\\s](?:[^+\\n]*[^+\\s])?\\+\\+(?!${W}|\\+)`, "gu") },
];
const MAY_HAVE_MARKER = /[*_+]|\{\{script:/;
export const SCRIPT_SOURCE = "\\{\\{script:([^{}|\\s]+)\\|([^{}|\\[\\]\\n]+)\\}\\}";
const SCRIPT_OPEN = "{{script:";

function atomsOf(line) {
  const atoms = [];
  let last = 0;
  // Whichever starts first holds the other: a link's shown text may look like a span.
  for (const match of line.matchAll(new RegExp(`${LINK_SOURCE}|${SCRIPT_SOURCE}`, "g"))) {
    for (let i = last; i < match.index; i += 1) atoms.push(line[i]);
    atoms.push(match[2] ? { k: "script", language: match[2], letters: match[3] } : { k: "link", raw: match[0] });
    last = match.index + match[0].length;
  }
  for (let i = last; i < line.length; i += 1) atoms.push(line[i]);
  return atoms;
}

function merged(atoms) {
  const out = [];
  let text = "";
  for (const atom of atoms) {
    if (typeof atom === "string") {
      text += atom;
    } else {
      if (text) out.push(text);
      text = "";
      out.push(atom);
    }
  }
  if (text) out.push(text);
  return out;
}

function parse(atoms, stage) {
  if (stage >= STAGES.length) return merged(atoms);
  const { kind, size, pattern } = STAGES[stage];
  const view = atoms.map((atom) => (typeof atom === "string" ? atom : OBJECT)).join("");
  const out = [];
  let last = 0;
  for (const match of view.matchAll(pattern)) {
    const end = match.index + match[0].length;
    for (let i = last; i < match.index; i += 1) out.push(atoms[i]);
    out.push({
      k: kind, open: match[0].slice(0, size), close: match[0].slice(-size),
      kids: parse(atoms.slice(match.index + size, end - size), stage + 1),
    });
    last = end;
  }
  for (let i = last; i < atoms.length; i += 1) out.push(atoms[i]);
  return parse(out, stage + 1);
}

/** A line's inline formatting: strings, { k: "link", raw }, { k: "script", language, letters } and { k: "b"|"i"|"u", open, close, kids }. */
export function parseInline(line) {
  const text = String(line ?? "");
  return text && (MAY_HAVE_MARKER.test(text) || text.includes("[[")) ? parse(atomsOf(text), 0) : text ? [text] : [];
}

// Whether a line needs more than its text to be shown: inline markers, a line marker or a fence.
export const mayHaveMarker = (line) => MAY_HAVE_MARKER.test(line) || /^\s*(?:\{|:::|-{3})/.test(line);

// --- blocks: what Reading mode and print draw ---

const SPACE = "\\t\\n\\v\\f\\r \\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff";
const SP = `[${SPACE}]`;
const BREAK = new RegExp(`^${SP}*(-{3,}|\\*{3,})${SP}*$`);
const HEADING = new RegExp(`^(#{1,6})${SP}+(.*)$`);
const BULLET = new RegExp(`^${SP}*[-*]${SP}+(.*)$`);
const NUMBERED = new RegExp(`^${SP}*[0-9]+[.)]${SP}+(.*)$`);
const QUOTE_START = new RegExp(`^>${SP}*`);
const NOT_BLANK = new RegExp(`[^${SPACE}]`);

// --- line markers and passages ---

const WORD = "(?:center|right|justify|first|indent(?: [1-4])?)";
const MARKER = new RegExp(`^\\{(${WORD}(?: ${WORD})*)\\}(?:${SP}|$)`);
const BLOCK_WORD = "(?:verse|epigraph|document)";
const FENCE_SHAPE = new RegExp(`^${SP}*:::((?:${SP}+(?:${WORD}|${BLOCK_WORD}))*)${SP}*$`);
const fenceWords = (line) => {
  if (!/^\s*:::/.test(line)) return null;
  const match = FENCE_SHAPE.exec(line);
  return match && (match[1].match(/verse|epigraph|document/g) || []).length <= 1 ? match[1] : null;
};
const FENCE = { test: (line) => fenceWords(line) !== null };
const FENCE_OPEN = { exec: (line) => { const words = fenceWords(line); return words ? [line, words] : null; } };
const FENCE_CLOSE = new RegExp(`^${SP}*:::${SP}*$`);
export const MAX_INDENT = 4;

function layoutOf(words) {
  const layout = {};
  for (const [word, level] of words.matchAll(/center|right|justify|first|verse|epigraph|document|indent(?: ([1-4]))?/g)) {
    if (word === "first") layout.first = true;
    else if (word.startsWith("indent")) layout.indent = Number(level || 1);
    else if (word === "verse" || word === "epigraph" || word === "document") layout.block = word;
    else layout.align = word;
  }
  return layout;
}

function parseMarker(line) {
  const match = MARKER.exec(line);
  return match ? { length: match[0].length, layout: layoutOf(match[1]) } : null;
}

function layoutWords(layout) {
  return [layout.block, layout.align, layout.first ? "first" : "", layout.indent ? (layout.indent === 1 ? "indent" : `indent ${layout.indent}`) : ""].filter(Boolean).join(" ");
}

/** The passages in these lines, with both their fences: [{ open, close, layout }]. */
export function passages(lines) {
  const out = [];
  for (let i = 0; i < lines.length; i += 1) {
    const open = FENCE_OPEN.exec(lines[i]);
    if (!open) continue;
    let close = i + 1;
    while (close < lines.length && !FENCE_CLOSE.test(lines[close])) close += 1;
    if (close >= lines.length) continue;  // never closed: plain text, and so are later openings
    out.push({ open: i, close, layout: layoutOf(open[1]) });
    i = close;
  }
  return out;
}

const ATTRIBUTION = new RegExp(`^(?:--|—)${SP}+(.*)$`);

/** An epigraph's attribution line, or -1: the last line with text, if it starts "-- " or "— " and quote comes before it. */
export function attributionLine(lines, passage) {
  let last = passage.close - 1;
  while (last > passage.open && !NOT_BLANK.test(lines[last])) last -= 1;
  let first = passage.open + 1;
  while (first < last && !NOT_BLANK.test(lines[first])) first += 1;
  return first < last && ATTRIBUTION.test(lines[last]) ? last : -1;
}

function verseLines(lines, passage) {
  const out = [];
  for (let i = passage.open + 1; i < passage.close; i += 1) {
    const whole = lines[i].replace(/\r/g, "");
    const marker = parseMarker(whole);
    const line = marker ? whole.slice(marker.length) : whole;
    if (PAGE_BREAK.test(line)) out.push({ k: "pagebreak" });
    else if (BREAK.test(line)) out.push({ k: "break" });
    else out.push({ kids: parseInline(line), ...(marker ? { layout: marker.layout } : {}) });
  }
  return out;
}

function passageBlock(lines, passage) {
  const { layout, open, close } = passage;
  if (layout.block === "verse") return { k: "passage", layout, lines: verseLines(lines, passage) };
  const by = layout.block === "epigraph" ? attributionLine(lines, passage) : -1;
  if (by < 0) return { k: "passage", layout, blocks: blocksIn(lines, open + 1, close, null) };
  return { k: "passage", layout, blocks: blocksIn(lines, open + 1, by, null), by: parseInline(ATTRIBUTION.exec(lines[by].replace(/\r/g, ""))[1]) };
}

/** The block that gets a drop cap: the first paragraph, inside a layout passage or not; never in verse, an epigraph or a document. */
export function firstParagraph(blocks) {
  for (const block of blocks) {
    if (block.k === "p") return block;
    if (block.k === "passage" && !block.layout.block) {
      const found = firstParagraph(block.blocks);
      if (found) return found;
    }
  }
  return null;
}

function blocksIn(lines, from, to, opening) {
  const out = [];
  let list = null;
  for (let i = from; i < to; i += 1) {
    const passage = opening?.get(i);
    if (passage) {
      list = null;
      out.push(passageBlock(lines, passage));
      i = passage.close;
      continue;
    }
    const whole = lines[i].replace(/\r/g, "");
    const marker = parseMarker(whole);
    const line = marker ? whole.slice(marker.length) : whole;
    const own = marker ? { layout: marker.layout } : {};
    if (PAGE_BREAK.test(line)) {
      list = null;
      out.push({ k: "pagebreak" });
      continue;
    }
    if (BREAK.test(line)) {
      list = null;
      out.push({ k: "break" });
      continue;
    }
    const bullet = BULLET.exec(line);
    const numbered = bullet ? null : NUMBERED.exec(line);
    const heading = HEADING.exec(line);
    if (bullet || numbered) {
      const ordered = Boolean(numbered);
      if (!list || list.ordered !== ordered) {
        list = { k: "list", ordered, items: [] };
        out.push(list);
      }
      list.items.push({ kids: parseInline((bullet || numbered)[1]), ...own });
      continue;
    }
    list = null;
    if (heading) out.push({ k: "h", level: heading[1].length, kids: parseInline(heading[2]), ...own });
    else if (line.startsWith(">")) out.push({ k: "quote", kids: parseInline(line.replace(QUOTE_START, "")), ...own });
    else if (NOT_BLANK.test(line)) out.push({ k: "p", kids: parseInline(line), ...own });
  }
  return out;
}

/** The text as blocks: { k: "p"|"quote", kids, layout? }, { k: "h", level, kids, layout? },
 *  { k: "list", ordered, items: [{ kids, layout? }] }, { k: "break" }, { k: "pagebreak" },
 *  { k: "passage", layout, blocks, by? } and, for a verse, { k: "passage", layout, lines }. */
export function parseBlocks(text) {
  const lines = String(text ?? "").split("\n");
  return blocksIn(lines, 0, lines.length, new Map(passages(lines).map((passage) => [passage.open, passage])));
}

// --- the word count ---

// What's only markup on a line. A fence-shaped line never counts, closed or not, so the
// total doesn't jump while a passage is being typed.
const LINE_MARKER = new RegExp(`^\\{${WORD}(?: ${WORD})*\\}(?=${SP}|$)`);
const PAGE_BREAK = new RegExp(`^${SP}*\\{pagebreak\\}${SP}*$`);
const LIST_TOKEN = /^(?:[-*]|[0-9]+[.)])$/;
const ONLY_MARKER = /^(?:\*{2,}|\+{2,})$/;
const WORDS = new RegExp(`[^${SPACE}]+`, "g");

/** Words: runs of non-space characters, as the server counts them, leaving out what is only markup. */
export function countWords(text) {
  let total = 0;
  const lines = String(text || "").split("\n");
  // An attribution's leading dash is markup too, though only there.
  if (String(text || "").includes("epigraph")) {
    for (const passage of passages(lines)) if (passage.layout.block === "epigraph" && attributionLine(lines, passage) >= 0) total -= 1;
  }
  for (const line of lines) {
    if (BREAK.test(line) || FENCE.test(line) || PAGE_BREAK.test(line)) continue;
    const tokens = line.replace(LINE_MARKER, "").match(WORDS);
    if (!tokens) continue;
    let count = tokens.filter((token) => !ONLY_MARKER.test(token)).length;
    const first = tokens[0];
    if ((/^#{1,6}$/.test(first) && tokens.length > 1) || first === ">" || (LIST_TOKEN.test(first) && tokens.length > 1 && !ONLY_MARKER.test(first))) count -= 1;
    total += Math.max(0, count);
  }
  return Math.max(0, total);
}

// --- where runs are, and what the buttons do ---

const MARKERS = { b: "**", i: "*", u: "++" };

const scriptOpen = (node) => `${SCRIPT_OPEN}${node.language}|`;

function layout(line) {
  const runs = [];
  const links = [];
  const spans = [];
  const walk = (nodes, start) => {
    let at = start;
    for (const node of nodes) {
      if (typeof node === "string") {
        at += node.length;
      } else if (node.k === "link") {
        links.push([at, at + node.raw.length]);
        at += node.raw.length;
      } else if (node.k === "script") {
        const innerStart = at + scriptOpen(node).length;
        const end = innerStart + node.letters.length + 2;
        spans.push({ start: at, innerStart, innerEnd: end - 2, end, language: node.language });
        links.push([at, end]);  // to everything else, a span is one object, as a link is
        at = end;
      } else {
        const innerStart = at + node.open.length;
        const innerEnd = walk(node.kids, innerStart);
        const end = innerEnd + node.close.length;
        runs.push({ kind: node.k, start: at, innerStart, innerEnd, end, open: node.open, close: node.close });
        at = end;
      }
    }
    return at;
  };
  walk(parseInline(line), 0);
  return { runs, links, spans };
}

const IS_SPACE = new RegExp(SP);
const IS_WORD = new RegExp(W, "u");
const PREFIX = new RegExp(`^(?:\\{${WORD}(?: ${WORD})*\\}(?:${SP}|$))?(?:#{1,6}${SP}+|>${SP}*|${SP}*[-*]${SP}+|${SP}*[0-9]+[.)]${SP}+)?`);
const isSpace = (ch) => IS_SPACE.test(ch);
// A letter, digit or the marks inside a word. Spanish words come through whole.
const inWord = (line, at) => at >= 0 && at < line.length && (IS_WORD.test(line[at]) || /[\p{M}]/u.test(line[at]));

function emptyPair(line, at, kind) {
  const marker = MARKERS[kind];
  return line.slice(at - marker.length, at) === marker && line.slice(at, at + marker.length) === marker;
}

// The part of [from, to] that isn't the line's prefix or edge spaces, or null.
function trimmed(line, from, to) {
  let a = Math.max(from, (PREFIX.exec(line)?.[0] || "").length);
  let b = to;
  while (a < b && isSpace(line[a])) a += 1;
  while (b > a && isSpace(line[b - 1])) b -= 1;
  return a < b ? [a, b] : null;
}

function runAt(runs, kind, from, to) {
  // A caret counts inside the markers; a selection may take in the markers themselves.
  return runs.find((run) => run.kind === kind && (from === to ? run.innerStart <= from && to <= run.innerEnd : run.start <= from && to <= run.end));
}

// A scene break or a fence holds nothing to format.
const notText = (line) => BREAK.test(line) || FENCE.test(line) || PAGE_BREAK.test(line);

// Whether this much of a line has this formatting. A caret counts by the run it's in.
function lineFormatted(line, from, to, kind) {
  if (notText(line)) return false;
  const { runs } = layout(line);
  if (from === to) return Boolean(runAt(runs, kind, from, to)) || emptyPair(line, from, kind);
  const part = trimmed(line, from, to);
  return part ? Boolean(runAt(runs, kind, part[0], part[1])) : false;
}

function applyEdits(line, edits) {
  const sorted = [...edits].sort((a, b) => a.at - b.at || a.order - b.order);
  let out = "";
  let last = 0;
  for (const edit of sorted) {
    out += line.slice(last, edit.at) + (edit.insert || "");
    last = Math.max(last, edit.at + (edit.remove || 0));
  }
  return out + line.slice(last);
}

// Where an offset lands after the edits; an insertion exactly there counts when `after`.
function mapped(edits, offset, after) {
  let shift = 0;
  let at = offset;
  for (const edit of edits) {
    const removed = edit.remove || 0;
    if (removed && edit.at < offset && offset < edit.at + removed) at = Math.min(at, edit.at);
    if (edit.at + removed < offset || (edit.at + removed === offset && (removed || after))) shift += (edit.insert || "").length - removed;
  }
  return at + shift;
}

function removeRun(run) {
  return [{ at: run.start, remove: run.open.length, order: 0 }, { at: run.innerEnd, remove: run.close.length, order: 0 }];
}

// [from, to] grown over every run and link it only partly covers, so markers stay paired and in order.
function grown(line, from, to, { runs, links }) {
  let a = from;
  let b = to;
  for (let again = true; again;) {
    again = false;
    for (const [start, end] of links) {
      if (start < b && a < end && (a > start || b < end)) {
        a = Math.min(a, start);
        b = Math.max(b, end);
        again = true;
      }
    }
    for (const run of runs) {
      if (run.start < b && a < run.end && !(run.innerStart <= a && b <= run.innerEnd) && (a > run.start || b < run.end)) {
        a = Math.min(a, run.start);
        b = Math.max(b, run.end);
        again = true;
      }
    }
  }
  return [a, b];
}

function addEdits(line, from, to, kind) {
  const info = layout(line);
  let [a, b] = grown(line, from, to, info);
  // Italic and underline can't open or close inside a word (the rule above): the whole word.
  if (kind !== "b") {
    while (a > 0 && inWord(line, a - 1) && !info.runs.some((run) => run.end === a)) a -= 1;
    while (b < line.length && inWord(line, b) && !info.runs.some((run) => run.start === b)) b += 1;
    [a, b] = grown(line, a, b, info);
  }
  const marker = MARKERS[kind];
  const edits = [];
  for (const run of info.runs) {
    if (run.kind === kind && a <= run.start && run.end <= b) edits.push(...removeRun(run));
  }
  edits.push({ at: a, insert: marker, order: 1 }, { at: b, insert: marker, order: -1 });
  return edits;
}

function toggleLine(line, from, to, kind, adding) {
  if (notText(line)) return { line, edits: [] };
  const info = layout(line);
  if (from === to && from < (PREFIX.exec(line)?.[0] || "").length) {
    // A caret inside a line marker: as if just after it. Never markers inside a marker.
    const after = PREFIX.exec(line)[0].length;
    const done = toggleLine(line, after, after, kind, adding);
    return { ...done, caret: done.caret ?? mapped(done.edits, after, false) };
  }
  if (from === to) {
    const inRun = runAt(info.runs, kind, from, to);
    if (inRun) return { line: applyEdits(line, removeRun(inRun)), edits: removeRun(inRun) };
    const marker = MARKERS[kind];
    if (emptyPair(line, from, kind)) {
      const edits = [{ at: from - marker.length, remove: marker.length * 2, order: 0 }];
      return { line: applyEdits(line, edits), edits, caret: from - marker.length };
    }
    if (inWord(line, from - 1) && inWord(line, from) && !info.links.some(([s, e]) => s < from && from < e)) {
      let a = from;
      let b = from;
      while (inWord(line, a - 1)) a -= 1;
      while (inWord(line, b)) b += 1;
      const edits = addEdits(line, a, b, kind);
      return { line: applyEdits(line, edits), edits };
    }
    const link = info.links.find(([s, e]) => s < from && from < e);
    if (link) {
      const edits = addEdits(line, link[0], link[1], kind);
      return { line: applyEdits(line, edits), edits };
    }
    const edits = [{ at: from, insert: marker + marker, order: 0 }];
    return { line: applyEdits(line, edits), edits, caret: from + marker.length };
  }
  const part = trimmed(line, from, to);
  if (!part) return { line, edits: [] };
  const edits = adding ? addEdits(line, part[0], part[1], kind) : removeRun(runAt(info.runs, kind, part[0], part[1]));
  return { line: applyEdits(line, edits), edits };
}

function spanOf(text, from, to) {
  const lines = text.split("\n");
  const out = [];
  let start = 0;
  lines.forEach((line, index) => {
    const end = start + line.length;
    if (end >= from && start <= to && (from === to || (end > from && start < to) || (line === "" && from < start && start < to))) {
      out.push({ index, line, start, from: Math.max(from, start) - start, to: Math.min(to, end) - start });
    }
    start = end + 1;
  });
  return { lines, parts: out };
}

/** Whether the caret or selection has this formatting: every selected line with text has it. */
export function isFormatted(text, from, to, kind) {
  const parts = spanOf(text, from, to).parts.filter((part) => from === to || (!notText(part.line) && trimmed(part.line, part.from, part.to)));
  return parts.length > 0 && parts.every((part) => lineFormatted(part.line, part.from, part.to, kind));
}

/**
 * Bold, italic or underline on the caret or selection, or off when it already has it.
 * Only markers change. Returns the lines first..last as they should be, and the
 * selection (offsets in the whole text) on the same letters: { first, last, lines, from, to },
 * or null when there's nothing to do.
 */
export function toggleText(text, from, to, kind) {
  const { parts } = spanOf(text, from, to);
  const working = from === to ? parts : parts.filter((part) => !notText(part.line) && trimmed(part.line, part.from, part.to));
  if (!working.length) return null;
  const adding = !working.every((part) => lineFormatted(part.line, part.from, part.to, kind));
  const changed = working.map((part) => ({ ...part, ...toggleLine(part.line, part.from, part.to, kind, adding) }));
  const first = changed[0];
  const last = changed[changed.length - 1];
  if (changed.every((part) => !part.edits.length)) return null;
  const all = text.split("\n");
  const lines = [];
  for (let i = first.index; i <= last.index; i += 1) lines.push(all[i]);
  for (const part of changed) lines[part.index - first.index] = part.line;
  const before = first.start;
  const toLine = last.index - first.index;
  const lengthBeforeLast = lines.slice(0, toLine).reduce((n, line) => n + line.length + 1, 0);
  if (from === to) {
    const caret = first.caret ?? mapped(first.edits, first.from, false);
    return { first: first.index, last: last.index, lines, from: before + caret, to: before + caret };
  }
  return {
    first: first.index, last: last.index, lines,
    from: before + mapped(first.edits, first.from, true),
    to: before + lengthBeforeLast + mapped(last.edits, last.to, false),
  };
}

// --- script spans ---

const NOT_LETTERS = /[{}|[\]]/;

// What this action does to one line: { edits } or { refused: "why, in words" }.
function scriptLine(line, from, to, language) {
  if (notText(line)) return { edits: [] };
  const { runs, links, spans } = layout(line);
  const prefix = (PREFIX.exec(line)?.[0] || "").length;
  const removeSpan = (span) => [{ at: span.start, remove: span.innerStart - span.start, order: 0 }, { at: span.innerEnd, remove: 2, order: 0 }];
  const changeSpan = (span) => (span.language === language ? []
    : [{ at: span.start + SCRIPT_OPEN.length, remove: span.language.length, insert: language, order: 0 }]);
  if (from === to) {
    const inside = spans.find((span) => span.start < from && from < span.end);
    if (inside) return { edits: language ? changeSpan(inside) : removeSpan(inside) };
    if (!language) return { edits: [] };
    if (from < prefix || links.some(([start, end]) => start < from && from < end)) return { refused: "Select the letters to write in a script." };
    let a = from;
    let b = from;
    while (inWord(line, a - 1)) a -= 1;
    while (inWord(line, b)) b += 1;
    if (a === b) return { refused: "Select the letters to write in a script." };
    return { edits: [{ at: a, insert: `${SCRIPT_OPEN}${language}|`, order: 1 }, { at: b, insert: "}}", order: -1 }] };
  }
  const part = trimmed(line, from, to);
  if (!part) return { edits: [] };
  const [a, b] = part;
  if (!language) return { edits: spans.filter((span) => span.start < b && a < span.end).flatMap(removeSpan) };
  const within = spans.find((span) => span.start <= a && b <= span.end);
  if (within) return { edits: changeSpan(within) };
  if (links.some(([start, end]) => start < b && a < end)) return { refused: "A script can't go across a link or another script. Select only the letters." };
  if (runs.some((run) => (run.start < b && a < run.innerStart) || (run.innerEnd < b && a < run.end))) {
    return { refused: "A script can't hold formatting. Select only the letters; formatting can go round it." };
  }
  if (NOT_LETTERS.test(line.slice(a, b))) return { refused: "A script can't hold { } | [ or ]. Select only the letters." };
  return { edits: [{ at: a, insert: `${SCRIPT_OPEN}${language}|`, order: 1 }, { at: b, insert: "}}", order: -1 }] };
}

/**
 * Write the caret's word or the selection in this language's script (`language` is its id),
 * change the language of a span, or with `language` null take spans off. Only markers
 * change. { first, last, lines, from, to } with the selection on the same letters,
 * { refused } with why, or null when there's nothing to do. Several lines: each on its own.
 */
export function scriptChange(text, from, to, language) {
  const { parts } = spanOf(text, from, to);
  const working = from === to ? parts : parts.filter((part) => !notText(part.line) && trimmed(part.line, part.from, part.to));
  if (!working.length) return null;
  const done = working.map((part) => ({ ...part, ...scriptLine(part.line, part.from, part.to, language) }));
  const refused = done.find((part) => part.refused);
  if (refused) return { refused: refused.refused };
  if (done.every((part) => !part.edits.length)) return null;
  const first = done[0];
  const last = done[done.length - 1];
  const all = text.split("\n");
  const lines = all.slice(first.index, last.index + 1);
  for (const part of done) lines[part.index - first.index] = applyEdits(part.line, part.edits);
  const before = first.start;
  const toLast = lines.slice(0, last.index - first.index).reduce((n, line) => n + line.length + 1, 0);
  if (from === to) {
    // A caret is never past the closing marker: it stays on its letter.
    const caret = before + mapped(first.edits.filter((edit) => edit.insert !== "}}"), first.from, true);
    return { first: first.index, last: last.index, lines, from: caret, to: caret };
  }
  const oldEnd = last.start + last.line.length;
  const grew = lines.join("\n").length - (oldEnd - first.start);
  return {
    first: first.index, last: last.index, lines,
    // A selection reaching past the lines it changes (over a fence) keeps its ends.
    from: from < first.start ? from : before + mapped(first.edits, first.from, true),
    to: to > oldEnd ? to + grew : before + toLast + mapped(last.edits, last.to, false),
  };
}

/** The language of the span the caret or selection is in, or "" (for the menu's check mark). */
export function scriptAt(text, from, to) {
  const { parts } = spanOf(text, from, to);
  const used = new Set(parts.filter((part) => from === to || trimmed(part.line, part.from, part.to)).map((part) => {
    const span = layout(part.line).spans.find((s) => (from === to ? s.start < part.from && part.from < s.end : s.start <= part.from && part.to <= s.end));
    return span?.language || "";
  }));
  return used.size === 1 ? [...used][0] : "";
}

// --- how a line is shown ---

/** A line as Writing mode shows it: a fence or a line marker faded (k: "mk"), the rest as parseInline. */
export function lineShape(line) {
  if (FENCE.test(line) || BREAK.test(line) || PAGE_BREAK.test(line)) return [{ k: "mk", text: line }];
  const marker = parseMarker(line);
  if (!marker) return parseInline(line);
  return [{ k: "mk", text: line.slice(0, marker.length) }, ...parseInline(line.slice(marker.length))];
}

export const isFence = (line) => FENCE.test(line);

/** What each line should look like: null, { fence: true }, or { align, first, indent, own }, passages and own markers together. */
export function lineLayouts(lines) {
  const out = new Array(lines.length).fill(null);
  for (const passage of passages(lines)) {
    const { open, close, layout } = passage;
    const by = layout.block === "epigraph" ? attributionLine(lines, passage) : -1;
    for (let i = open + 1; i < close; i += 1) out[i] = i === by ? { ...layout, by: true } : layout;
  }
  lines.forEach((line, i) => {
    if (FENCE.test(line)) {
      out[i] = { fence: true };
      return;
    }
    const marker = line[0] === "{" ? parseMarker(line) : null;
    if (!marker) return;
    const base = out[i] || {};
    const indent = (base.indent || 0) + (marker.layout.indent || 0);
    out[i] = { align: marker.layout.align || base.align, first: marker.layout.first || base.first, indent: indent || undefined, own: true, block: base.block, by: base.by };
  });
  return out;
}

/** Where line markers and fences are: [from, to] in the text. They aren't the writer's words. */
export function layoutRanges(text) {
  const out = [];
  let start = 0;
  for (const line of String(text ?? "").split("\n")) {
    if (FENCE.test(line) || PAGE_BREAK.test(line)) out.push([start, start + line.length]);
    else {
      const match = line[0] === "{" ? LINE_MARKER.exec(line) : null;
      if (match) out.push([start, start + match[0].length]);
      if (line.includes(SCRIPT_OPEN)) {
        for (const span of line.matchAll(new RegExp(SCRIPT_SOURCE, "g"))) {
          const end = span.index + span[0].length;
          out.push([start + span.index, start + end - span[2].length - 2], [start + end - 2, start + end]);
        }
      }
    }
    start += line.length + 1;
  }
  return out;
}

/** The text with line markers and fences blanked, every offset unchanged. */
export function maskLayout(text) {
  let out = "";
  let last = 0;
  const value = String(text ?? "");
  for (const [from, to] of layoutRanges(value)) {
    out += value.slice(last, from) + " ".repeat(to - from);
    last = to;
  }
  return out + value.slice(last);
}

// --- what the alignment and indent buttons do ---

function changedLayout(layout, action) {
  const next = { ...layout };
  if (action.block) {
    if (layout.block === action.block) delete next.block;
    else next.block = action.block;
  }
  if (action.align) {
    if (action.align === "left" || layout.align === action.align) delete next.align;
    else next.align = action.align;
  }
  if (action.first) {
    if (layout.first) delete next.first;
    else next.first = true;
  }
  if (action.indent) {
    const level = Math.max(0, Math.min(MAX_INDENT, (layout.indent || 0) + action.indent));
    if (level) next.indent = level;
    else delete next.indent;
  }
  return next;
}

const sameLayout = (a, b) => layoutWords(a) === layoutWords(b);

// A line with its own marker as this layout says.
function withMarker(line, layout) {
  const marker = parseMarker(line);
  const rest = marker ? line.slice(marker.length) : line;
  const words = layoutWords(layout);
  return words ? `{${words}} ${rest}` : rest;
}

// What a line keeps of its own marker when a passage takes over what this action sets.
function withoutAction(line, action) {
  const marker = parseMarker(line);
  if (!marker) return line;
  const kept = { ...marker.layout };
  if (action.align) delete kept.align;
  if (action.first) delete kept.first;
  if (action.indent) delete kept.indent;
  return sameLayout(kept, marker.layout) ? line : withMarker(line, kept);
}

const prefixOf = (line) => parseMarker(line)?.length || 0;
const blankLine = (line) => !NOT_BLANK.test(line);

/**
 * An alignment, indent or block action ({ align: "left"|"center"|"right"|"justify" },
 * { first: true }, { indent: 1 or -1 }, { block: "verse"|"epigraph"|"document" }) on the
 * caret or selection. One line: its marker, or for a block, fences round it. Several
 * lines: one passage around them. Inside a passage: that passage. Returns the
 * lines first..last as they should be and the selection on the same letters
 * ({ first, last, lines, from, to }), or null when nothing would change.
 */
export function toggleLayout(text, from, to, action) {
  const lines = text.split("\n");
  const starts = [];
  lines.reduce((at, line, i) => { starts[i] = at; return at + line.length + 1; }, 0);
  const lineAt = (offset) => {
    let i = 0;
    while (i + 1 < lines.length && starts[i + 1] <= offset) i += 1;
    return i;
  };
  let a = lineAt(from);
  let b = lineAt(to);
  if (to > from && b > a && starts[b] === to) b -= 1;  // a selection ending where a line begins leaves that line out
  const all = passages(lines);
  let touched = all.filter((passage) => passage.open <= b && a <= passage.close);
  const inside = touched.length === 1 && touched[0].open <= a && b <= touched[0].close;
  if (!inside && touched.length) {
    a = Math.min(a, touched[0].open);
    b = Math.max(b, touched[touched.length - 1].close);
  }
  if (!touched.length) {
    while (a < b && blankLine(lines[a])) a += 1;
    while (b > a && blankLine(lines[b])) b -= 1;
    touched = all.filter((passage) => passage.open <= b && a <= passage.close);
  }
  let first = a;
  let last = b;
  let out;       // the new lines for first..last
  let source;    // for each of them, the old line it came from
  if (inside) {
    const passage = touched[0];
    const next = changedLayout(passage.layout, action);
    first = passage.open;
    last = passage.close;
    const body = [];
    source = [];
    let changed = !sameLayout(next, passage.layout);
    for (let i = passage.open + 1; i < passage.close; i += 1) {
      const line = i >= a && i <= b ? withoutAction(lines[i], action) : lines[i];
      changed = changed || line !== lines[i];
      body.push(line);
      source.push(i);
    }
    if (!changed) return null;
    const words = layoutWords(next);
    out = words ? [`::: ${words}`, ...body, lines[passage.close]] : body;
    source = words ? [passage.open, ...source, passage.close] : source;
  } else if (a === b && !touched.length && notText(lines[a])) {
    return null;
  } else if (a === b && !action.block) {
    const mine = parseMarker(lines[a])?.layout || {};
    const next = changedLayout(mine, action);
    if (sameLayout(next, mine)) return null;
    out = [withMarker(lines[a], next)];
    source = [a];
  } else {
    // Passages of different kinds can't be made one by an alignment or an indent: which would win?
    if (!action.block && new Set(touched.map((passage) => passage.layout.block || "")).size > 1) return null;
    const base = touched[0]?.layout || {};
    const next = action.block ? { ...base, block: action.block } : changedLayout(base, action);
    const fences = new Set(touched.flatMap((passage) => [passage.open, passage.close]));
    const body = [];
    source = [];
    let changed = !sameLayout(next, base) || touched.length > 1;
    for (let i = a; i <= b; i += 1) {
      if (fences.has(i)) continue;
      const line = withoutAction(lines[i], action);
      changed = changed || line !== lines[i];
      body.push(line);
      source.push(i);
    }
    if (!changed) return null;
    const words = layoutWords(next);
    out = words ? [`::: ${words}`, ...body, ":::"] : body;
    if (words) source = [touched[0]?.open ?? -1, ...source, touched[touched.length - 1]?.close ?? -1];
  }
  if (!out.length) {
    out = [""];
    source = [-1];
  }
  const oldLength = lines.slice(first, last + 1).join("\n").length;
  const delta = out.join("\n").length - oldLength;
  const newStart = (i) => starts[first] + out.slice(0, i).reduce((n, line) => n + line.length + 1, 0);
  const place = (offset) => {
    const i = lineAt(offset);
    if (i < first) return offset;
    if (i > last) return offset + delta;
    const at = source.indexOf(i);
    if (at < 0) {
      // A line that's gone (a fence): the start of what follows.
      const next = source.findIndex((old) => old > i);
      return next < 0 ? starts[first] + out.join("\n").length : newStart(next) + prefixOf(out[next]);
    }
    const column = offset - starts[i];
    const before = prefixOf(lines[i]);
    const after = prefixOf(out[at]);
    // On a fence of a passage that stays, the fence's own text is what changed: its end.
    if (FENCE.test(lines[i])) return newStart(at) + Math.min(column, out[at].length);
    return newStart(at) + (column <= before ? after : column - before + after);
  };
  return { first, last, lines: out, from: place(from), to: place(to) };
}

/**
 * A line of its own (a scene break, a page break): below the caret's line or the selection's
 * last; above it when the caret's line is empty or an opening fence, so the caret never moves
 * off its place and typing goes on below the break. { first, last, lines, from, to }.
 */
export function insertBlockLine(text, from, to, added) {
  const lines = text.split("\n");
  let at = 0;
  let a = 0;
  let b = 0;
  lines.forEach((line, i) => {
    if (at <= from) a = i;
    if (at < to || at === from) b = i;
    at += line.length + 1;
  });
  const before = from === to && (!NOT_BLANK.test(lines[a]) || passages(lines).some((passage) => passage.open === a));
  const shift = before ? added.length + 1 : 0;
  const line = before ? a : b;
  return { first: line, last: line, lines: before ? [added, lines[line]] : [lines[line], added], from: from + shift, to: to + shift };
}

/** What the caret or selection has: { align, first, indent, block } (align or block null when the lines differ). */
export function layoutState(text, from, to) {
  const lines = text.split("\n");
  const layouts = lineLayouts(lines);
  const all = passages(lines);
  let start = 0;
  const parts = [];
  lines.forEach((line, i) => {
    const end = start + line.length;
    if (end >= from && start <= to && !(to > from && (start === to || end === from))) parts.push(i);
    start = end + 1;
  });
  const states = parts.map((i) => {
    if (layouts[i]?.fence) return all.find((passage) => passage.open === i || passage.close === i)?.layout || {};
    return layouts[i] || {};
  });
  const used = parts.length > 1 ? states.filter((_, n) => !blankLine(lines[parts[n]]) && !layouts[parts[n]]?.fence) : states;
  if (!used.length) return { align: "left", first: false, indent: 0, block: "" };
  const kinds = new Set(used.map((state) => state.block || ""));
  const aligns = new Set(used.map((state) => state.align || "left"));
  return {
    align: aligns.size === 1 ? [...aligns][0] : null,
    first: used.every((state) => state.first),
    indent: Math.min(...used.map((state) => state.indent || 0)),
    block: kinds.size === 1 ? [...kinds][0] : null,
  };
}

// --- smart punctuation (P5): shown in Reading mode, print and export, never stored ---

const QUOTES = { guillemets: ["«", "»", "‘", "’"], de: ["„", "“", "‚", "‘"], plain: ["“", "”", "‘", "’"] };
const OPENING_AFTER = /[([{¿¡«“‘„‚—–\-"']/;
const LETTER = /[\p{L}\p{N}]/u;

// The quote marks for a language tag, by its first part and ignoring case; pt-PT apart from pt.
function quotesFor(language) {
  const tag = String(language || "").toLowerCase();
  if (tag === "pt-pt") return QUOTES.guillemets;
  const first = tag.split("-")[0];
  if (["es", "ca", "it", "fr"].includes(first)) return QUOTES.guillemets;
  return first === "de" ? QUOTES.de : QUOTES.plain;
}

function smartText(text, start, flat, quotes) {
  let out = "";
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (ch !== "\"" && ch !== "'") {
      out += ch;
      continue;
    }
    const prev = flat[start + i - 1] ?? "";
    const next = flat[start + i + 1] ?? "";
    if (ch === "'" && LETTER.test(prev) && LETTER.test(next)) {
      out += "’";
      continue;
    }
    // Followed by nothing or a space, it closes, whatever's before it: "Espera--"
    const opens = next !== "" && !IS_SPACE.test(next) && (prev === "" || IS_SPACE.test(prev) || OPENING_AFTER.test(prev));
    out += quotes[(ch === "'" ? 2 : 0) + (opens ? 0 : 1)];
  }
  return out.replace(/(?<![-<])-{2,3}(?![->])/g, "—").replace(/(?<!\.)\.{3}(?!\.)/g, "…");
}

/** Inline nodes with smart punctuation. A quote reads what's around it across formatting and
 *  link words; a span's letters stay as they are. A link gets `text`, what it now reads as. */
export function smartNodes(nodes, language, words) {
  const quotes = quotesFor(language);
  let flat = "";
  const collect = (list) => {
    for (const node of list) {
      if (typeof node === "string") flat += node;
      else if (node.k === "link") flat += words(node.raw);
      else if (node.k === "script") flat += OBJECT;
      else collect(node.kids);
    }
  };
  collect(nodes);
  let at = 0;
  const convert = (text) => {
    const done = smartText(text, at, flat, quotes);
    at += text.length;
    return done;
  };
  const build = (list) => list.map((node) => {
    if (typeof node === "string") return convert(node);
    if (node.k === "link") return { ...node, text: convert(words(node.raw)) };
    if (node.k === "script") {
      at += 1;
      return node;
    }
    return { ...node, kids: build(node.kids) };
  });
  return build(nodes);
}

/** The blocks from parseBlocks, the same blocks with smart punctuation. Each block is its own context. */
export function smartBlocks(blocks, language, words) {
  const kids = (nodes) => smartNodes(nodes, language, words);
  return blocks.map((block) => {
    if (block.k === "list") return { ...block, items: block.items.map((item) => ({ ...item, kids: kids(item.kids) })) };
    if (block.k === "passage") {
      if (block.lines) return { ...block, lines: block.lines.map((line) => (line.k ? line : { ...line, kids: kids(line.kids) })) };
      return { ...block, blocks: smartBlocks(block.blocks, language, words), ...(block.by ? { by: kids(block.by) } : {}) };
    }
    return block.kids ? { ...block, kids: kids(block.kids) } : block;
  });
}
