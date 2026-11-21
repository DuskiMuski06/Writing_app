// app/static/js/cardtext.js and cardrefs.js under Node. Without arguments: checks
// them on a few cards and prints "ok". With a JSON file of { cards, types } (as
// tests/test_card_blocks_js.py writes it): prints, per card, its places, text parts
// and references as JSON, for comparing with the Python twins.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { blocks, blockParts, textParts, places, cardText, firstText } from "../../app/static/js/cardtext.js";
import { isRef, refIds, typedValues, references, expandTypes, typeAllowed } from "../../app/static/js/cardrefs.js";

const TITLES = { c1: "zub" };

if (process.argv[2]) {
  const { cards, types } = JSON.parse(readFileSync(process.argv[2], "utf8"));
  const out = cards.map((card, i) => ({
    places: places(card, TITLES),
    parts: textParts(card, TITLES).map((p) => [p.blockId, p.slot, p.kind, p.label, p.text, p.heading]),
    text: cardText(card, TITLES),
    refs: references(card, types[i]).map((r) => [r.row, r.key, r.label, r.target, r.custom, r.index]),
  }));
  console.log(JSON.stringify(out));
  process.exit(0);
}

const text = (id, title, body) => ({ id, kind: "text", title, show_title: Boolean(title), data: { body } });
const card = (body, extra = {}) => ({ id: "x", body: body.map((blks, i) => ({ id: `r${i}`, blocks: blks, widths: [] })), ...extra });

// blocks / textParts / places / cardText
{
  const c = card([[text("a", "plok", "zub"), text("b", "", "vend")], [text("c", "", "")]]);
  assert.deepEqual(blocks(c).map((b) => b.id), ["a", "b", "c"]);
  assert.deepEqual(places(c), [["plok", "plok"], ["plok", "zub"], ["Section", "vend"], ["Section", ""]]);
  assert.equal(textParts(c)[0].heading, true);
  assert.equal(cardText(c), "plok\n\nzub\n\nvend");
  assert.deepEqual(blocks(null), []);
  assert.deepEqual(blocks({}), []);
}
// other kinds
{
  const c = card([[
    { id: "n", kind: "note", title: "", data: { body: "zub" } },
    { id: "s", kind: "stats", title: "", data: { rows: [{ id: "1", label: "plok", value: 3 }, { id: "2", label: "vend", value: "zub" }, { id: "3", label: "", value: true }] } },
    { id: "v", kind: "conversation", title: "", data: { lines: [{ id: "1", speaker_name: "plok", text: "zub" }, { id: "2", speaker_card_id: "c1", text: "vend" }] } },
    { id: "m", kind: "media", title: "", data: { images: [{ image_id: "i1", caption: "zub" }] } },
    { id: "e", kind: "embed", title: "plok", data: {} },
    { id: "q", kind: "unknown", title: "", data: { body: "zub" } },
  ]]);
  assert.deepEqual(places(c, TITLES).map((p) => p[1]), ["zub", "plok: 3", "vend: zub", "", "plok: zub", "zub: vend", "zub", "plok"]);
  assert.deepEqual(places(c).map((p) => p[1]).slice(5, 6), ["vend"]);
  assert.equal(textParts(c).find((p) => p.kind === "unknown"), undefined);
  assert.equal(blockParts(c.body[0].blocks[5]).length, 0);
}
// raw pre-schema-3 sections
{
  const raw = { sections: [{ id: "a", heading: "plok", body: "zub" }, { id: "b", heading: "", body: "vend" }] };
  assert.deepEqual(blocks(raw).map((b) => [b.id, b.kind]), [["a", "text"], ["b", "text"]]);
  assert.deepEqual(places(raw), [["plok", "plok"], ["plok", "zub"], ["Section", "vend"]]);
  assert.deepEqual(firstText(raw), { blockId: "a", title: "plok", text: "zub" });
}
// firstText
{
  assert.equal(firstText(card([[text("a", "plok", "  ")]])), null);
  assert.deepEqual(firstText(card([[text("a", "", "")], [text("b", "", "zub")]])), { blockId: "b", title: "", text: "zub" });
}
// cardrefs
{
  assert.ok(isRef("card_ref") && isRef("card_refs") && !isRef("text"));
  assert.deepEqual(refIds("card_ref", "a"), ["a"]);
  assert.deepEqual(refIds("card_ref", ""), []);
  assert.deepEqual(refIds("card_refs", ["a", "", "b", "a", 3]), ["a", "b"]);
  assert.deepEqual(refIds("card_refs", "a"), ["a"]);
  assert.deepEqual(refIds("text", "a"), []);
  const type = { id: "t", fields: [{ key: "k", label: "vend", kind: "card_refs" }, { key: "j", label: "zub", kind: "text" }] };
  const c = { fields: { k: ["a", "b"], j: "a" }, custom_properties: [{ id: "p", label: "plok", kind: "card_ref", value: "c" }, { id: "q", label: "x", value: "a" }] };
  assert.equal(typedValues(c, type).length, 4);
  assert.deepEqual(references(c, type).map((r) => [r.row, r.target, r.index, r.custom]),
    [["f:k", "a", 0, false], ["f:k", "b", 1, false], ["c:p", "c", 0, true]]);
  const types = [{ id: "a" }, { id: "b", parent: "a" }, { id: "c" }];
  assert.deepEqual([...expandTypes(types, ["a"])].sort(), ["a", "b"]);
  assert.ok(typeAllowed(types, "b", ["a"]) && !typeAllowed(types, "c", ["a"]) && typeAllowed(types, "c", []));
}
console.log("ok");
