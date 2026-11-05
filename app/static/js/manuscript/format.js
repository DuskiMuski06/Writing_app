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
import { LINK_SOURCE } from "./links.js";

const OBJECT = "￼";  // stands for an object in the text a stage's pattern reads
const W = "[\\p{L}\\p{N}_]";
const STAGES = [
  { kind: "b", size: 2, pattern: /\*\*((?:[^*\n]|\*[^*\s][^*\n]*\*)+?)\*\*/gu },
  { kind: "i", size: 1, pattern: new RegExp(`(?<!${W}|\\*)\\*[^*\\s][^*\\n]*\\*(?!${W}|\\*)`, "gu") },
  { kind: "i", size: 1, pattern: new RegExp(`(?<!${W})_[^_\\s][^_\\n]*_(?!${W})`, "gu") },
  { kind: "u", size: 2, pattern: new RegExp(`(?<!${W}|\\+)\\+\\+[^+\\s](?:[^+\\n]*[^+\\s])?\\+\\+(?!${W}|\\+)`, "gu") },
];
const MAY_HAVE_MARKER = /[*_+]/;

function atomsOf(line) {
  const atoms = [];
  let last = 0;
  for (const match of line.matchAll(new RegExp(LINK_SOURCE, "g"))) {
    for (let i = last; i < match.index; i += 1) atoms.push(line[i]);
    atoms.push({ k: "link", raw: match[0] });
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

/** A line's inline formatting: strings, { k: "link", raw } and { k: "b"|"i"|"u", open, close, kids }. */
export function parseInline(line) {
  const text = String(line ?? "");
  return text && (MAY_HAVE_MARKER.test(text) || text.includes("[[")) ? parse(atomsOf(text), 0) : text ? [text] : [];
}

export const mayHaveMarker = (line) => MAY_HAVE_MARKER.test(line);

// --- blocks: what Reading mode and print draw ---

const SPACE = "\\t\\n\\v\\f\\r \\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff";
const SP = `[${SPACE}]`;
const BREAK = new RegExp(`^${SP}*(-{3,}|\\*{3,})${SP}*$`);
const HEADING = new RegExp(`^(#{1,6})${SP}+(.*)$`);
const BULLET = new RegExp(`^${SP}*[-*]${SP}+(.*)$`);
const NUMBERED = new RegExp(`^${SP}*[0-9]+[.)]${SP}+(.*)$`);
const QUOTE_START = new RegExp(`^>${SP}*`);
const NOT_BLANK = new RegExp(`[^${SPACE}]`);

/** The text as blocks: { k: "p"|"quote", kids }, { k: "h", level, kids }, { k: "list", ordered, items }, { k: "break" }. */
export function parseBlocks(text) {
  const out = [];
  let list = null;
  for (const raw of String(text ?? "").split("\n")) {
    const line = raw.replace(/\r/g, "");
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
      list.items.push(parseInline((bullet || numbered)[1]));
      continue;
    }
    list = null;
    if (heading) out.push({ k: "h", level: heading[1].length, kids: parseInline(heading[2]) });
    else if (line.startsWith(">")) out.push({ k: "quote", kids: parseInline(line.replace(QUOTE_START, "")) });
    else if (NOT_BLANK.test(line)) out.push({ k: "p", kids: parseInline(line) });
  }
  return out;
}

// --- the word count ---

// The words a line marker or fence may use (they format from P2 on; never counted as words from now).
const LAYOUT = "(?:center|right|justify|first|indent(?: [1-9])?|verse|epigraph|document)";
const FENCE = new RegExp(`^${SP}*:::(?:${SP}+${LAYOUT}(?:${SP}+${LAYOUT})*)?${SP}*$`);
const LINE_MARKER = new RegExp(`^\\{${LAYOUT}(?: ${LAYOUT})*\\}(?=${SP}|$)`);
const PAGE_BREAK = new RegExp(`^${SP}*\\{pagebreak\\}${SP}*$`);
const LIST_TOKEN = /^(?:[-*]|[0-9]+[.)])$/;
const ONLY_MARKER = /^(?:\*{2,}|\+{2,})$/;
const WORDS = new RegExp(`[^${SPACE}]+`, "g");

/** Words: runs of non-space characters, as the server counts them, leaving out what is only markup. */
export function countWords(text) {
  let total = 0;
  for (const line of String(text || "").split("\n")) {
    if (BREAK.test(line) || FENCE.test(line) || PAGE_BREAK.test(line)) continue;
    const tokens = line.replace(LINE_MARKER, "").match(WORDS);
    if (!tokens) continue;
    let count = tokens.filter((token) => !ONLY_MARKER.test(token)).length;
    const first = tokens[0];
    if ((/^#{1,6}$/.test(first) && tokens.length > 1) || first === ">" || (LIST_TOKEN.test(first) && tokens.length > 1 && !ONLY_MARKER.test(first))) count -= 1;
    total += Math.max(0, count);
  }
  return total;
}

// --- where runs are, and what the buttons do ---

const MARKERS = { b: "**", i: "*", u: "++" };

function layout(line) {
  const runs = [];
  const links = [];
  const walk = (nodes, start) => {
    let at = start;
    for (const node of nodes) {
      if (typeof node === "string") {
        at += node.length;
      } else if (node.k === "link") {
        links.push([at, at + node.raw.length]);
        at += node.raw.length;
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
  return { runs, links };
}

const IS_SPACE = new RegExp(SP);
const IS_WORD = new RegExp(W, "u");
const PREFIX = new RegExp(`^(?:#{1,6}${SP}+|>${SP}*|${SP}*[-*]${SP}+|${SP}*[0-9]+[.)]${SP}+|\\{${LAYOUT}(?: ${LAYOUT})*\\}${SP}+)`);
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

// Whether this much of a line has this formatting. A caret counts by the run it's in.
function lineFormatted(line, from, to, kind) {
  if (BREAK.test(line)) return false;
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
  if (BREAK.test(line)) return { line, edits: [] };
  const info = layout(line);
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
  const parts = spanOf(text, from, to).parts.filter((part) => from === to || trimmed(part.line, part.from, part.to));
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
  const working = from === to ? parts : parts.filter((part) => trimmed(part.line, part.from, part.to));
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
