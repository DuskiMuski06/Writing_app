// The several-windows helpers (windowlayouts.js), run by tests/test_windowlayouts_js.py
// under Node. Prints "ok" when every check passes.
import assert from "node:assert/strict";
import {
  KEEP_MS, KEEP_CLOSED, stamp, chooseLayout, staleEntries, lowestFree, windowName,
} from "../../app/static/js/windowlayouts.js";

const entry = (windowId, saved, closed) => ({ windowId, state: { saved, closed } });

// --- stamp ---
{
  assert.equal(stamp(entry("w-a", 100, 200)), 200);
  assert.equal(stamp(entry("w-a", 100, null)), 100);
  assert.equal(stamp(entry("w-a", null, null)), 0);
  assert.equal(stamp({ windowId: "w-a", state: {} }), 0);
  assert.equal(stamp({ windowId: "w-a" }), 0);
  assert.equal(stamp(undefined), 0);
}

// --- chooseLayout ---
{
  const a = entry("w-a", 100, null);
  const b = entry("w-b", 500, null);
  const c = entry("w-c", 300, 900);
  // own entry wins, even with others open and even if older
  assert.equal(chooseLayout([b, a, c], { ownId: "w-a" }), a);
  assert.equal(chooseLayout([b, a, c], { ownId: "w-a", othersOpen: true, liveIds: ["w-b"] }), a);
  // no own entry, another window open: nothing
  assert.equal(chooseLayout([b, c], { ownId: "w-a", othersOpen: true }), null);
  // otherwise the newest entry by stamp (closed beats saved)
  assert.equal(chooseLayout([a, b, c], { ownId: "w-x" }), c);
  assert.equal(chooseLayout([a, b], { ownId: "w-x" }), b);
  // live entries are skipped even if newest
  assert.equal(chooseLayout([a, b, c], { ownId: "w-x", liveIds: ["w-c"] }), b);
  assert.equal(chooseLayout([a, b, c], { ownId: "w-x", liveIds: ["w-c", "w-b"] }), a);
  assert.equal(chooseLayout([a, b], { ownId: "w-x", liveIds: ["w-a", "w-b"] }), null);
  // empty
  assert.equal(chooseLayout([], { ownId: "w-a" }), null);
  // a stamp-0 entry is chosen only when nothing else qualifies
  const legacy = { windowId: "legacy", state: {} };
  assert.equal(chooseLayout([legacy, a], { ownId: "w-x" }), a);
  assert.equal(chooseLayout([a, legacy], { ownId: "w-x" }), a);
  assert.equal(chooseLayout([legacy, a], { ownId: "w-x", liveIds: ["w-a"] }), legacy);
  assert.equal(chooseLayout([legacy], { ownId: "w-x" }), legacy);
}

// --- staleEntries ---
{
  const now = 10_000_000_000_000;
  // older than KEEP_MS are returned
  const fresh = entry("w-new", now - 1000, null);
  const old1 = entry("w-old1", now - KEEP_MS - 1, null);
  const old2 = entry("w-old2", 100, now - KEEP_MS - 5000);
  assert.deepEqual(staleEntries([fresh, old1, old2], { now }).sort(), ["w-old1", "w-old2"]);
  // exactly KEEP_MS old is still kept
  assert.deepEqual(staleEntries([entry("w-edge", now - KEEP_MS, null)], { now }), []);
  // beyond the newest KEEP_CLOSED, the oldest go
  const recent = [];
  for (let i = 1; i <= 10; i += 1) recent.push(entry(`w-${i}`, null, now - i * 1000));
  const shuffled = [recent[4], recent[9], recent[0], recent[7], recent[2], recent[8], recent[1], recent[6], recent[3], recent[5]];
  assert.equal(KEEP_CLOSED, 8);
  assert.deepEqual(staleEntries(shuffled, { now }).sort(), ["w-10", "w-9"]);
  assert.deepEqual(staleEntries(recent.slice(0, KEEP_CLOSED), { now }), []);
  // keepIds are never returned, even when old, and do not count against the cap
  assert.deepEqual(staleEntries([old1, old2, fresh], { now, keepIds: ["w-old1"] }), ["w-old2"]);
  assert.deepEqual(staleEntries(recent, { now, keepIds: ["w-1", "w-2"] }), []);
  assert.deepEqual(staleEntries(recent, { now, keepIds: ["w-10"] }).sort(), ["w-9"]);
  // the result is a list of windowIds
  assert.ok(staleEntries([old1], { now }).every((id) => typeof id === "string"));
  assert.deepEqual(staleEntries([], { now }), []);
}

// --- lowestFree ---
{
  assert.equal(lowestFree([]), 1);
  assert.equal(lowestFree([1, 2, 3]), 4);
  assert.equal(lowestFree([2, 3]), 1);
  assert.equal(lowestFree([1, 3]), 2);
}

// --- windowName ---
{
  assert.equal(windowName({}), "New tab");
  assert.equal(windowName(), "New tab");
  assert.equal(windowName({ active: "", count: 3 }), "New tab");
  assert.equal(windowName({ active: "Card 0001", count: 1 }), "Card 0001");
  assert.equal(windowName({ active: "Card 0001", count: 3 }), "Card 0001 and 2 more");
  assert.equal(windowName({ active: "Card 0001", count: 0 }), "Card 0001");
}

console.log("ok");
