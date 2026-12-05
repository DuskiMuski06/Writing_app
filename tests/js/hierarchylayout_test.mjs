// The relations view's hierarchy layout (app/static/js/hierarchylayout.js), under
// Node: the chain up and the tree below, centring, a card under several groups,
// loops, collapsing and its counts, reversed relations, nothing overlapping, and
// speed. Prints "ok".
import assert from "node:assert/strict";

import { HIERARCHY_GAP, HIERARCHY_ROW, hierarchyLayout } from "../../app/static/js/hierarchylayout.js";

const member = (card, group) => ({ type: "member-of", source: card, target: group });
const width = (id) => 60 + id.length * 7;
const slot = (id) => width(id) + HIERARCHY_GAP;
const lay = (focus, edges, more = {}) => hierarchyLayout({ focus, edges, widthOf: width, ...more });

function noOverlaps(layout, label) {
  for (const [level, ids] of layout.rows) {
    for (let i = 1; i < ids.length; i++) {
      const [a, b] = [layout.positions.get(ids[i - 1]), layout.positions.get(ids[i])];
      assert.ok(b.x - a.x >= (slot(ids[i - 1]) + slot(ids[i])) / 2 - 1e-6, `${label}: ${ids[i - 1]} and ${ids[i]} overlap on level ${level}`);
    }
  }
}

// --- an order: the chain up and the tree below ---
const edges = [
  member("Realm", "Empire"),
  member("Guild", "Realm"), member("Court", "Realm"),
  member("Alder", "Guild"), member("Birch", "Guild"), member("Cedar", "Guild"),
  member("Smiths", "Alder"), member("Masons", "Alder"),
  member("Page", "Court"),
  { type: "ally-of", source: "Guild", target: "Court" },  // another relation: never drawn
];
const tree = lay("Guild", edges);
const at = (id) => tree.positions.get(id);
assert.deepEqual(tree.chain, ["Empire", "Realm", "Guild"]);
assert.equal(at("Guild").y, 0);
assert.equal(at("Realm").y, -HIERARCHY_ROW);
assert.equal(at("Empire").y, -2 * HIERARCHY_ROW);
assert.equal(at("Realm").x, at("Guild").x, "the chain stands in a column over the centre card");
assert.equal(at("Court"), undefined, "the chain's other members aren't drawn");
assert.equal(at("Page"), undefined);
assert.deepEqual(tree.rows.get(1), ["Alder", "Birch", "Cedar"], "children in title order, left to right");
assert.deepEqual(tree.rows.get(2), ["Masons", "Smiths"]);
assert.equal(at("Alder").y, HIERARCHY_ROW);
const mid = (ids) => (Math.min(...ids.map((id) => at(id).x)) + Math.max(...ids.map((id) => at(id).x))) / 2;
assert.ok(Math.abs(at("Guild").x - mid(["Alder", "Birch", "Cedar"])) < 1e-6, "the parent centred over its children");
assert.ok(Math.abs(at("Alder").x - mid(["Masons", "Smiths"])) < 1e-6);
noOverlaps(tree, "order");
assert.equal(tree.lines.length, 2 + 5, "one line per card below its place, and the chain's");
assert.ok(tree.lines.every((line) => line.kind === "descent"));
assert.deepEqual(tree.lines.find((line) => line.kid === "Smiths").anchor, ["Alder"]);
assert.equal(tree.countBelow("Guild"), 5);
assert.equal(tree.countBelow("Alder"), 2);
assert.equal(tree.countBelow("Realm"), 0, "the chain counts nothing (its other branches aren't drawn)");
assert.equal(tree.parentOf("Guild"), "Realm");
assert.equal(tree.parentOf("Empire"), undefined);
assert.equal(tree.parentOf("Smiths"), "Alder");
assert.deepEqual(tree.childrenOf("Realm"), ["Guild"]);
assert.deepEqual(tree.childrenOf("Guild"), ["Alder", "Birch", "Cedar"]);
assert.deepEqual(tree.levels, { up: 2, down: 2 });
assert.deepEqual(tree.outline.chain, ["Empire", "Realm"]);
assert.deepEqual(tree.outline.tree.children.map((c) => [c.id, c.count]), [["Alder", 2], ["Birch", 0], ["Cedar", 0]]);
assert.equal(tree.cycles.size, 0);
// The same cards, given in another order, lay out the same.
const again = lay("Guild", [...edges].reverse());
for (const [id, p] of tree.positions) assert.deepEqual(again.positions.get(id), p, id);

// --- collapsing ---
const shut = lay("Guild", edges, { collapsed: new Set(["Alder", "Birch"]) });
assert.equal(shut.positions.get("Smiths"), undefined, "a collapsed card hides what's below it");
assert.ok(shut.positions.get("Alder"));
assert.equal(shut.countBelow("Alder"), 2, "and still says how many");
assert.equal(shut.outline.tree.children[0].collapsed, true);
assert.equal(shut.outline.tree.children[1].collapsed, false, "a card with nothing below isn't collapsed");
assert.deepEqual(shut.childrenOf("Alder"), []);
assert.ok(shut.positions.get("Cedar").x - shut.positions.get("Alder").x < at("Cedar").x - at("Alder").x, "it narrows");
noOverlaps(shut, "collapsed");
const top = lay("Guild", edges, { collapsed: new Set(["Guild"]) });
assert.deepEqual([...top.positions.keys()].sort(), ["Empire", "Guild", "Realm"]);

// --- a card under several groups: under the first by title, dashed to the others ---
const shared = lay("Top", [
  member("Bravo", "Top"), member("Alpha", "Top"),
  member("Both", "Bravo"), member("Both", "Alpha"),
  member("Deep", "Both"), member("Deep", "Top"),  // reached at level 1 from Top, also under Both
]);
assert.equal(shared.parentOf("Both"), "Alpha");
assert.equal(shared.parentOf("Deep"), "Top", "its place is at its least depth");
const extras = shared.lines.filter((line) => line.kind === "extra");
assert.deepEqual(extras.map((line) => [line.a, line.b, line.loop]).sort(), [["Both", "Deep", false], ["Bravo", "Both", false]]);
assert.equal(new Set(shared.ids).size, shared.ids.length, "each card drawn once");
noOverlaps(shared, "shared");

// --- loops ---
const loop = lay("A", [member("B", "A"), member("C", "B"), member("A", "C")]);
assert.deepEqual(loop.chain, ["B", "C", "A"], "the chain stops where it comes round");
assert.ok(loop.cycles.has("A") && loop.cycles.has("B"));
assert.equal(loop.ids.length, 3);
const closing = loop.lines.filter((line) => line.kind === "extra");
assert.equal(closing.length, 1);
assert.equal(closing[0].loop, true);
const down = lay("X", [member("Y", "X"), member("Z", "Y"), member("Y", "Z")]);  // a loop below the centre
assert.ok(down.cycles.has("Y") && down.cycles.has("Z"));
assert.ok(down.lines.some((line) => line.kind === "extra" && line.loop && line.a === "Z" && line.b === "Y"));
const hidden = lay("X", [member("Y", "X"), member("Z", "Y"), member("Y", "Z")], { collapsed: new Set(["Y"]) });
assert.ok(hidden.cycles.has("Y") && hidden.cycles.has("Z"), "a loop in a folded branch is still found");
assert.ok(!hidden.lines.some((line) => line.kind === "extra"), "but no line to a card not drawn");
const self = lay("S", [member("S", "S"), member("T", "S")]);
assert.deepEqual([...self.positions.keys()].sort(), ["S", "T"], "a card in itself is ignored");
// A second, higher container in the chain is no loop.
const higher = lay("Low", [member("Low", "Mid"), member("Mid", "Top"), member("Low", "Top")]);
assert.deepEqual(higher.chain, ["Top", "Mid", "Low"], "the first container by title, then its");
assert.ok(higher.lines.some((line) => line.kind === "extra" && line.a === "Top" && line.b === "Low" && !line.loop));
assert.equal(higher.cycles.size, 0);

// --- reversed: a relation that points down ---
const owns = (owner, thing) => ({ type: "owns", source: owner, target: thing });
const kept = lay("Lord", [owns("King", "Lord"), owns("Lord", "Keep"), owns("Lord", "Mill")], { type: "owns", reverse: true });
assert.deepEqual(kept.chain, ["King", "Lord"]);
assert.deepEqual(kept.rows.get(1), ["Keep", "Mill"]);

// --- nothing related ---
const alone = lay("Solo", edges);
assert.deepEqual([...alone.positions.keys()], ["Solo"]);
assert.deepEqual(alone.lines, []);

// --- speed: a wide, deep tree of about 2,000 cards ---
const many = [];
let n = 0;
const grow = (id, level) => {
  if (level === 5) return;
  for (let i = 0; i < 4 + (level % 3); i++) {
    const kid = `n${++n}`;
    many.push(member(kid, id));
    grow(kid, level + 1);
  }
};
grow("root", 0);
for (let i = 1; i < n; i += 37) many.push(member(`n${i}`, `n${i + 5}`));  // some second groups
const t = performance.now();
const big = lay("root", many);
const took = performance.now() - t;
assert.ok(big.ids.length > 1500, `${big.ids.length} cards`);
assert.ok(took < 500, `${took.toFixed(0)} ms`);
noOverlaps(big, "big");

console.log("ok");
