// S5: the overlay logic (app/static/js/overlays.js), run by tests/test_overlays.py
// under Node. Placeholder names only. Prints "ok" when every check passes.
import assert from "node:assert/strict";
import { bands, flagKey, flagsFor, flagText, itemsFor, readAt, readoutText, span, staleDismissals } from "../../app/static/js/overlays.js";

const months = {
  eras: [{ id: "fa", name: "First Age", short: "FA", length: 1200, counts: "up" }, { id: "sa", name: "Second Age", short: "SA", length: null, counts: "up" }],
  months: [{ name: "Thaw", days: 30 }, { name: "High", days: 30 }],
};
const years = { eras: [{ id: "year", name: "Year", short: "", length: null, counts: "up" }], months: [] };
const d = (year, month, day, extra = {}) => ({ era: "sa", year, ...(month ? { month } : {}), ...(day ? { day } : {}), ...extra });
const titles = { varn: "Varn", ost: "Ost", kira: "Kira", doran: "Doran" };
const titleOf = (id) => titles[id] || "unknown";

// --- which items count, and where they say the card is ---
{
  const entries = [
    { id: "e1", title: "Siege", card_id: "kira", place_id: "ost", start: d(345, 2, 12), end: null },
    { id: "e2", title: "Rumour", card_id: "kira", place_id: "", start: d(340), end: null },       // present, no place
    { id: "e3", title: "Other", card_id: "doran", place_id: "ost", start: d(345), end: null },     // another card
    { id: "e4", title: "Someday", card_id: "kira", place_id: "varn", start: null, end: null },    // undated: left out
  ];
  const plans = [{ id: "p1", title: "Book one", data: { chapters: [
    { scenes: [{ id: "s1", title: "Gate", pov: "kira", place: "varn", cards: [], start: d(345, 1, 3), end: d(345, 2, 1) }] },
    { scenes: [
      { id: "s2", title: "Inn", pov: "", place: "varn", cards: ["kira"], start: d(346), end: null },
      { id: "s3", title: "Ford", pov: "", place: "kira", cards: [], start: d(346), end: null },     // the card as a place: not "present"
      { id: "s4", title: "Undated", pov: "kira", place: "ost", cards: [], start: null, end: null },
    ] },
  ] } }];
  const items = itemsFor(months, "kira", { entries, plans });
  assert.deepEqual(items.map((i) => [i.key, i.placeId, i.label]), [
    ["entry:e2", "", "“Rumour”"], ["scene:p1:s1", "varn", "scene 1.1"], ["entry:e1", "ost", "“Siege”"], ["scene:p1:s2", "varn", "scene 2.1"]]);
  assert.deepEqual(items.map((i) => i.precise), [false, true, true, false]);
}

// --- spans: a single date covers its unit; a span runs to the start of its end date ---
{
  const [s, e] = span(months, d(345, 2, 12), null);
  assert.ok(Math.abs(e - s - 1 / 60) < 1e-9);                              // one day
  assert.deepEqual(span(years, { era: "year", year: 10 }, null), [9, 10]); // one year
  const [a, b] = span(months, d(345, 1, 1), d(345, 1, 11));
  assert.ok(Math.abs(b - a - 10 / 60) < 1e-9);                             // to the start of the 11th
}

const item = (key, placeId, start, end = null) => {
  const [from, to] = span(months, start, end);
  const precise = Boolean(start.day && !start.approx && (!end || (end.day && !end.approx)));
  return { key, cardId: "kira", placeId, start, end, from, to, precise, label: key };
};

// --- known bands: merged when the same place overlaps or touches; never mixed with assumed ---
{
  const items = [
    item("a", "varn", d(345, 1, 1), d(345, 1, 10)),
    item("b", "varn", d(345, 1, 10), d(345, 1, 20)),   // touches a: one band
    item("c", "ost", d(345, 2, 5)),
    item("d", "varn", d(345, 2, 20)),
  ];
  const known = bands(items);
  assert.deepEqual(known.map((b) => [b.placeId, b.assumed, b.items.length, b.tint]),
    [["varn", false, 2, 0], ["ost", false, 1, 1], ["varn", false, 1, 0]]);
  const all = bands(items, { assume: true, limit: 2000 });
  assert.deepEqual(all.map((b) => [b.placeId, b.assumed]), [
    ["varn", false], ["varn", true], ["ost", false], ["ost", true], ["varn", false], ["varn", true]]);
  // Assumed bands only fill gaps: none overlaps a known band.
  for (const assumed of all.filter((b) => b.assumed)) {
    for (const k of all.filter((b) => !b.assumed)) assert.ok(!(assumed.from < k.to && k.from < assumed.to));
  }
  assert.equal(all.at(-1).to, 2000);           // up to the limit (a death, or the timeline's end)
  assert.deepEqual(bands([], { assume: true }), []);
}

// --- in two places ---
{
  const two = (a, b) => flagsFor(months, "kira", [a, b], {}).filter((f) => f.kind === "two-places");
  // Spans that only touch at an endpoint: no flag.
  assert.equal(two(item("a", "varn", d(345, 1, 1), d(345, 1, 12)), item("b", "ost", d(345, 1, 12), d(345, 1, 20))).length, 0);
  // The same day, two places: a definite flag.
  const same = two(item("a", "varn", d(345, 1, 12)), item("b", "ost", d(345, 1, 12)));
  assert.deepEqual(same.map((f) => f.certainty), ["definite"]);
  // A year against a day in it (a coarse date): possible.
  assert.deepEqual(two(item("a", "varn", d(345)), item("b", "ost", d(345, 1, 12))).map((f) => f.certainty), ["possible"]);
  // An approximate date: possible.
  assert.deepEqual(two(item("a", "varn", d(345, 1, 12, { approx: true })), item("b", "ost", d(345, 1, 12))).map((f) => f.certainty), ["possible"]);
  // The same place twice, or different days: no flag.
  assert.equal(two(item("a", "varn", d(345, 1, 12)), item("b", "varn", d(345, 1, 12))).length, 0);
  assert.equal(two(item("a", "varn", d(345, 1, 12)), item("b", "ost", d(345, 1, 13))).length, 0);
  // Overlapping spans in two places.
  assert.equal(two(item("a", "varn", d(345, 1, 1), d(345, 1, 20)), item("b", "ost", d(345, 1, 10), d(345, 2, 1))).length, 1);
  // The key names both items, sorted, whichever comes first.
  assert.equal(same[0].key, "two-places|kira|a|b");
  assert.equal(flagKey({ kind: "two-places", cardId: "kira", items: [{ key: "b" }, { key: "a" }] }), "two-places|kira|a|b");
}

// --- before birth, after death ---
{
  const life = { birth: d(300, 2, 1), death: d(360, 1, 15) };
  const flags = (it, l = life) => flagsFor(months, "kira", [it], l).map((f) => [f.kind, f.certainty]);
  assert.deepEqual(flags(item("a", "", d(300, 1, 30))), [["before-birth", "definite"]]);
  assert.deepEqual(flags(item("a", "", d(300, 2, 1))), []);                                 // the day of birth
  assert.deepEqual(flags(item("a", "", d(299))), [["before-birth", "possible"]]);            // a coarse date
  assert.deepEqual(flags(item("a", "", d(300))), []);                                        // the birth year: can't tell
  assert.deepEqual(flags(item("a", "", d(360, 1, 16))), [["after-death", "definite"]]);
  assert.deepEqual(flags(item("a", "", d(350, 1, 1), d(361, 1, 1))), [["after-death", "definite"]]); // a span past death
  assert.deepEqual(flags(item("a", "", d(360, 1, 15))), []);                                // the day of death
  assert.deepEqual(flags(item("a", "", d(361)), { birth: d(300, 2, 1, { approx: true }), death: d(360, 1, 15, { approx: true }) }),
    [["after-death", "possible"]]);
  assert.deepEqual(flags(item("a", "", d(200)), {}), []);                                    // no life known: no flags
}

// --- the readout ---
{
  const kiraItems = [item("scene 4.2", "varn", d(345, 1, 1), d(345, 1, 20)), item("“Siege”", "ost", d(345, 1, 10))];
  const cards = [
    { id: "kira", title: "Kira", birth: d(322, 1, 1), death: null, bands: bands(kiraItems, { assume: true }) },
    { id: "doran", title: "Doran", birth: d(350), death: null, bands: [] },
  ];
  const at = d(345, 1, 5);
  assert.equal(readoutText(months, at, readAt(months, cards, at), titleOf),
    "At 5 Thaw 345 SA: Kira, 23, in Varn (scene 4.2) · Doran, not yet born");
  assert.equal(readoutText(months, d(345, 1, 10), readAt(months, cards, d(345, 1, 10)), titleOf),
    "At 10 Thaw 345 SA: Kira, 23, in Varn (scene 4.2) and in Ost (“Siege”) (two places) · Doran, not yet born");
  assert.equal(readoutText(months, d(345, 2, 25), readAt(months, cards, d(345, 2, 25)), titleOf),
    "At 25 High 345 SA: Kira, 23, in Varn (assumed) · Doran, not yet born");
  const noAssume = [{ ...cards[0], bands: bands(kiraItems) }];
  assert.equal(readoutText(months, d(345, 2, 25), readAt(months, noAssume, d(345, 2, 25)), titleOf),
    "At 25 High 345 SA: Kira, 23, place unknown");
  assert.equal(readoutText(months, at, readAt(months, cards, at, { locations: false }), titleOf),
    "At 5 Thaw 345 SA: Kira, 23 · Doran, not yet born");
  assert.equal(readoutText(months, at, readAt(months, cards, at, { ages: false }), titleOf),
    "At 5 Thaw 345 SA: Kira, in Varn (scene 4.2) · Doran, place unknown");
}

// --- a flag in words ---
{
  const flag = flagsFor(months, "kira", [item("scene 4.2", "varn", d(345, 1, 12)), item("“Siege”", "ost", d(345))], {})[0];
  assert.equal(flagText(months, flag, { titleOf, cardTitle: "Kira" }),
    "Kira: in two places, Varn (scene 4.2, 12 Thaw 345 SA) and Ost (“Siege”, 345 SA). Possible.");
}

// --- dismissals that can go ---
{
  const dismissed = ["two-places|kira|entry:e1|scene:p1:s1", "before-birth|gone|entry:e1", "after-death|kira|entry:e9",
    "two-places|kira|scene:p1:s9|entry:e1", "two-places|kira|scene:p2:s1|entry:e1"];
  const stale = staleDismissals(dismissed, {
    cardExists: (id) => id === "kira", entryIds: new Set(["e1"]), loadedPlans: new Map([["p1", new Set(["s1"])]]),
  });
  // A deleted card, a deleted entry, a scene gone from a loaded plan; a plan not loaded is left alone.
  assert.deepEqual(stale, ["before-birth|gone|entry:e1", "after-death|kira|entry:e9", "two-places|kira|scene:p1:s9|entry:e1"]);
}

console.log("ok");
