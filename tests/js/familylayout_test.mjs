// The relations view's family layout (app/static/js/familylayout.js), under Node:
// who is drawn in which generation, partners side by side, children under their
// couple, sibling order, cards reached twice drawn once with dashed lines, the
// limits, nothing overlapping, and the same result for the same cards. Prints "ok".
import assert from "node:assert/strict";

import { FAMILY_GAP, FAMILY_ROW, familyLayout, familyLineIds, familyPath } from "../../app/static/js/familylayout.js";

const rel = (type, source, target) => ({ type, source, target });
const parent = (a, b) => rel("parent-of", a, b);
const partner = (a, b) => rel("partner-of", a, b);
const width = (id) => 60 + id.length * 7;
const slot = (id) => width(id) + FAMILY_GAP;

function noOverlaps(layout, label) {
  for (const [g, ids] of layout.generations) {
    for (let i = 1; i < ids.length; i++) {
      const [a, b] = [layout.positions.get(ids[i - 1]), layout.positions.get(ids[i])];
      assert.ok(b.x - a.x >= (slot(ids[i - 1]) + slot(ids[i])) / 2 - 1e-6, `${label}: ${ids[i - 1]} and ${ids[i]} overlap in generation ${g}`);
    }
  }
}

// --- one family ---
const dates = { Sib: 1, Kid2: 3, Kid1: 5 };
const edges = [
  parent("Gran", "Pa"), parent("Gramps", "Pa"), partner("Gran", "Gramps"),
  parent("Pa", "Me"), parent("Ma", "Me"), partner("Pa", "Ma"),
  parent("Pa", "Sib"), parent("Ma", "Sib"),
  parent("Pa", "Half"),                                         // Pa's child with someone not recorded
  partner("Me", "Mate"), partner("Me", "Exmate"),
  parent("Me", "Kid1"), parent("Mate", "Kid1"), parent("Me", "Kid2"), parent("Mate", "Kid2"),
  parent("Me", "Kid3"), parent("Exmate", "Kid3"),
  partner("Kid1", "Zed"), parent("Kid1", "Grandkid"), parent("Zed", "Grandkid"),
  rel("ally-of", "Me", "Pa"),                                   // not a family relation: never drawn
];
const layout = familyLayout({ focus: "Me", edges, up: 2, down: 2, titleOf: (id) => id, dateOf: (id) => dates[id], widthOf: width });
const at = (id) => layout.positions.get(id);
const genOf = (id) => at(id)?.gen;

assert.deepEqual([genOf("Gran"), genOf("Gramps"), genOf("Pa"), genOf("Ma")], [-2, -2, -1, -1], "ancestors a row each");
assert.deepEqual(["Me", "Sib", "Half", "Mate", "Exmate"].map(genOf), [0, 0, 0, 0, 0], "the centre row: siblings (half too) and partners");
assert.deepEqual(["Kid1", "Kid2", "Kid3", "Zed"].map(genOf), [1, 1, 1, 1], "children, and a child's partner");
assert.equal(genOf("Grandkid"), 2);
assert.equal(layout.positions.size, 14, "every card once");
for (const id of layout.ids) assert.equal(at(id).y, at(id).gen * FAMILY_ROW, `${id} sits on its row`);
noOverlaps(layout, "one family");

// Partners in order (by title here: no dates): Exmate first, to the right; Mate next, to the left.
assert.ok(at("Exmate").x > at("Me").x && at("Mate").x < at("Me").x, "the first partner to the right, the next to the left");
assert.equal(at("Me").x - at("Mate").x, (slot("Me") + slot("Mate")) / 2, "partners stand next to each other");
assert.ok(at("Sib").x < at("Me").x, "the elder sibling (by World date) comes first");
assert.ok(at("Kid2").x < at("Kid1").x, "children by World date, earliest first");
assert.ok(at("Kid3").x > at("Kid1").x, "the child of the partner on the right hangs on the right");
{
  const left = Math.min(at("Gran").x - slot("Gran") / 2, at("Gramps").x - slot("Gramps") / 2);
  const right = Math.max(at("Gran").x + slot("Gran") / 2, at("Gramps").x + slot("Gramps") / 2);
  assert.equal((left + right) / 2, at("Pa").x, "a card's parents are centred over it");
}

const lines = layout.lines;
const has = (kind, test) => lines.some((l) => l.kind === kind && test(l));
for (const [a, b] of [["Gran", "Gramps"], ["Pa", "Ma"], ["Me", "Mate"], ["Me", "Exmate"], ["Kid1", "Zed"]]) {
  assert.ok(has("partner", (l) => [l.a, l.b].sort().join() === [a, b].sort().join()), `a partner line ${a}–${b}`);
}
const descent = (kid) => lines.filter((l) => l.kind === "descent" && l.kid === kid);
assert.deepEqual(descent("Kid1")[0].anchor.slice().sort(), ["Mate", "Me"], "Kid1 hangs from Me and Mate");
assert.ok(descent("Kid1")[0].coupled, "…from the middle of their partner line");
assert.deepEqual(descent("Half")[0].anchor, ["Pa"], "a half-sibling hangs from the one parent");
assert.deepEqual(descent("Me")[0].anchor.slice().sort(), ["Ma", "Pa"]);
assert.deepEqual(descent("Pa")[0].anchor.slice().sort(), ["Gramps", "Gran"], "the pedigree has its lines");
assert.equal(lines.filter((l) => l.kind === "extra").length, 0, "nothing drawn twice, no dashed lines");
assert.ok(!layout.ids.includes("ally") && lines.every((l) => familyLineIds(l).every((id) => layout.positions.has(id))));
assert.deepEqual(layout.parentsOf("Me").sort(), ["Ma", "Pa"]);
assert.deepEqual(layout.childrenOf("Me").sort(), ["Kid1", "Kid2", "Kid3"]);
assert.deepEqual([layout.up, layout.down], [2, 2]);

// The Outline's nesting.
assert.deepEqual(layout.outline.ancestors.map((a) => [a.id, a.parents.map((p) => p.id).sort()]), [["Ma", []], ["Pa", ["Gramps", "Gran"]]]);
assert.deepEqual(layout.outline.row.map((r) => r.id), ["Sib", "Me", "Half"].sort((a, b) => at(a).x - at(b).x));
assert.deepEqual(layout.outline.row.find((r) => r.id === "Me").partners, ["Mate", "Exmate"]);
assert.deepEqual(layout.outline.descendants.map((d) => d.id), ["Kid2", "Kid1", "Kid3"]);
assert.deepEqual(layout.outline.descendants[1].children.map((d) => d.id), ["Grandkid"]);

// The same cards, the same drawing: edges in another order change nothing.
const again = familyLayout({ focus: "Me", edges: [...edges].reverse(), up: 2, down: 2, titleOf: (id) => id, dateOf: (id) => dates[id], widthOf: width });
assert.deepEqual([...again.positions].sort(), [...layout.positions].sort(), "independent of the edges' order");

// --- the limits ---
{
  const small = familyLayout({ focus: "Me", edges, up: 1, down: 1, widthOf: width });
  assert.ok(!small.positions.has("Gran") && !small.positions.has("Grandkid") && small.positions.has("Kid1") && small.positions.has("Pa"));
  assert.deepEqual([small.up, small.down], [1, 1]);
  noOverlaps(small, "limits");
}

// --- shared ancestry: a card reached twice is drawn once, the extra line dashed ---
{
  const shared = [
    parent("Pa", "Me"), parent("Ma", "Me"), partner("Pa", "Ma"),
    parent("Old", "Pa"), parent("Bee", "Pa"), parent("Old", "Ma"), parent("Cee", "Ma"),
  ];
  const l = familyLayout({ focus: "Me", edges: shared, up: 3, down: 1, widthOf: width });
  assert.equal(l.positions.get("Old").gen, -2);
  assert.equal([...l.positions.keys()].filter((id) => id === "Old").length, 1);
  const extra = l.lines.filter((line) => line.kind === "extra");
  assert.equal(extra.length, 1, "one dashed line");
  assert.deepEqual([extra[0].a, extra[0].b], ["Old", "Pa"], "reached through Ma first (by title), so the line to Pa is the dashed one");
  assert.deepEqual(l.lines.filter((x) => x.kind === "descent" && x.kid === "Pa")[0].anchor, ["Bee"]);
  noOverlaps(l, "shared ancestry");
}

// --- a child of two descendants: under the first, a dashed line from the other ---
{
  const twice = [parent("Me", "A"), parent("Me", "B"), parent("A", "K"), parent("B", "K")];
  const l = familyLayout({ focus: "Me", edges: twice, up: 1, down: 3, widthOf: width });
  assert.equal(l.positions.get("K").gen, 2);
  assert.deepEqual(l.lines.filter((x) => x.kind === "descent" && x.kid === "K").map((x) => x.anchor), [["A"]]);
  assert.ok(l.lines.some((x) => x.kind === "extra" && x.a === "B" && x.b === "K"));
}

// --- a co-parent who isn't a partner stands beside, with no partner line ---
{
  const l = familyLayout({ focus: "Me", edges: [parent("Me", "K"), parent("Other", "K")], up: 1, down: 1, widthOf: width });
  assert.equal(l.positions.get("Other").gen, 0);
  assert.ok(!l.lines.some((x) => x.kind === "partner"));
  const d = l.lines.find((x) => x.kind === "descent");
  assert.equal(d.coupled, false);
  const path = familyPath(d, (id) => l.positions.get(id), () => ({ w: 50, h: 20 }));
  assert.ok(path.d.startsWith("M"), "joined under the two parents");
}

// --- a sibling known only from a sibling relation: beside, with a bracket ---
{
  const l = familyLayout({ focus: "Me", edges: [rel("sibling-of", "X", "Me"), partner("Me", "Y")], up: 2, down: 2, widthOf: width });
  assert.equal(l.positions.get("X").gen, 0);
  assert.ok(l.positions.get("X").x > l.positions.get("Y").x, "after the centre card's unit");
  assert.ok(l.lines.some((x) => x.kind === "bracket" && x.b === "X"));
  assert.ok(!l.lines.some((x) => x.kind === "extra"));
  assert.deepEqual(l.outline.row.map((r) => [r.id, r.bracket]), [["Me", false], ["X", true]]);
}

// --- a half-sibling's other parent: in the parents' row, beside the shared parent ---
{
  const l = familyLayout({ focus: "Me", widthOf: width, edges: [
    parent("Ma", "Me"), parent("Pa", "Me"), partner("Ma", "Pa"), parent("Pa", "Half"), parent("Zed", "Half"), partner("Pa", "Zed")] });
  const x = (id) => l.positions.get(id).x;
  assert.equal(l.positions.get("Zed").gen, -1);
  assert.ok(x("Ma") < x("Pa") && x("Pa") < x("Zed"), "on the outside of the parent they share");
  const d = l.lines.find((line) => line.kind === "descent" && line.kid === "Half");
  assert.deepEqual(d.anchor, ["Pa", "Zed"]);
  assert.ok(d.coupled, "from their partner line");
  assert.ok(x("Half") > x("Me"));
  assert.deepEqual(l.outline.coParents, ["Zed"]);
  assert.deepEqual(l.lines.filter((line) => line.kind === "descent" && line.kid === "Me")[0].anchor, ["Ma", "Pa"]);
  noOverlaps(l, "half-sibling");
}

// --- renamed relations: the pickers' types are read instead ---
{
  const l = familyLayout({ focus: "Me", edges: [rel("mother-of", "Ma", "Me"), rel("wed-to", "Me", "W")], parentType: "mother-of", partnerType: "wed-to", widthOf: width });
  assert.equal(l.positions.get("Ma").gen, -1);
  assert.ok(l.lines.some((x) => x.kind === "partner"));
}

// --- the paths: a couple's child line starts on their partner line ---
{
  const d = descent("Kid1")[0];
  const half = () => ({ w: 40, h: 18 });
  const path = familyPath(d, at, half);
  const mid = (at("Me").x + at("Mate").x) / 2;
  assert.ok(path.d.startsWith(`M${mid},0 L${mid},`), path.d);
  assert.ok(path.d.endsWith(`L${at("Kid1").x},${FAMILY_ROW - 18}`), "ends on the child's top");
  const p = familyPath(lines.find((l) => l.kind === "partner"), at, half);
  assert.equal(p.points.length, 2);
}

// --- a big family stays quick (linear) ---
{
  const big = [];
  let n = 0;
  const kids = (who, depth) => {
    if (depth === 0) return;
    const mate = `m${n++}`;
    big.push(partner(who, mate));
    for (let i = 0; i < 3; i++) {
      const kid = `k${n++}`;
      big.push(parent(who, kid), parent(mate, kid));
      kids(kid, depth - 1);
    }
  };
  kids("root", 5);  // 3^5 children and their partners: about 480 cards
  const start = performance.now();
  const l = familyLayout({ focus: "root", edges: big, up: 6, down: 6, widthOf: width });
  const took = performance.now() - start;
  assert.ok(l.positions.size > 450, `${l.positions.size} cards`);
  noOverlaps(l, "big");
  assert.ok(took < 500, `took ${took} ms`);
}

console.log("ok");
