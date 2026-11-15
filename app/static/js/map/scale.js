// A map's scale and travel times, as plain arithmetic (run under Node too).
//
// A map's scale (its manifest's `scale`) says how far a number of cells is:
// { cells, distance, unit }, e.g. 10 cells = 25 km. Units are the four built
// in (km, mi, m, ft) or a world's own, each with how many kilometres it is
// (map_library/travel.json). Travel modes are the world's own too: a distance
// a day or an hour, in a unit. There are none built in.

export const BUILTIN_UNITS = [
  { id: "km", name: "kilometres", km: 1 },
  { id: "mi", name: "miles", km: 1.609344 },
  { id: "m", name: "metres", km: 0.001 },
  { id: "ft", name: "feet", km: 0.0003048 },
];

// Every unit a world knows: { id: { id, name, km } }.
export function unitTable(travel = {}) {
  const table = {};
  for (const unit of [...BUILTIN_UNITS, ...(travel.units || [])]) table[unit.id] = unit;
  return table;
}

// A distance in cells, in the scale's unit (null when the map has no scale).
export function cellsToDistance(cells, scale) {
  if (!scale || !(scale.cells > 0) || !(scale.distance > 0)) return null;
  return (cells * scale.distance) / scale.cells;
}

// A distance from one unit to another (null when either is unknown).
export function convert(distance, from, to, units) {
  const a = units[from], b = units[to];
  if (!a || !b) return null;
  return (distance * a.km) / b.km;
}

// The scale that makes a line of `cells` cells `distance` units long.
export function scaleFor(cells, distance, unit) {
  if (!(cells > 0) || !(distance > 0)) return null;
  return { cells: round(cells, 3), distance, unit };
}

const round = (value, places) => Math.round(value * 10 ** places) / 10 ** places;

// "12.4", "3", "0.25": a number with up to three significant decimals, no trailing zeros.
export function formatNumber(value) {
  if (!Number.isFinite(value)) return "";
  const places = Math.abs(value) >= 100 ? 0 : Math.abs(value) >= 10 ? 1 : 2;
  return String(round(value, places)).replace(/\.0+$/, "");
}

// How long a mode takes over a distance in the scale's unit: in days or hours
// as the mode counts, e.g. { amount: 2.5, per: "day" }; null when the units
// can't be compared.
export function travelTime(distance, unit, mode, units) {
  const along = convert(distance, unit, mode.unit, units);
  if (along === null || !(mode.distance > 0)) return null;
  return { amount: along / mode.distance, per: mode.per || "day" };
}

// A mode counted by the day: "2.5 days", "0.4 days". By the hour: "3 hours",
// "40 minutes" (under an hour), "less than a minute".
// Singular or plural by the number as it's written ("1 day" for 0.999).
export function formatTime({ amount, per }) {
  const counted = (value, one) => {
    const written = formatNumber(value);
    return `${written} ${written === "1" ? one : `${one}s`}`;
  };
  if (per === "hour") {
    if (amount < 1 / 60) return "less than a minute";
    const minutes = Math.round(amount * 60);
    if (minutes < 60) return counted(minutes, "minute");
    return counted(amount, "hour");
  }
  return counted(amount, "day");
}

// The ruler's words for a line: "36 cells", or with a scale "36 cells · 90 km",
// and a time for each travel mode it can be compared with.
export function describeLength(cells, scale, travel = {}) {
  const parts = [`${formatNumber(cells)} ${cells === 1 ? "cell" : "cells"}`];
  const distance = cellsToDistance(cells, scale);
  const times = [];
  if (distance !== null) {
    parts.push(`${formatNumber(distance)} ${scale.unit}`);
    const units = unitTable(travel);
    for (const mode of travel.modes || []) {
      const time = travelTime(distance, scale.unit, mode, units);
      if (time) times.push({ mode: mode.name, text: formatTime(time) });
    }
  }
  return { text: parts.join(" · "), distance, times };
}
