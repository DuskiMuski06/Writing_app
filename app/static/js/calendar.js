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
