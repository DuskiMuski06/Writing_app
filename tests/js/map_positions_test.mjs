// Phase 6 characters on a map under Node (map/positions.js: placeFinder, placesOf, followedCards,
// positionsAt, routesFor, eventsOf, stepEvent), run by tests/test_map_keyframes_js.py. Prints "ok" last
// when every check passes; a line starting "KNOWN:" before it marks a suspected bug that is recorded but
// doesn't fail. Expected values are worked out by hand from the rules in the code comments, not taken
// from the code.
//
// The calendar has one era and no months, so year N sits at position N - 1 and a dated item covers
// [N - 1, N) (its whole year).
import assert from "node:assert/strict";
import {
  followedCards, placeFinder, placesOf, positionsAt, routesFor, eventsOf, stepEvent,
} from "../../app/static/js/map/positions.js";

let count = 0;
const tests = [];
const test = (name, fn) => tests.push([name, fn]);
const known = (what, fn) => {
  try { fn(); } catch { console.log(`KNOWN: ${what}`); }
};

const CAL = { eras: [{ id: "era-a", name: "Era A", short: "EA", length: null, counts: "up" }], months: [] };
const year = (n) => ({ era: "era-a", year: n });

// ------------------------------------------------------------------ places on this map

const pin = (item, card, x, y, extra = {}) => ({ kind: "pin", item_id: item, layer_id: "L1", x, y, card_id: card, map_id: "", ...extra });
const area = (item, card, x, y, extra = {}) => ({ kind: "region", item_id: item, layer_id: "L1", x, y, card_id: card, map_id: "", ...extra });
const onMap = (map, card, item, kind = "pin") => ({ map_id: map, card_id: card, kind, item_id: item, x: 0, y: 0 });

test("placeFinder: a pin linked to the card wins over a region, whatever the order", () => {
  for (const here of [[area("r1", "c1", 50, 60), pin("p1", "c1", 10, 20)], [pin("p1", "c1", 10, 20), area("r1", "c1", 50, 60)]]) {
    assert.deepEqual(placeFinder("m0", here)("c1"), { x: 10, y: 20, item: "p1", layer: "L1", via: "", on: "m0" });
  }
});

test("placeFinder: a region's middle is used when there's no pin; the first of a kind wins", () => {
  const find = placeFinder("m0", [area("r1", "c1", 50, 60), area("r2", "c1", 1, 1), pin("p9", "c2", 5, 5)]);
  assert.deepEqual(find("c1"), { x: 50, y: 60, item: "r1", layer: "L1", via: "", on: "m0" });
  assert.deepEqual(find("c2"), { x: 5, y: 5, item: "p9", layer: "L1", via: "", on: "m0" });
});

test("placeFinder: pins with no card link, and unknown cards, give null", () => {
  const find = placeFinder("m0", [pin("p1", "", 1, 1), pin("p2", "c1", 2, 2)]);
  assert.equal(find(""), null);
  assert.equal(find("c9"), null);
});

test("placeFinder: a card on a child map shows at the pin that opens the child", () => {
  const here = [pin("door", "", 30, 40, { map_id: "m1" }), pin("other", "c9", 1, 1)];
  const nested = { parents: { m1: "m0" }, places: [onMap("m1", "c2", "q1")] };
  assert.deepEqual(placeFinder("m0", here, nested)("c2"), { x: 30, y: 40, item: "door", layer: "L1", via: "m1", on: "m1" });
});

test("placeFinder: a card on a grandchild map shows at the pin opening the child on the way", () => {
  const here = [pin("door", "", 30, 40, { map_id: "m1" })];
  const nested = { parents: { m1: "m0", m2: "m1" }, places: [onMap("m2", "c2", "q1")] };
  assert.deepEqual(placeFinder("m0", here, nested)("c2"), { x: 30, y: 40, item: "door", layer: "L1", via: "m1", on: "m2" });
});

test("placeFinder: the door may be a region, and a pin door is preferred", () => {
  const nested = { parents: { m1: "m0" }, places: [onMap("m1", "c2", "q1")] };
  const region = placeFinder("m0", [area("rdoor", "", 7, 8, { map_id: "m1" })], nested)("c2");
  assert.deepEqual(region, { x: 7, y: 8, item: "rdoor", layer: "L1", via: "m1", on: "m1" });
  const both = placeFinder("m0", [area("rdoor", "", 7, 8, { map_id: "m1" }), pin("pdoor", "", 3, 4, { map_id: "m1" })], nested)("c2");
  assert.equal(both.item, "pdoor");
});

test("placeFinder: the shallower map wins when the card is on two", () => {
  const here = [pin("d1", "", 1, 1, { map_id: "m1" })];
  const parents = { m1: "m0", m2: "m1" };
  const deepFirst = { parents, places: [onMap("m2", "c2", "q2"), onMap("m1", "c2", "q1")] };
  const shallowFirst = { parents, places: [onMap("m1", "c2", "q1"), onMap("m2", "c2", "q2")] };
  for (const nested of [deepFirst, shallowFirst]) {
    const found = placeFinder("m0", here, nested)("c2");
    assert.equal(found.on, "m1");
    assert.equal(found.via, "m1");
  }
});

test("placeFinder: at one depth a pin comes before a region", () => {
  const here = [pin("d1", "", 1, 1, { map_id: "m1" }), pin("d3", "", 9, 9, { map_id: "m3" })];
  const parents = { m1: "m0", m3: "m0" };
  const nested = { parents, places: [onMap("m1", "c2", "q1", "region"), onMap("m3", "c2", "q3", "pin")] };
  const found = placeFinder("m0", here, nested)("c2");
  assert.equal(found.on, "m3");
  assert.equal(found.item, "d3");
  // Two of one kind at one depth: the first.
  const same = { parents, places: [onMap("m1", "c2", "q1"), onMap("m3", "c2", "q3")] };
  assert.equal(placeFinder("m0", here, same)("c2").on, "m1");
});

test("placeFinder: a direct place here beats a nested one", () => {
  const here = [pin("p1", "c2", 5, 5), pin("d1", "", 1, 1, { map_id: "m1" })];
  const nested = { parents: { m1: "m0" }, places: [onMap("m1", "c2", "q1")] };
  assert.equal(placeFinder("m0", here, nested)("c2").via, "");
});

test("placeFinder: { missing } when no pin here opens the child", () => {
  const nested = { parents: { m1: "m0", m2: "m1" }, places: [onMap("m2", "c2", "q1")] };
  assert.deepEqual(placeFinder("m0", [pin("p1", "c1", 1, 1)], nested)("c2"), { missing: "m1", on: "m2" });
});

test("placeFinder: null when the card is unrelated to this map", () => {
  const here = [pin("d1", "", 1, 1, { map_id: "m1" })];
  const nested = {
    parents: { m1: "m0", mx: "my", mz: "m0" },
    places: [
      onMap("mx", "c2", "q1"),            // on a map under another map
      onMap("m0", "c3", "q2"),            // on this map itself: not nested
      onMap("m9", "c4", "q3"),            // a map with no known parent
      { map_id: "m1", card_id: "", kind: "pin", item_id: "q4", x: 0, y: 0 },
    ],
  };
  const find = placeFinder("m0", here, nested);
  for (const card of ["c2", "c3", "c4", ""]) assert.equal(find(card), null, card);
  assert.equal(placeFinder("m0", here)("c2"), null);     // no nested data at all
});

test("placeFinder: a loop in the parents does not hang", () => {
  const nested = { parents: { a: "b", b: "a", c: "c" }, places: [onMap("a", "c2", "q1"), onMap("c", "c3", "q2")] };
  const find = placeFinder("m0", [], nested);
  assert.equal(find("c2"), null);
  assert.equal(find("c3"), null);
});

test("placesOf: pins and regions of every layer, a region's point is its bounding box's middle", () => {
  const layers = [
    {
      id: "L1", visible: false,
      pins: [{ id: "p1", x: 1, y: 2, card_id: "c1", map_id: "m1" }, { id: "p2", x: 3, y: 4 }],
      regions: [
        { id: "r1", points: [[0, 0], [10, 0], [10, 4], [0, 4]], card_id: "c2" },
        { id: "r2", points: [] },
        { id: "r3", points: [[2, 2], [8, 2], [5, 10]], map_id: "m2" },
      ],
    },
    { id: "L2" },
  ];
  assert.deepEqual(placesOf(layers), [
    { kind: "pin", item_id: "p1", layer_id: "L1", x: 1, y: 2, card_id: "c1", map_id: "m1" },
    { kind: "pin", item_id: "p2", layer_id: "L1", x: 3, y: 4, card_id: "", map_id: "" },
    { kind: "region", item_id: "r1", layer_id: "L1", x: 5, y: 2, card_id: "c2", map_id: "" },
    { kind: "region", item_id: "r3", layer_id: "L1", x: 5, y: 6, card_id: "", map_id: "m2" },
  ]);
  assert.deepEqual(placesOf(null), []);
  assert.deepEqual(placesOf([]), []);
});

// ------------------------------------------------------------------ who is where

const CARDS = { c1: "Card 1", c2: "Card 2", c3: "Card 3" };
const cardOf = (id) => (CARDS[id] ? { id, title: CARDS[id], fields: {} } : null);
const entry = (id, card, y, place, extra = {}) => ({ id, title: `Entry ${id.slice(1)}`, card_id: card, start: year(y), end: null, place_id: place, ...extra });

// Places: p1 and p4 show at the same point, p2 can't be reached, p3 isn't on this map, p5 is at its own point.
const WHERE = {
  p1: { x: 1, y: 1, item: "i1", layer: "L1", via: "", on: "m0" },
  p4: { x: 1, y: 1, item: "i1", layer: "L1", via: "", on: "m0" },
  p5: { x: 7, y: 7, item: "i5", layer: "L1", via: "", on: "m0" },
  p2: { missing: "m1", on: "m1" },
};
const find = (placeId) => WHERE[placeId] || null;

const follow = (...ids) => ids.map((card_id) => ({ card_id }));

test("followedCards: followed cards with their items and bands; cards that are gone are dropped", () => {
  const data = {
    overlay_cards: follow("c1", "gone", "c2"), overlay_assume: false,
    entries: [entry("e1", "c1", 10, "p1"), entry("e2", "c1", 20, ""), entry("e3", "c2", 10, "p1")],
  };
  const cards = followedCards(CAL, data, [], cardOf);
  assert.deepEqual(cards.map((c) => c.id), ["c1", "c2"]);
  assert.equal(cards[0].title, "Card 1");
  assert.equal(cards[0].birth, null);
  assert.equal(cards[0].death, null);
  assert.equal(cards[0].items.length, 2);                 // the entry with no place is an item but not a band
  assert.equal(cards[0].bands.length, 1);
  assert.deepEqual([cards[0].bands[0].placeId, cards[0].bands[0].from, cards[0].bands[0].to, cards[0].bands[0].assumed], ["p1", 9, 10, false]);
  assert.equal(followedCards(CAL, {}, [], cardOf).length, 0);
  assert.equal(followedCards(CAL, null, [], cardOf).length, 0);
});

test("followedCards: birth and death from the chosen fields; the death ends assumed bands", () => {
  const data = {
    overlay_cards: [{ card_id: "c1", birth: "born", death: "died" }], overlay_assume: true,
    entries: [entry("e1", "c1", 10, "p1")],
  };
  const withFields = (id) => ({ id, title: "Card 1", fields: { born: year(5), died: year(15) } });
  const [card] = followedCards(CAL, data, [], withFields);
  assert.deepEqual(card.birth, year(5));
  assert.deepEqual(card.death, year(15));
  // Known [9, 10); assumed from 10 until the end of the death year, position 15.
  assert.deepEqual(card.bands.map((b) => [b.placeId, b.from, b.to, b.assumed]), [["p1", 9, 10, false], ["p1", 10, 15, true]]);
});

test("positionsAt: here, elsewhere, no-way and unknown", () => {
  const data = {
    overlay_cards: follow("c1", "c2"), overlay_assume: false,
    entries: [entry("e1", "c1", 10, "p1"), entry("e2", "c1", 20, "p2"), entry("e3", "c2", 30, "p3")],
  };
  const cards = followedCards(CAL, data, [], cardOf);
  const states = (y) => positionsAt(CAL, cards, year(y), find).rows.map((r) => [r.card.id, r.state, r.placeId]);
  assert.deepEqual(states(10), [["c1", "here", "p1"], ["c2", "unknown", ""]]);
  assert.deepEqual(states(20), [["c1", "no-way", "p2"], ["c2", "unknown", ""]]);
  assert.deepEqual(states(30), [["c1", "unknown", ""], ["c2", "elsewhere", "p3"]]);
  assert.deepEqual(states(15), [["c1", "unknown", ""], ["c2", "unknown", ""]]);     // nothing known, nothing assumed
  const none = positionsAt(CAL, cards, null, find);
  assert.deepEqual(none.rows.map((r) => r.state), ["unknown", "unknown"]);
  assert.deepEqual(none.groups, []);
  const row = positionsAt(CAL, cards, year(10), find).rows[0];
  assert.equal(row.assumed, false);
  assert.equal(row.twoPlaces, false);
  assert.deepEqual(row.where, WHERE.p1);
  assert.equal(positionsAt(CAL, cards, year(20), find).rows[0].where.missing, "m1");
  assert.equal(positionsAt(CAL, cards, year(30), find).rows[1].where, null);
  // Only "here" rows are on a badge.
  assert.deepEqual(positionsAt(CAL, cards, year(20), find).groups, []);
});

test("positionsAt: with 'stays where last known' a gap is here, assumed", () => {
  const data = {
    overlay_cards: follow("c1"), overlay_assume: true,
    entries: [entry("e1", "c1", 10, "p1"), entry("e2", "c1", 20, "p2")],
  };
  const cards = followedCards(CAL, data, [], cardOf);
  const { rows, groups } = positionsAt(CAL, cards, year(15), find);
  assert.equal(rows[0].state, "here");
  assert.equal(rows[0].assumed, true);
  assert.equal(rows[0].placeId, "p1");
  assert.equal(groups.length, 1);
  // Known beats assumed, and after the last known place the card stays there.
  assert.equal(positionsAt(CAL, cards, year(10), find).rows[0].assumed, false);
  const later = positionsAt(CAL, cards, year(40), find).rows[0];
  assert.deepEqual([later.state, later.placeId, later.assumed], ["no-way", "p2", true]);
});

test("positionsAt: alive, unborn and dead from the birth and death fields", () => {
  const data = {
    overlay_cards: [{ card_id: "c1", birth: "born", death: "died" }], overlay_assume: true,
    entries: [entry("e1", "c1", 10, "p1")],
  };
  const withFields = (id) => ({ id, title: "Card 1", fields: { born: year(5), died: year(15) } });
  const cards = followedCards(CAL, data, [], withFields);
  const at = (y) => positionsAt(CAL, cards, year(y), find);
  assert.equal(at(3).rows[0].state, "unborn");
  assert.equal(at(10).rows[0].state, "here");
  assert.equal(at(20).rows[0].state, "dead");
  assert.deepEqual(at(3).groups, []);
  assert.deepEqual(at(20).groups, []);
});

test("positionsAt: two cards at one pin make one group of two rows; another pin another group", () => {
  const data = {
    overlay_cards: follow("c1", "c2", "c3"), overlay_assume: false,
    entries: [entry("e1", "c1", 10, "p1"), entry("e2", "c2", 10, "p4"), entry("e3", "c3", 10, "p5")],
  };
  const cards = followedCards(CAL, data, [], cardOf);
  const { rows, groups } = positionsAt(CAL, cards, year(10), find);
  assert.equal(rows.length, 3);
  assert.equal(groups.length, 2);
  assert.deepEqual(groups[0].rows.map((r) => r.card.id), ["c1", "c2"]);
  assert.deepEqual([groups[0].x, groups[0].y, groups[0].item, groups[0].layer], [1, 1, "i1", "L1"]);
  assert.deepEqual(groups[1].rows.map((r) => r.card.id), ["c3"]);
  assert.deepEqual([groups[1].x, groups[1].y, groups[1].item], [7, 7, "i5"]);
});

test("positionsAt: a card in two known places at once is flagged, and the first shows", () => {
  const data = {
    overlay_cards: follow("c1"), overlay_assume: false,
    entries: [entry("e1", "c1", 10, "p5"), entry("e2", "c1", 10, "p1")],
  };
  const cards = followedCards(CAL, data, [], cardOf);
  const [row] = positionsAt(CAL, cards, year(10), find).rows;
  assert.equal(row.twoPlaces, true);
  assert.equal(row.placeId, "p5");           // items sort by key: entry:e1 first
  assert.equal(row.state, "here");
});

// A routes case: Card 1 goes p1, p2 (unreachable), p5, p1; Card 2 stays at one point under two places;
// Card 3 has one stop only.
const ROUTE_DATA = {
  overlay_cards: follow("c1", "c2", "c3"), overlay_assume: true,
  entries: [
    entry("e1", "c1", 10, "p1"), entry("e2", "c1", 20, "p2"), entry("e3", "c1", 30, "p5"), entry("e4", "c1", 40, "p1"),
    entry("e5", "c2", 10, "p1"), entry("e6", "c2", 11, "p4"), entry("e7", "c2", 20, "p5"),
    entry("e8", "c3", 10, "p1"), entry("e9", "c3", 20, "p3"), entry("e10", "c3", 30, "p4"),
  ],
};

test("routesFor: known places in time order; unreachable ones skipped; same point collapses", () => {
  const cards = followedCards(CAL, ROUTE_DATA, [], cardOf);
  const routes = routesFor(cards, find);
  assert.deepEqual(routes.map((r) => r.card.id), ["c1", "c2"]);
  // Card 1: p1 [9,10), (p2 skipped), p5 [29,30), p1 [39,40): three stops, the same point twice but not in a row.
  assert.deepEqual(routes[0].stops, [
    { x: 1, y: 1, from: 9, to: 10, placeId: "p1" },
    { x: 7, y: 7, from: 29, to: 30, placeId: "p5" },
    { x: 1, y: 1, from: 39, to: 40, placeId: "p1" },
  ]);
  // Card 2: p1 [9,10) and p4 [10,11) are one point: one stop from 9 to 11, then p5.
  assert.deepEqual(routes[1].stops, [
    { x: 1, y: 1, from: 9, to: 11, placeId: "p1" },
    { x: 7, y: 7, from: 19, to: 20, placeId: "p5" },
  ]);
});

test("routesFor: assumed bands are not stops; fewer than two stops is no route", () => {
  const cards = followedCards(CAL, ROUTE_DATA, [], cardOf);
  // Card 3: p1 [9,10), p3 (not on this map: skipped), p4 [29,30) is the same point as p1 after the skip.
  assert.ok(cards[2].bands.some((b) => b.assumed));
  assert.equal(routesFor(cards, find).some((r) => r.card.id === "c3"), false);
  assert.deepEqual(routesFor([], find), []);
  // Only assumed time: no stops at all.
  const assumedOnly = [{ id: "c9", bands: [{ placeId: "p1", from: 0, to: 5, assumed: true }, { placeId: "p5", from: 5, to: 9, assumed: true }] }];
  assert.deepEqual(routesFor(assumedOnly, find), []);
});

// ------------------------------------------------------------------ events

const PLANS = [{
  id: "pl1", title: "Plan 1",
  data: { chapters: [{ scenes: [{ id: "s1", start: year(12), pov: "c1", cards: ["c2"], place: "p1" }, { id: "s2", pov: "c1", place: "p1" }] }] },
}];
const EVENT_DATA = {
  overlay_cards: follow("c1", "c2"), overlay_assume: false,
  entries: [
    entry("e1", "c1", 10, "p1"), entry("e2", "c1", 20, "p2"), entry("e7", "c2", 10, "p1"),
    { id: "e8", title: "Entry 8", card_id: "c1", start: null, end: null, place_id: "p1" },
    { id: "e9", title: "Entry 9", card_id: "c1", start: { era: "nope", year: 3 }, end: null, place_id: "p1" },
  ],
};
const KEYFRAMES = [
  { id: "k2", date: year(20) }, { id: "k1", date: year(10) }, { id: "kx", date: { era: "nope", year: 1 } },
];

test("eventsOf: entries, scenes and keyframes in time order, one per date and kind", () => {
  const cards = followedCards(CAL, EVENT_DATA, PLANS, cardOf);
  const events = eventsOf(CAL, EVENT_DATA, cards, KEYFRAMES);
  assert.deepEqual(events.map((e) => [e.at, e.kind, e.id]), [
    [9, "entry", "e1"],            // e7 is the same date and kind: dropped (e1 sorts first)
    [9, "keyframe", "k1"],         // same date, another kind: kept, after "entry"
    [11, "scene", "scene:pl1:s1"], // Card 1 and Card 2 are both in the scene: one event; the scene with no date isn't one
    [19, "entry", "e2"],
    [19, "keyframe", "k2"],
  ]);
  assert.equal(events[0].label, "Entry 1");
  assert.deepEqual(events[0].date, year(10));
  assert.equal(events[1].label, "Keyframe");
  assert.deepEqual(events[1].date, year(10));
  assert.equal(events[2].label, "scene 1.1");
  assert.deepEqual(events[2].date, year(12));
});

test("eventsOf: nothing at all", () => {
  assert.deepEqual(eventsOf(CAL, null, [], []), []);
  assert.deepEqual(eventsOf(CAL, {}, [], []), []);
});

test("stepEvent: forward and back, and at the ends", () => {
  const events = [{ at: 1 }, { at: 3 }, { at: 5 }];
  assert.equal(stepEvent(events, 3, 1).at, 5);
  assert.equal(stepEvent(events, 4, 1).at, 5);
  assert.equal(stepEvent(events, 0, 1).at, 1);
  assert.equal(stepEvent(events, 5, 1), null);
  assert.equal(stepEvent(events, 9, 1), null);
  assert.equal(stepEvent(events, null, 1).at, 1);       // no date chosen: the first
  assert.equal(stepEvent(events, 3, -1).at, 1);
  assert.equal(stepEvent(events, 4, -1).at, 3);
  assert.equal(stepEvent(events, 9, -1).at, 5);
  assert.equal(stepEvent(events, 1, -1), null);
  assert.equal(stepEvent(events, 0, -1), null);
  assert.equal(stepEvent(events, null, -1), null);
  assert.equal(stepEvent([], 3, 1), null);
  assert.equal(stepEvent([], 3, -1), null);
  // A hair off a date is that date.
  assert.equal(stepEvent(events, 3 + 1e-12, 1).at, 5);
  assert.equal(stepEvent(events, 3 - 1e-12, 1).at, 5);
  assert.equal(stepEvent(events, 3 + 1e-12, -1).at, 1);
  assert.equal(stepEvent(events, 3 - 1e-12, -1).at, 1);
});

test("stepEvent: events on one date are stepped over together", () => {
  const cards = followedCards(CAL, EVENT_DATA, PLANS, cardOf);
  const events = eventsOf(CAL, EVENT_DATA, cards, KEYFRAMES);
  assert.equal(stepEvent(events, 5, 1).at, 9);
  assert.equal(stepEvent(events, 9, 1).at, 11);
  assert.equal(stepEvent(events, 11, -1).at, 9);
  assert.equal(stepEvent(events, 9, -1), null);
  assert.equal(stepEvent(events, 19, 1), null);
});

// ------------------------------------------------------------------ run

const started = Date.now();
for (const [name, fn] of tests) {
  try {
    await fn();
    count += 1;
  } catch (error) {
    console.error(`FAILED: ${name}`);
    throw error;
  }
}
console.error(`${count} tests in ${Date.now() - started} ms`);
console.log("ok");
