// Phase 1 of the maps-performance job, under Node: the virtual list's arithmetic,
// the graph's line clipping, and the layout worker giving the very positions the
// page's own layout gives. Prints "ok".
import assert from "node:assert/strict";

import { forceLayout, forceSteps } from "../../app/static/js/graphlayout.js";
import { rowOffsets, rowsBetween } from "../../app/static/js/virtuallist.js";

// --- virtuallist.js ---
{
  const heights = [36, 40, 36, 36, 40];
  const offsets = rowOffsets(heights.length, (i) => heights[i], 1);
  assert.deepEqual([...offsets], [0, 37, 78, 115, 152, 192], "tops, with a gap between rows and none after the last");
  assert.equal(rowsBetween(offsets, -50, 0), null, "wholly above");
  assert.equal(rowsBetween(offsets, 192, 300), null, "wholly below");
  assert.deepEqual(rowsBetween(offsets, 0, 1), [0, 0]);
  assert.deepEqual(rowsBetween(offsets, 36.5, 37), [0, 0], "in the gap after row 0: the row above it");
  assert.deepEqual(rowsBetween(offsets, 37, 78), [1, 1], "the end is exclusive");
  assert.deepEqual(rowsBetween(offsets, 37, 78.5), [1, 2]);
  assert.deepEqual(rowsBetween(offsets, -1000, 1000), [0, 4]);
  assert.deepEqual(rowsBetween(offsets, 191, 500), [4, 4]);
  assert.equal(rowsBetween(rowOffsets(0, () => 36), 0, 100), null, "an empty list");

  // Against a plain scan, on random row heights and ranges.
  let seed = 12345;
  const random = () => {
    seed = (seed * 1664525 + 1013904223) >>> 0;
    return seed / 4294967296;
  };
  for (let round = 0; round < 300; round += 1) {
    const count = 1 + Math.floor(random() * 60);
    const sizes = Array.from({ length: count }, () => (random() < 0.3 ? 40 : 36));
    const gap = round % 3;
    const tops = rowOffsets(count, (i) => sizes[i], gap);
    const from = random() * tops[count] * 1.4 - tops[count] * 0.2;
    const to = from + random() * 400;
    // A row is in [from, to) when it starts before `to` and the next row starts
    // after `from` (so the gap under a row counts as that row's).
    const wanted = [];
    for (let i = 0; i < count; i += 1) {
      const end = i === count - 1 ? tops[count] : tops[i + 1];
      if (tops[i] < to && end > from) wanted.push(i);
    }
    const got = rowsBetween(tops, from, to);
    if (!wanted.length) {
      assert.ok(got === null || (to > 0 && from < tops[count]), `round ${round}: nothing expected`);
    } else {
      assert.deepEqual(got, [wanted[0], wanted.at(-1)], `round ${round}: ${from}..${to}`);
    }
  }
}

// --- the graph's layout: in one go, in steps, and in the worker ---
{
  const ids = Array.from({ length: 140 }, (_, i) => `card-${String(i).padStart(4, "0")}`);
  const edges = [];
  for (let i = 0; i < ids.length; i += 1) {
    edges.push({ source: ids[i], target: ids[(i * 7 + 3) % ids.length] });
    if (i % 3 === 0) edges.push({ source: ids[i], target: ids[(i * 11 + 5) % ids.length] });
  }
  const widths = ids.map((id, i) => 60 + (i % 9) * 14);
  const widthOf = (id) => widths[ids.indexOf(id)];
  const whole = forceLayout(ids, edges, new Map(), widthOf);

  const steps = forceSteps(ids, edges, new Map(), widthOf);
  let reports = 0;
  let result;
  for (;;) {
    const step = steps.next();
    if (step.done) {
      result = step.value;
      break;
    }
    assert.ok(step.value >= 0 && step.value <= 1, "progress is a share of the work");
    reports += 1;
  }
  assert.ok(reports > 5, "a big layout reports its progress");
  for (const id of ids) assert.deepEqual(result.get(id), whole.get(id), "in steps: the same place");

  // The worker: fed as the page feeds it (what a message can carry), answering
  // through postMessage. Every card must land exactly where forceLayout puts it.
  const posted = [];
  globalThis.self = { postMessage: (message) => posted.push(structuredClone(message)) };
  await import("../../app/static/js/workers/graphlayout.js");
  const run = async (previous) => {
    posted.length = 0;
    await globalThis.self.onmessage({ data: structuredClone({ id: 7, payload: {
      ids, widths, pairs: edges.map((edge) => [edge.source, edge.target]),
      previous: ids.filter((id) => previous.has(id)).map((id) => [id, previous.get(id).x, previous.get(id).y]),
    } }) });
    const last = posted.at(-1);
    assert.equal(last.id, 7);
    assert.ok(!("error" in last), last.error);
    assert.ok(posted.slice(0, -1).every((message) => message.id === 7 && message.progress >= 0 && message.progress <= 1), "progress only, before the result");
    return last.result;
  };
  const placed = await run(new Map());
  assert.equal(placed.length, ids.length);
  ids.forEach((id, index) => {
    assert.equal(placed[index][0], whole.get(id).x, `${id} x`);
    assert.equal(placed[index][1], whole.get(id).y, `${id} y`);
  });

  // From positions already settled (a refresh nudges, it doesn't start over).
  const again = forceLayout(ids, edges.slice(0, -4), whole, widthOf);
  edges.length -= 4;
  const nudged = await run(whole);
  ids.forEach((id, index) => {
    assert.equal(nudged[index][0], again.get(id).x, `${id} x, from settled positions`);
    assert.equal(nudged[index][1], again.get(id).y, `${id} y, from settled positions`);
  });
}

// --- the graph's line clipping (kinds/relations.js imports the page's modules,
// so the function is read out of its source) ---
{
  const { readFileSync } = await import("node:fs");
  const source = readFileSync(new URL("../../app/static/js/kinds/relations.js", import.meta.url), "utf8").replaceAll("\r\n", "\n");
  const start = source.indexOf("export function clipSegment(");
  assert.ok(start > 0, "clipSegment is in relations.js");
  const end = source.indexOf("\n}\n", start) + 3;
  const clipSegment = new Function(`${source.slice(start, end).replace("export function", "return function")}`)();

  const box = [0, 0, 100, 50];
  assert.deepEqual(clipSegment([10, 10, 90, 40], ...box), [10, 10, 90, 40], "inside: unchanged");
  assert.deepEqual(clipSegment([-100, 25, 200, 25], ...box), [0, 25, 100, 25], "cut at both sides");
  assert.equal(clipSegment([-10, -10, -5, 60], ...box), null, "wholly to the left");
  assert.equal(clipSegment([-10, 60, 110, 70], ...box), null, "wholly below");
  assert.deepEqual(clipSegment([50, -50, 50, 100], ...box), [50, 0, 50, 50], "vertical");
  assert.equal(clipSegment([150, 25, 150, 25], ...box), null, "a point outside");
  assert.deepEqual(clipSegment([20, 20, 20, 20], ...box), [20, 20, 20, 20], "a point inside");
  // A diagonal through a corner region that misses the box.
  assert.equal(clipSegment([-20, 40, 10, 80], ...box), null);
  // Dashes: the cut near the start lands a whole number of periods from the start.
  const cut = clipSegment([-100, 25, 200, 25], ...box, 9);
  assert.equal(cut[0], -1, "99 px in, the last whole 9 before the edge at 100");
  assert.equal((cut[0] + 100) % 9, 0);
  assert.equal(cut[2], 100);
  const sloped = clipSegment([-300, -400, 300, 400], ...box, 18);
  const along = Math.hypot(sloped[0] + 300, sloped[1] + 400);
  assert.ok(Math.abs(along / 18 - Math.round(along / 18)) < 1e-9, "a sloped line too");
  assert.ok(sloped[0] <= 0.001 && sloped[1] <= 0.001, "moved back, never forward");
  // Against a sampled line.
  let seed = 99;
  const random = () => {
    seed = (seed * 1664525 + 1013904223) >>> 0;
    return seed / 4294967296;
  };
  for (let round = 0; round < 500; round += 1) {
    const line = [random() * 400 - 150, random() * 300 - 125, random() * 400 - 150, random() * 300 - 125];
    const got = clipSegment(line, ...box);
    let inside = 0;
    for (let i = 0; i <= 400; i += 1) {
      const px = line[0] + ((line[2] - line[0]) * i) / 400;
      const py = line[1] + ((line[3] - line[1]) * i) / 400;
      if (px > 0.5 && px < 99.5 && py > 0.5 && py < 49.5) {
        inside += 1;
        assert.ok(got, `round ${round}: a point inside, but no cut`);
        const [minX, maxX] = [Math.min(got[0], got[2]) - 1e-6, Math.max(got[0], got[2]) + 1e-6];
        const [minY, maxY] = [Math.min(got[1], got[3]) - 1e-6, Math.max(got[1], got[3]) + 1e-6];
        assert.ok(px >= minX && px <= maxX && py >= minY && py <= maxY, `round ${round}: the cut leaves out a point inside`);
      }
    }
    if (got) {
      for (const [px, py] of [[got[0], got[1]], [got[2], got[3]]]) {
        assert.ok(px >= -1e-6 && px <= 100 + 1e-6 && py >= -1e-6 && py <= 50 + 1e-6, `round ${round}: the cut reaches outside the box`);
      }
    }
  }
}

console.log("ok");
