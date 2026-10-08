// Turning a Latin spelling into what a script draws. Pure: no DOM, so it can be
// tested on its own and shared by every script.
//
// A letter map is a list of rows {seq, slot} (built-in scripts) or {seq, out}
// (uploaded fonts). Sequences are 1-4 characters, stored lower-case and NFC by the
// server; matching ignores case and takes the longest sequence first, so a digraph
// row "th" beats "t" + "h".
//
// Built-in scripts get a list of units:
//   {t: "one", a: slot}            one glyph
//   {t: "lig", a: slotA, b: slotB} a fused pair (after fuse())
//   {t: "gap"}                     a word space
// Whitespace becomes a gap; any other character with no row is skipped and
// reported in `unmapped`, so the word editor can say which letters are missing.

export const SLOT_COUNT = 30;
const ALPHABET = "abcdefghijklmnopqrstuvwxyz";

export function defaultGlyphMap() {
  return [...ALPHABET].map((seq, slot) => ({ seq, slot }));
}

export function defaultFontMap() {
  return [...ALPHABET].map((seq) => ({ seq, out: seq }));
}

// {table: Map(sequence -> value), longest} for one map; `key` is "slot" or "out".
// Compiled maps are kept per rows array, since the same language draws many words.
const compiled = new WeakMap();

export function compileMap(rows, key) {
  let entry = compiled.get(rows);
  if (!entry || entry.key !== key) {
    const table = new Map();
    let longest = 1;
    for (const row of rows || []) {
      const seq = String(row.seq || "").normalize("NFC").toLowerCase();
      if (!seq || table.has(seq)) continue;
      table.set(seq, row[key]);
      longest = Math.max(longest, [...seq].length);
    }
    entry = { key, table, longest };
    if (rows) compiled.set(rows, entry);
  }
  return entry;
}

// Walk the spelling by code point; at each position try the longest sequence first.
// `onMatch(value)`, `onSpace(char)` and `onMissing(char)` decide what each becomes.
function walk(text, map, { onMatch, onSpace, onMissing }) {
  const chars = [...String(text || "").normalize("NFC")];
  let i = 0;
  while (i < chars.length) {
    if (/\s/u.test(chars[i])) {
      onSpace(chars[i]);
      i += 1;
      continue;
    }
    let matched = 0;
    for (let length = Math.min(map.longest, chars.length - i); length >= 1; length -= 1) {
      const candidate = chars.slice(i, i + length).join("").toLowerCase();
      if (map.table.has(candidate)) {
        onMatch(map.table.get(candidate));
        matched = length;
        break;
      }
    }
    if (matched) {
      i += matched;
    } else {
      onMissing(chars[i]);
      i += 1;
    }
  }
}

/** Units for a built-in script, plus the characters that had no row. */
export function tokenize(text, rows) {
  const units = [];
  const unmapped = [];
  walk(text, compileMap(rows, "slot"), {
    onMatch: (slot) => {
      if (Number.isInteger(slot) && slot >= 0 && slot < SLOT_COUNT) units.push({ t: "one", a: slot });
    },
    onSpace: () => {
      if (units.length && units[units.length - 1].t !== "gap") units.push({ t: "gap" });
    },
    onMissing: (char) => {
      if (!unmapped.includes(char)) unmapped.push(char);
    },
  });
  if (units[units.length - 1]?.t === "gap") units.pop();
  return { units, unmapped };
}

/**
 * Fused pairs: adjacent glyphs matching a [slotA, slotB] pair become one unit,
 * scanning left to right; a glyph already used in a pair can't join another.
 */
export function fuse(units, pairs) {
  const wanted = new Set((pairs || []).map(([a, b]) => `${a},${b}`));
  if (!wanted.size) return units;
  const out = [];
  for (let i = 0; i < units.length; i += 1) {
    const unit = units[i];
    const next = units[i + 1];
    if (unit.t === "one" && next?.t === "one" && wanted.has(`${unit.a},${next.a}`)) {
      out.push({ t: "lig", a: unit.a, b: next.a });
      i += 1;
    } else {
      out.push(unit);
    }
  }
  return out;
}

/** The text an uploaded font draws: mapped sequences replaced, everything else as typed. */
export function mapToText(text, rows) {
  let out = "";
  walk(text, compileMap(rows, "out"), {
    onMatch: (value) => { out += value; },
    onSpace: (char) => { out += char; },
    onMissing: (char) => { out += char; },
  });
  return out;
}

// A stable key for a list of units (caches of drawn words).
export function unitsKey(units) {
  return units.map((u) => (u.t === "gap" ? "_" : u.t === "lig" ? `${u.a}+${u.b}` : `${u.a}`)).join(" ");
}
