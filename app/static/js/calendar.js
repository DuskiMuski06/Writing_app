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
