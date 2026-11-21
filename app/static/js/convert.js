// Converting a property's values when its kind changes: the twin of app/convert.py
// (the rules are written out there). Both run tests/fixtures/convert_cases.json.
// convert(value, from, to, options, calendar) -> [outcome, value], outcome
// "kept" | "confirm" (keeps part, after confirmation) | "lost" (removed, counted first).

const EMPTY = { multiselect: [], card_refs: [], boolean: false, number: null, world_date: null };

export function empty(kind) {
  const value = kind in EMPTY ? EMPTY[kind] : "";
  return Array.isArray(value) ? [] : value;
}

export function isEmpty(value) {
  return value == null || value === "" || value === false
    || (Array.isArray(value) && !value.length)
    || (typeof value === "object" && !Array.isArray(value) && !Object.keys(value).length);
}

const NUMBER = /^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/;

function parseNumber(text) {
  const t = text.trim();
  if (!NUMBER.test(t)) return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
}

const numberText = (n) => String(n);

const GREGORIAN_ERAS = [{ id: "bce", length: 10000, counts: "down" }, { id: "ce", length: null, counts: "up" }];
const GREGORIAN_DAYS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];

export function isGregorian(calendar) {
  if (!calendar) return false;
  const eras = (calendar.eras || []).map((e) => ({ id: e.id, length: e.length ?? null, counts: e.counts }));
  const days = (calendar.months || []).map((m) => m.days);
  return JSON.stringify(eras) === JSON.stringify(GREGORIAN_ERAS) && JSON.stringify(days) === JSON.stringify(GREGORIAN_DAYS);
}

function dateToWorld(value) {
  const m = typeof value === "string" ? /^(\d{4})-(\d{2})-(\d{2})$/.exec(value) : null;
  if (!m) return null;
  const [year, month, day] = m.slice(1).map(Number);
  if (year < 1 || month < 1 || month > 12 || day < 1 || day > GREGORIAN_DAYS[month - 1]) return null;
  return { era: "ce", year, month, day };
}

function worldToDate(value) {
  if (!value || typeof value !== "object" || value.approx || value.era !== "ce") return null;
  const { year, month, day } = value;
  if (![year, month, day].every(Number.isInteger) || year > 9999) return null;
  return `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

const TEXTS = ["text", "longtext"];

export function convert(value, from, to, options = [], calendar = null) {
  if (from === to) return ["kept", value];
  if (isEmpty(value)) return ["kept", empty(to)];
  if (TEXTS.includes(from) && TEXTS.includes(to)) return ["kept", value];
  if (from === "number" && TEXTS.includes(to) && typeof value === "number") return ["kept", numberText(value)];
  if (TEXTS.includes(from) && to === "number" && typeof value === "string") {
    const n = parseNumber(value);
    return n === null ? ["lost", null] : ["kept", n];
  }
  if (from === "select" && to === "multiselect" && typeof value === "string") return ["kept", [value]];
  if (from === "multiselect" && to === "select" && Array.isArray(value)) return [value.length === 1 ? "kept" : "confirm", value[0]];
  if (from === "card_ref" && to === "card_refs" && typeof value === "string") return ["kept", [value]];
  if (from === "card_refs" && to === "card_ref" && Array.isArray(value)) return [value.length === 1 ? "kept" : "confirm", value[0]];
  if (from === "select" && TEXTS.includes(to) && typeof value === "string") return ["kept", value];
  if (TEXTS.includes(from) && (to === "select" || to === "multiselect") && typeof value === "string" && options.includes(value)) {
    return ["kept", to === "select" ? value : [value]];
  }
  if (((from === "date" && to === "world_date") || (from === "world_date" && to === "date")) && isGregorian(calendar)) {
    const out = from === "date" ? dateToWorld(value) : worldToDate(value);
    return out === null ? ["lost", null] : ["kept", out];
  }
  return ["lost", null];
}

// Text made a select: its own one-line values become the options, so none is lost.
export function seedOptions(values) {
  const seen = [];
  for (const v of values) {
    if (typeof v === "string" && v && v === v.trim() && !v.includes("\n") && v.length <= 120 && !seen.includes(v)) seen.push(v);
  }
  return seen.slice(0, 200);
}
