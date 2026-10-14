// A world's calendar in the browser. Mirrors app/world_calendar.py: dates are
// stored as written ({ era, year, month, day, approx }) and only turned into a
// position on one time line when something needs sorting or drawing.

export function findEra(calendar, eraId) {
  const index = (calendar?.eras || []).findIndex((era) => era.id === eraId);
  return index < 0 ? { index: -1, era: null } : { index, era: calendar.eras[index] };
}

// Years from the start of the first era; null if the date can't be placed.
export function position(calendar, date) {
  if (!date) return null;
  const { index, era } = findEra(calendar, date.era);
  if (!era) return null;
  const start = calendar.eras.slice(0, index).reduce((sum, e) => sum + (e.length || 0), 0);
  const year = Number(date.year) || 1;
  const offset = era.counts === "down" && era.length ? era.length - year : year - 1;
  const months = calendar.months || [];
  const total = months.reduce((sum, m) => sum + m.days, 0);
  let fraction = 0;
  if (date.month && total && date.month >= 1 && date.month <= months.length) {
    const before = months.slice(0, date.month - 1).reduce((sum, m) => sum + m.days, 0);
    fraction = (before + Math.max(Number(date.day) || 1, 1) - 1) / total;
  }
  return start + offset + fraction;
}

// "12 Thawmonth 340 SA", "c. 340, Second Age", "Year 340".
export function formatDate(calendar, date) {
  if (!date) return "";
  const { era } = findEra(calendar, date.era);
  let text;
  if (!era) text = `${date.year} (unknown era)`;
  else if (era.short) text = `${date.year} ${era.short}`;
  else if (calendar.eras.length === 1) text = `Year ${date.year}`;
  else text = `${date.year}, ${era.name}`;
  const months = calendar?.months || [];
  if (date.month && date.month >= 1 && date.month <= months.length) {
    const name = months[date.month - 1].name;
    text = date.day ? `${date.day} ${name} ${text}` : `${name} ${text}`;
  }
  return date.approx ? `c. ${text}` : text;
}

const daysInYear = (calendar) => (calendar?.months || []).reduce((sum, m) => sum + m.days, 0);

// Each era's stretch of the time line: [{ era, start, end }]. An open-ended last
// era ends at `until` (or right where it starts if there's nothing beyond).
export function eraSpans(calendar, until = 0) {
  const spans = [];
  let start = 0;
  for (const era of calendar?.eras || []) {
    const end = era.length ? start + era.length : Math.max(until, start + 1);
    spans.push({ era, start, end });
    start = end;
  }
  return spans;
}

// The date at a point on the time line, to a resolution of "year", "month" or
// "day" (month and day need months in the calendar). The inverse of position().
export function positionToDate(calendar, pos, resolution = "year") {
  const spans = eraSpans(calendar, pos + 1);
  if (!spans.length) return null;
  const span = spans.find((s) => pos >= s.start && pos < s.end) || (pos < 0 ? spans[0] : spans.at(-1));
  const offset = Math.max(0, Math.min(pos - span.start, (span.era.length || Infinity) - 1e-9));
  const whole = Math.floor(offset);
  const { era } = span;
  const date = { era: era.id, year: era.counts === "down" && era.length ? era.length - whole : whole + 1 };
  const months = calendar.months || [];
  const total = daysInYear(calendar);
  if (resolution !== "year" && months.length && total) {
    // A day's position is (days before it) / total; multiplying back can land a
    // hair under the whole number (119/120 * 120 = 118.99…), so allow for that.
    let dayOfYear = Math.floor((offset - whole) * total + 1e-6);
    let month = 0;
    while (month < months.length - 1 && dayOfYear >= months[month].days) dayOfYear -= months[month++].days;
    date.month = month + 1;
    if (resolution === "day") date.day = Math.min(dayOfYear + 1, months[month].days);
  }
  return date;
}

// Where each month starts within a year, as fractions of the year.
export function monthStarts(calendar) {
  const total = daysInYear(calendar);
  let before = 0;
  return (calendar?.months || []).map((m) => {
    const at = total ? before / total : 0;
    before += m.days;
    return at;
  });
}

// --- ages (mirrors app/world_calendar.py age_at exactly; tests/age_cases.json
// runs both through one table) ---

const PRECISIONS = ["year", "month", "day"];

// How finely a date is known: "day", "month" or "year". Without months in the
// calendar every date is a whole year.
export function precision(calendar, date) {
  if (!calendar?.months?.length || !date?.month) return "year";
  return date.day ? "day" : "month";
}

function truncated(date, to) {
  const kept = { era: date.era, year: date.year };
  if ((to === "month" || to === "day") && date.month) kept.month = date.month;
  if (to === "day" && date.day) kept.day = date.day;
  return kept;
}

const finest = (calendar) => (calendar?.months?.length ? "day" : "year");
const coarser = (a, b) => PRECISIONS[Math.min(PRECISIONS.indexOf(a), PRECISIONS.indexOf(b))];

// [whole years from `earlier` to `later`, approximate?, later is before earlier?].
function yearsBetween(calendar, earlier, later) {
  if (position(calendar, earlier) == null || position(calendar, later) == null) return [null, false, false];
  const coarse = coarser(precision(calendar, earlier), precision(calendar, later));
  const start = position(calendar, truncated(earlier, coarse));
  const end = position(calendar, truncated(later, coarse));
  const fine = finest(calendar);
  const approx = Boolean(earlier.approx || later.approx || precision(calendar, earlier) !== fine || precision(calendar, later) !== fine);
  if (end < start) return [null, approx, true];
  return [Math.trunc(end - start + 1e-6), approx, false];
}

// A card's age at a date: { state: "unknown" | "unborn" | "alive" | "dead",
// years (alive: now; dead: at death) or null, approx }.
export function ageAt(calendar, birth, death, at) {
  if (!birth || !at || position(calendar, birth) == null || position(calendar, at) == null) {
    return { state: "unknown", years: null, approx: false };
  }
  const [years, approx, before] = yearsBetween(calendar, birth, at);
  if (before) return { state: "unborn", years: null, approx };
  if (death && position(calendar, death) != null) {
    const coarse = coarser(precision(calendar, death), precision(calendar, at));
    if (position(calendar, truncated(at, coarse)) > position(calendar, truncated(death, coarse))) {
      const [lived, livedApprox, wrongWay] = yearsBetween(calendar, birth, death);
      if (wrongWay) return { state: "unknown", years: null, approx: false };
      return { state: "dead", years: lived, approx: livedApprox };
    }
  }
  return { state: "alive", years, approx };
}

// "23", "c. 23", "not yet born", "died aged 60", "age unknown".
export function ageText(age) {
  const n = (years) => `${age.approx ? "c. " : ""}${years}`;
  if (age.state === "alive") return n(age.years);
  if (age.state === "dead") return `died aged ${n(age.years)}`;
  if (age.state === "unborn") return "not yet born";
  return "age unknown";
}

// Where a date's unit ends on the time line (the start of the next day, month
// or year): a date covers [position, unitEnd).
export function unitEnd(calendar, date) {
  const p = precision(calendar, date);
  const start = position(calendar, truncated(date, p));
  if (start == null) return null;
  if (p === "year") return start + 1;
  const total = (calendar.months || []).reduce((sum, m) => sum + m.days, 0);
  if (p === "day") return start + 1 / total;
  return start + calendar.months[date.month - 1].days / total;
}

// Compare two dates at the coarser of their precisions: -1, 0 or 1 (null if
// either can't be placed). "345 SA" and "12 Thaw 345 SA" compare equal.
export function compareDates(calendar, a, b) {
  if (position(calendar, a) == null || position(calendar, b) == null) return null;
  const coarse = coarser(precision(calendar, a), precision(calendar, b));
  const x = position(calendar, truncated(a, coarse));
  const y = position(calendar, truncated(b, coarse));
  return x < y - 1e-9 ? -1 : x > y + 1e-9 ? 1 : 0;
}

// Known to the calendar's finest unit and not approximate.
export function isPrecise(calendar, date) {
  return Boolean(date) && !date.approx && precision(calendar, date) === finest(calendar);
}
