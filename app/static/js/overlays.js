// Timeline overlays, worked out from what the user entered (pure: no DOM, no
// requests; tests/test_overlays.py runs it under Node). For each card followed:
//
//   life       its lifespan from the chosen Birth and Death fields (ages come
//              from calendar.js ageAt, the mirror of world_calendar.age_at)
//   where      bands of where it is, from explicit data only: this timeline's
//              entries about the card that have a place, and dated scenes (from
//              the plans shown) where it's the point of view or present and that
//              have a place. With `assume`, the gaps after a known place are
//              filled with that place, marked "assumed"; assumed bands never
//              overlap known ones.
//   flags      "In two places" (two explicit places overlap in time; spans that
//              only touch at an endpoint don't), "Before birth" and "After death"
//              (a dated scene or entry with the card present outside its life).
//              A flag is "possible" when either side is less precise than the
//              calendar's finest unit or approximate, "definite" otherwise.
//
// Time is the calendar's single line (calendar.position). An item covers
// [start, end): a single date its whole unit (a day, month or year); a span from
// its start to the start of its end date, so one span ending on the day the next
// begins only touches it.
import { ageAt, ageText, compareDates, formatDate, isPrecise, position, unitEnd } from "./calendar.js";

const KINDS = { "two-places": "In two places", "before-birth": "Before birth", "after-death": "After death" };
export const FLAG_LABELS = KINDS;

// An item's stretch of time, or null when it can't be placed.
export function span(calendar, start, end) {
  const s = position(calendar, start);
  if (s == null) return null;
  let e = end ? position(calendar, end) : null;
  if (e == null || e <= s) e = unitEnd(calendar, end && position(calendar, end) != null ? end : start);
  return [s, e];
}

const overlaps = (a, b) => a[0] < b[1] && b[0] < a[1];

// Everything that says where a card is, or that it's there: entries about the
// card and scenes naming it as point of view or present (only those with a place
// say where). Each: { key, cardId, placeId, start, end, from, to, precise, label, source }.
export function itemsFor(calendar, cardId, { entries = [], plans = [] }) {
  const items = [];
  for (const entry of entries) {
    if (entry.card_id !== cardId || !entry.start) continue;
    const at = span(calendar, entry.start, entry.end);
    if (!at) continue;
    items.push({
      key: `entry:${entry.id}`, cardId, placeId: entry.place_id || "", start: entry.start, end: entry.end || null,
      from: at[0], to: at[1], precise: isPrecise(calendar, entry.start) && (!entry.end || isPrecise(calendar, entry.end)),
      label: `“${entry.title}”`, source: { kind: "entry", entry },
    });
  }
  for (const plan of plans) {
    (plan.data?.chapters || []).forEach((chapter, c) => (chapter.scenes || []).forEach((scene, s) => {
      if (!scene.start || !(scene.pov === cardId || (scene.cards || []).includes(cardId))) return;
      const at = span(calendar, scene.start, scene.end);
      if (!at) return;
      const number = `${c + 1}.${s + 1}`;
      items.push({
        key: `scene:${plan.id}:${scene.id}`, cardId, placeId: scene.place || "", start: scene.start, end: scene.end || null,
        from: at[0], to: at[1], precise: isPrecise(calendar, scene.start) && (!scene.end || isPrecise(calendar, scene.end)),
        label: `scene ${number}`, source: { kind: "scene", plan: { id: plan.id, title: plan.title }, scene, number },
      });
    }));
  }
  return items.sort((a, b) => a.from - b.from || a.to - b.to || a.key.localeCompare(b.key));
}

// Known bands from the items with a place: an item each, merged with the one
// before when it's the same place and they overlap or touch. Then, with
// `assume`, a band of the last known place over each gap that follows, until
// the next known band, the death, or `limit`.
export function bands(items, { assume = false, limit = Infinity } = {}) {
  const known = [];
  for (const item of items.filter((i) => i.placeId)) {
    const last = known.at(-1);
    if (last && last.placeId === item.placeId && item.from <= last.to) {
      last.to = Math.max(last.to, item.to);
      last.items.push(item);
    } else {
      known.push({ placeId: item.placeId, from: item.from, to: item.to, assumed: false, items: [item] });
    }
  }
  const out = [...known];
  if (assume && known.length) {
    // "Where it was last known" is the band that, so far, reaches latest.
    let latest = null;
    for (const band of known) {
      if (latest && band.from > latest.to) {
        out.push({ placeId: latest.placeId, from: latest.to, to: Math.min(band.from, limit), assumed: true, items: latest.items });
      }
      if (!latest || band.to > latest.to) latest = band;
    }
    if (latest.to < limit) out.push({ placeId: latest.placeId, from: latest.to, to: limit, assumed: true, items: latest.items });
  }
  out.sort((a, b) => a.from - b.from || Number(a.assumed) - Number(b.assumed));
  // Neighbouring bands alternate tint, so two places side by side stay apart.
  out.forEach((band, index) => { band.tint = index % 2; });
  return out.filter((band) => band.to > band.from);
}

// The flags for one card. `life`: { birth, death } dates (either may be null).
export function flagsFor(calendar, cardId, items, life) {
  const flags = [];
  const certainty = (...parts) => (parts.every((p) => p.precise) ? "definite" : "possible");
  const lifePrecise = (date) => ({ precise: isPrecise(calendar, date) });
  const located = items.filter((i) => i.placeId);
  for (let i = 0; i < located.length; i += 1) {
    for (let j = i + 1; j < located.length; j += 1) {
      const a = located[i];
      const b = located[j];
      if (a.placeId === b.placeId || !overlaps([a.from, a.to], [b.from, b.to])) continue;
      flags.push({ kind: "two-places", cardId, items: [a, b], at: Math.max(a.from, b.from), certainty: certainty(a, b) });
    }
  }
  for (const item of items) {
    if (life.birth && compareDates(calendar, item.start, life.birth) === -1) {
      flags.push({ kind: "before-birth", cardId, items: [item], at: item.from, certainty: certainty(item, lifePrecise(life.birth)) });
    }
    if (life.death && compareDates(calendar, item.end || item.start, life.death) === 1) {
      flags.push({ kind: "after-death", cardId, items: [item], at: item.from, certainty: certainty(item, lifePrecise(life.death)) });
    }
  }
  for (const flag of flags) flag.key = flagKey(flag);
  return flags;
}

// A flag's stable key, for dismissing it: kind | card | its items' keys, sorted.
export function flagKey(flag) {
  return [flag.kind, flag.cardId, ...flag.items.map((i) => i.key).sort()].join("|");
}

// What's known about each card at `at` (a date): its age, and where it is.
// cards: [{ id, title, birth, death, bands }]. Returns per card
// { card, age, ageText, places: [{ placeId, assumed, items }] }.
export function readAt(calendar, cards, at, { ages = true, locations = true } = {}) {
  const pos = position(calendar, at);
  return cards.map((card) => {
    const age = ageAt(calendar, card.birth, card.death, at);
    const here = pos == null ? [] : (card.bands || []).filter((b) => b.from <= pos && pos < b.to);
    const known = here.filter((b) => !b.assumed);
    const places = (known.length ? known : here.filter((b) => b.assumed).slice(0, 1))
      .filter((b, index, all) => all.findIndex((x) => x.placeId === b.placeId) === index);
    return { card, age: ages ? age : null, ageText: ages ? ageText(age) : "", places: locations ? places : null };
  });
}

// The readout's words: "At 345 SA: Kira, 23, in Varn (scene 4.2) · Doran, not
// yet born". titleOf(id) names a place card.
export function readoutText(calendar, at, rows, titleOf) {
  const parts = rows.map(({ card, age, ageText: years, places }) => {
    const bits = [card.title];
    if (age) bits.push(years);
    if (places && !(age && (age.state === "unborn" || age.state === "dead"))) {
      if (!places.length) {
        bits.push("place unknown");
      } else if (places[0].assumed) {
        bits.push(`in ${titleOf(places[0].placeId)} (assumed)`);
      } else {
        const where = places.map((p) => {
          const sources = p.items.filter((i) => i.from <= position(calendar, at) && position(calendar, at) < i.to).map((i) => i.label);
          return `${titleOf(p.placeId)}${sources.length ? ` (${sources.join(", ")})` : ""}`;
        });
        bits.push(`in ${where.join(" and in ")}${places.length > 1 ? " (two places)" : ""}`);
      }
    }
    return bits.join(", ");
  });
  return `At ${formatDate(calendar, at)}: ${parts.join(" · ") || "no card followed"}`;
}

// A flag in neutral words: "Kira: in two places, Varn (scene 4.2, 345 SA) and
// Ost (“Siege”, 345 SA). Possible."
export function flagText(calendar, flag, { titleOf, cardTitle }) {
  const when = (item) => item.end ? `${formatDate(calendar, item.start)} – ${formatDate(calendar, item.end)}` : formatDate(calendar, item.start);
  const certainty = flag.certainty === "definite" ? "Definite." : "Possible.";
  if (flag.kind === "two-places") {
    const [a, b] = flag.items;
    return `${cardTitle}: in two places, ${titleOf(a.placeId)} (${a.label}, ${when(a)}) and ${titleOf(b.placeId)} (${b.label}, ${when(b)}). ${certainty}`;
  }
  const [item] = flag.items;
  const what = flag.kind === "before-birth" ? "present before birth" : "present after death";
  return `${cardTitle}: ${what}, ${item.label} (${when(item)}). ${certainty}`;
}

// Dismissals that can go: their card no longer exists, or one of their items
// doesn't (only judged for items whose source was fully looked at: this
// timeline's entries, and scenes of plans that were loaded).
export function staleDismissals(dismissed, { cardExists, entryIds, loadedPlans }) {
  return dismissed.filter((key) => {
    const [, cardId, ...items] = key.split("|");
    if (!cardExists(cardId)) return true;
    return items.some((item) => {
      if (item.startsWith("entry:")) return !entryIds.has(item.slice(6));
      if (item.startsWith("scene:")) {
        const [, planId, sceneId] = item.split(":");
        const plan = loadedPlans.get(planId);
        return plan ? !plan.has(sceneId) : false;
      }
      return false;
    });
  });
}
