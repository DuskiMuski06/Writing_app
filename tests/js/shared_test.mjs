// Shared modules (spatialgrid.js, lrucache.js, workerpool.js), run by
// tests/test_shared_js.py under Node. Prints "ok" when every check passes.
import assert from "node:assert/strict";
import { SpatialGrid } from "../../app/static/js/spatialgrid.js";
import { LruCache } from "../../app/static/js/lrucache.js";
import { WorkerPool, serve, transferring } from "../../app/static/js/workerpool.js";

const tick = () => new Promise((r) => setTimeout(r, 0));
function mulberry32(a) {
  return () => {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// --- SpatialGrid ---
{
  const g = new SpatialGrid(100);
  g.insert("a", 10, 10, 20, 20);
  g.insert("b", 500, 500);
  assert.equal(g.size, 2);
  assert.ok(g.has("a") && !g.has("zz"));
  assert.deepEqual(g.rectOf("a"), { x: 10, y: 10, w: 20, h: 20 });
  assert.deepEqual(g.rectOf("b"), { x: 500, y: 500, w: 0, h: 0 });
  assert.equal(g.rectOf("zz"), undefined);
  assert.deepEqual(g.queryRect(0, 0, 50, 50), ["a"]);
  assert.deepEqual(g.queryPoint(500, 500), ["b"]);   // a point item, edge counts
  assert.deepEqual(g.queryPoint(15, 15), ["a"]);
  assert.deepEqual(g.queryPoint(31, 15), []);
  // touching edges count
  assert.deepEqual(g.queryRect(30, 30, 10, 10), ["a"]);
  assert.deepEqual(g.queryRect(30.01, 30.01, 10, 10), []);
  assert.deepEqual(g.queryRect(-10, -10, 10, 10), []);
  assert.deepEqual(g.queryRect(0, 0, 10, 10), ["a"]);
  // replace keeps one item and moves it
  g.insert("a", 900, 900, 5, 5);
  assert.equal(g.size, 2);
  assert.deepEqual(g.queryRect(0, 0, 50, 50), []);
  assert.deepEqual(g.queryPoint(902, 902), ["a"]);
  assert.equal(g.remove("a"), true);
  assert.equal(g.remove("a"), false);
  assert.equal(g.size, 1);
  g.clear();
  assert.equal(g.size, 0);
  assert.equal(g.cellCount, 0);
  assert.deepEqual(g.queryRect(-1e9, -1e9, 2e9, 2e9), []);
}
{
  // negative and fractional coordinates, numeric ids
  const g = new SpatialGrid(10);
  g.insert(1, -25.5, -0.5, 3, 1);
  g.insert(2, -0.2, -0.2);
  g.insert(3, 0.2, 0.2);
  assert.deepEqual(g.queryRect(-30, -5, 10, 10), [1]);
  assert.deepEqual(g.queryPoint(-0.2, -0.2), [2]);
  assert.deepEqual(g.queryRect(-1, -1, 2, 2), [2, 3]);
  assert.deepEqual(g.queryPoint(-23, 0), [1]);
}
{
  // a big item spans many cells but is listed once; order is insertion order
  const g = new SpatialGrid(10);
  g.insert("big", 0, 0, 1000, 1000);
  g.insert("small", 55, 55, 1, 1);
  g.insert("first-in-cell", 52, 52, 1, 1);
  assert.deepEqual(g.queryRect(0, 0, 1000, 1000), ["big", "small", "first-in-cell"]);
  assert.deepEqual(g.queryRect(50, 50, 10, 10), ["big", "small", "first-in-cell"]);
  g.insert("big", 0, 0, 1000, 1000);   // re-insert keeps its place
  g.insert("small", 55, 55, 1, 1);
  assert.deepEqual(g.queryPoint(55.5, 55.5), ["big", "small"]);
  assert.deepEqual(g.queryRect(0, 0, 1000, 1000), ["big", "small", "first-in-cell"]);
  g.remove("big");
  g.insert("big", 0, 0, 1000, 1000);   // removed then added: goes last
  assert.deepEqual(g.queryRect(50, 50, 10, 10), ["small", "first-in-cell", "big"]);
}
{
  // huge query over few items is fast
  const g = new SpatialGrid(1);
  g.insert("a", 5, 5, 1, 1);
  g.insert("b", -7, 3);
  const t0 = performance.now();
  assert.deepEqual(g.queryRect(-1e12, -1e12, 2e12, 2e12), ["a", "b"]);
  assert.deepEqual(g.queryRect(0, 0, 1e12, 1e12), ["a"]);
  assert.ok(performance.now() - t0 < 200);
}
{
  // randomized against a brute-force scan
  const rnd = mulberry32(12345);
  const g = new SpatialGrid(64);
  const truth = new Map();
  const order = [];
  const r = (lo, hi) => lo + rnd() * (hi - lo);
  for (let step = 0; step < 3000; step++) {
    const op = rnd();
    const id = "i" + Math.floor(rnd() * 150);
    if (op < 0.6) {
      const rect = { x: r(-500, 500), y: r(-500, 500), w: rnd() < 0.3 ? 0 : r(0, 300), h: rnd() < 0.3 ? 0 : r(0, 300) };
      g.insert(id, rect.x, rect.y, rect.w, rect.h);
      if (!truth.has(id)) order.push(id);
      truth.set(id, rect);
    } else if (op < 0.75) {
      assert.equal(g.remove(id), truth.delete(id));
      const at = order.indexOf(id);
      if (at >= 0) order.splice(at, 1);
    } else {
      const q = { x: r(-600, 600), y: r(-600, 600), w: rnd() < 0.2 ? 0 : r(0, 400), h: rnd() < 0.2 ? 0 : r(0, 400) };
      const want = order.filter((k) => {
        const t = truth.get(k);
        return t.x <= q.x + q.w && t.x + t.w >= q.x && t.y <= q.y + q.h && t.y + t.h >= q.y;
      });
      assert.deepEqual(g.queryRect(q.x, q.y, q.w, q.h), want);
    }
    assert.equal(g.size, truth.size);
  }
}
{
  // cells are released after removals and moves
  const g = new SpatialGrid(10);
  for (let i = 0; i < 50; i++) g.insert(i, i * 100, 0, 35, 0);
  assert.ok(g.cellCount >= 50);
  for (let i = 0; i < 50; i++) g.remove(i);
  assert.equal(g.cellCount, 0);
  for (let i = 0; i < 100; i++) g.insert("m", i * 1000, i * 1000);   // one item moving
  assert.equal(g.cellCount, 1);
}

// --- LruCache ---
{
  const log = [];
  const c = new LruCache({ maxBytes: 10, onEvict: (k, v, b) => log.push([k, v, b]) });
  assert.equal(c.set("a", "A", 4), true);
  c.set("b", "B", 4);
  assert.deepEqual([...c.keys()], ["a", "b"]);
  assert.equal(c.get("a"), "A");           // refreshes a
  assert.deepEqual([...c.keys()], ["b", "a"]);
  assert.equal(c.peek("b"), "B");          // does not refresh
  assert.deepEqual([...c.keys()], ["b", "a"]);
  assert.equal(c.get("nope"), undefined);
  assert.equal(c.peek("nope"), undefined);
  c.set("c", "C", 4);                      // 12 > 10: evict b (the oldest)
  assert.deepEqual(log, [["b", "B", 4]]);
  assert.deepEqual([...c.keys()], ["a", "c"]);
  assert.equal(c.bytes, 8);
  assert.equal(c.size, 2);
  assert.ok(c.has("a") && !c.has("b"));
  // replace
  log.length = 0;
  c.set("a", "A2", 2);
  assert.deepEqual(log, [["a", "A", 4]]);
  assert.equal(c.bytes, 6);
  assert.equal(c.peek("a"), "A2");
  assert.deepEqual([...c.keys()], ["c", "a"]);   // a is now most recent
  // oversize is refused (and reported), existing entries survive
  log.length = 0;
  assert.equal(c.set("huge", "H", 11), false);
  assert.deepEqual(log, [["huge", "H", 11]]);
  assert.ok(!c.has("huge"));
  assert.equal(c.bytes, 6);
  // oversize replacing an existing key removes the old one too
  log.length = 0;
  assert.equal(c.set("a", "A3", 99), false);
  assert.deepEqual(log, [["a", "A2", 2], ["a", "A3", 99]]);
  assert.ok(!c.has("a"));
  assert.equal(c.bytes, 4);
  // an entry exactly the budget fits, evicting everything else
  log.length = 0;
  assert.equal(c.set("full", "F", 10), true);
  assert.deepEqual(log, [["c", "C", 4]]);
  // delete / clear
  log.length = 0;
  assert.equal(c.delete("zz"), false);
  assert.equal(c.delete("full"), true);
  assert.deepEqual(log, [["full", "F", 10]]);
  assert.equal(c.bytes, 0);
  c.set("x", 1, 1); c.set("y", 2, 2);
  log.length = 0;
  c.clear();
  assert.deepEqual(log, [["x", 1, 1], ["y", 2, 2]]);
  assert.equal(c.size, 0);
  assert.equal(c.bytes, 0);
  // resize
  c.set("p", 1, 3); c.set("q", 2, 3); c.set("r", 3, 3);
  log.length = 0;
  c.resize(6);
  assert.deepEqual(log, [["p", 1, 3]]);
  assert.equal(c.bytes, 6);
  c.resize(100);
  assert.equal(c.size, 2);
  // zero-byte entries are fine
  assert.equal(c.set("z", 0, 0), true);
  // bad bytes
  for (const bad of [-1, NaN, Infinity, "3", undefined, null]) {
    assert.throws(() => c.set("k", 1, bad), TypeError);
  }
  assert.ok(!c.has("k"));
}
{
  // an onEvict that throws leaves the bookkeeping consistent
  let calls = 0;
  const c = new LruCache({ maxBytes: 10, onEvict: () => { calls++; throw new Error("boom"); } });
  c.set("a", 1, 4); c.set("b", 2, 4);
  assert.throws(() => c.set("c", 3, 4), /boom/);
  assert.equal(calls, 1);
  assert.deepEqual([...c.keys()], ["b", "c"]);
  assert.equal(c.bytes, 8);
  assert.throws(() => c.set("big", 1, 20), /boom/);
  assert.equal(c.bytes, 8);
  assert.throws(() => c.resize(0), /boom/);   // both callbacks still run
  assert.equal(calls, 4);
  assert.equal(c.size, 0);
  assert.equal(c.bytes, 0);
}

// --- WorkerPool, with a fake Worker ---
class FakeWorker {
  static all = [];
  static auto = true;
  constructor(url, opts) {
    this.url = url; this.opts = opts; this.alive = true; this.posted = [];
    this.onmessage = null; this.onerror = null;
    FakeWorker.all.push(this);
  }
  postMessage(msg, transfer) {
    this.posted.push({ msg, transfer });
    if (!FakeWorker.auto) return;
    setTimeout(() => {
      const p = msg.payload;
      if (p && p.fail) this.reply({ id: msg.id, error: "bad " + p.fail });
      else {
        if (p && p.progress) for (const v of p.progress) this.reply({ id: msg.id, progress: v });
        this.reply({ id: msg.id, result: p });
      }
    }, 0);
  }
  reply(data) { if (this.alive) this.onmessage?.({ data }); }
  terminate() { this.alive = false; }
  static get live() { return FakeWorker.all.filter((w) => w.alive).length; }
  static reset() { FakeWorker.all = []; FakeWorker.auto = true; }
}
const mkPool = (size, extra = {}) => new WorkerPool("w.js", { size, WorkerClass: FakeWorker, ...extra });
const abortName = async (p) => { try { await p; } catch (e) { return e.name; } return "resolved"; };

{
  // results, options passed to the worker, progress, transfer
  FakeWorker.reset();
  const pool = mkPool(2, { name: "nm" });
  assert.equal(FakeWorker.all.length, 0);   // lazy
  const seen = [];
  const buf = new ArrayBuffer(4);
  const r = await pool.run({ progress: [1, 2], n: 5 }, { onProgress: (v) => seen.push(v), transfer: [buf] });
  assert.equal(r.n, 5);
  assert.deepEqual(seen, [1, 2]);
  assert.equal(FakeWorker.all.length, 1);
  assert.deepEqual(FakeWorker.all[0].opts, { type: "module", name: "nm" });
  assert.equal(FakeWorker.all[0].url, "w.js");
  assert.deepEqual(FakeWorker.all[0].posted[0].transfer, [buf]);
  // the idle worker is reused
  await pool.run({ n: 1 });
  assert.equal(FakeWorker.all.length, 1);
  assert.equal(pool.busy, 0);
  assert.equal(pool.waiting, 0);
}
{
  // FIFO with size 1
  FakeWorker.reset();
  const pool = mkPool(1);
  const order = [];
  const ps = [1, 2, 3, 4].map((n) => pool.run({ n }).then((r) => order.push(r.n)));
  assert.equal(pool.busy, 1);
  assert.equal(pool.waiting, 3);
  await Promise.all(ps);
  assert.deepEqual(order, [1, 2, 3, 4]);
  assert.equal(FakeWorker.all.length, 1);
}
{
  // parallelism with size 2: never more than 2 workers, both used at once
  FakeWorker.reset();
  FakeWorker.auto = false;
  const pool = mkPool(2);
  const ps = [1, 2, 3, 4, 5].map((n) => pool.run({ n }));
  assert.equal(FakeWorker.all.length, 2);
  assert.equal(pool.busy, 2);
  assert.equal(pool.waiting, 3);
  FakeWorker.all[1].reply({ id: FakeWorker.all[1].posted[0].msg.id, result: "r2" });
  assert.equal(await ps[1], "r2");
  assert.equal(FakeWorker.all.length, 2);
  assert.equal(FakeWorker.all[1].posted.length, 2);   // job 3 went to the freed worker
  assert.equal(FakeWorker.all[1].posted[1].msg.payload.n, 3);
  assert.equal(pool.waiting, 2);
  for (const w of FakeWorker.all) for (const p of w.posted) w.reply({ id: p.msg.id, result: "x" });
  await tick();
  for (const w of FakeWorker.all) for (const p of w.posted) w.reply({ id: p.msg.id, result: "x" });
  await Promise.all(ps);
  assert.ok(FakeWorker.all.length <= 2);
  assert.equal(pool.busy, 0);
}
{
  // a job error rejects only that job
  FakeWorker.reset();
  const pool = mkPool(1);
  const [a, b, c] = [pool.run({ n: 1 }), pool.run({ fail: "x" }), pool.run({ n: 3 })];
  assert.equal((await a).n, 1);
  await assert.rejects(b, (e) => e instanceof Error && e.message === "bad x");
  assert.equal((await c).n, 3);
  assert.equal(FakeWorker.all.length, 1);
  assert.equal(FakeWorker.live, 1);
}
{
  // abort while queued, abort while running, already aborted
  FakeWorker.reset();
  FakeWorker.auto = false;
  const pool = mkPool(1);
  const q = new AbortController(), run = new AbortController();
  const first = pool.run({ n: 1 }, { signal: run.signal });
  const queued = pool.run({ n: 2 }, { signal: q.signal });
  const third = pool.run({ n: 3 });
  assert.equal(pool.waiting, 2);
  q.abort();
  assert.equal(await abortName(queued), "AbortError");
  assert.equal(pool.waiting, 1);
  assert.equal(FakeWorker.all.length, 1);
  run.abort();
  assert.equal(await abortName(first), "AbortError");
  assert.equal(FakeWorker.all[0].alive, false);
  assert.equal(FakeWorker.all.length, 2);          // a replacement was made
  assert.equal(FakeWorker.live, 1);
  assert.equal(FakeWorker.all[1].posted[0].msg.payload.n, 3);   // and it runs the next job
  FakeWorker.all[1].reply({ id: FakeWorker.all[1].posted[0].msg.id, result: "three" });
  assert.equal(await third, "three");
  // a late answer from the killed worker is ignored
  FakeWorker.all[0].onmessage({ data: { id: 1, result: "late" } });
  // already aborted: no worker made
  const count = FakeWorker.all.length;
  const done = new AbortController(); done.abort();
  assert.equal(await abortName(pool.run({ n: 9 }, { signal: done.signal })), "AbortError");
  assert.equal(FakeWorker.all.length, count);
  // aborting after completion does nothing
  const late = new AbortController();
  const p = pool.run({ n: 4 }, { signal: late.signal });
  FakeWorker.all.at(-1).reply({ id: FakeWorker.all.at(-1).posted.at(-1).msg.id, result: "ok" });
  assert.equal(await p, "ok");
  late.abort();
  assert.equal(FakeWorker.live, 1);
}
{
  // a worker error event rejects its job, drops the worker, queued jobs carry on
  FakeWorker.reset();
  FakeWorker.auto = false;
  const pool = mkPool(1);
  const a = pool.run({ n: 1 }), b = pool.run({ n: 2 });
  FakeWorker.all[0].onerror({ message: "load failed" });
  await assert.rejects(a, /load failed/);
  assert.equal(FakeWorker.all[0].alive, false);
  assert.equal(FakeWorker.all.length, 2);
  assert.equal(FakeWorker.all[1].posted[0].msg.payload.n, 2);
  FakeWorker.all[1].reply({ id: FakeWorker.all[1].posted[0].msg.id, result: "two" });
  assert.equal(await b, "two");
  // an error while idle just discards the worker
  FakeWorker.all[1].onerror({ message: "late" });
  assert.equal(FakeWorker.live, 0);
  FakeWorker.auto = true;
  assert.equal((await pool.run({ n: 7 })).n, 7);
}
{
  // terminate rejects running and queued jobs, later runs reject, workers stop
  FakeWorker.reset();
  FakeWorker.auto = false;
  const pool = mkPool(1);
  const a = pool.run({ n: 1 }), b = pool.run({ n: 2 });
  pool.terminate();
  await assert.rejects(a, /terminated/);
  await assert.rejects(b, /terminated/);
  assert.equal(FakeWorker.live, 0);
  assert.equal(pool.busy, 0);
  assert.equal(pool.waiting, 0);
  await assert.rejects(pool.run({ n: 3 }), /terminated/);
}
{
  // default size and no Worker in Node: construction is fine, tolerates missing navigator
  FakeWorker.reset();
  const pool = new WorkerPool("w.js", { WorkerClass: FakeWorker });
  assert.ok(pool.size >= 1 && pool.size <= 4);
}

// --- serve(), with a faked worker global scope ---
{
  const sent = [];
  globalThis.self = { postMessage: (msg, transfer) => sent.push({ msg, transfer }) };
  const deliver = async (data) => { await self.onmessage({ data }); };

  serve((p, { progress }) => { progress(1); progress(2); return p * 2; });
  await deliver({ id: 1, payload: 21 });
  assert.deepEqual(sent.map((s) => s.msg), [{ id: 1, progress: 1 }, { id: 1, progress: 2 }, { id: 1, result: 42 }]);

  sent.length = 0;
  serve(async (p) => { await tick(); return { v: p }; });
  await deliver({ id: 2, payload: "x" });
  assert.deepEqual(sent.map((s) => s.msg), [{ id: 2, result: { v: "x" } }]);

  sent.length = 0;
  serve(() => { throw new Error("nope"); });
  await deliver({ id: 3, payload: null });
  assert.deepEqual(sent.map((s) => s.msg), [{ id: 3, error: "nope" }]);
  sent.length = 0;
  serve(async () => { throw "plain"; });
  await deliver({ id: 4, payload: null });
  assert.deepEqual(sent.map((s) => s.msg), [{ id: 4, error: "plain" }]);

  sent.length = 0;
  const buf = new ArrayBuffer(8);
  serve(() => transferring({ buf }, [buf]));
  await deliver({ id: 5, payload: null });
  assert.equal(sent.length, 1);
  assert.deepEqual(sent[0].msg, { id: 5, result: { buf } });
  assert.deepEqual(sent[0].transfer, [buf]);
  delete globalThis.self;
}

// --- the pool and serve() talking to each other ---
{
  FakeWorker.reset();
  FakeWorker.auto = false;
  const scope = { postMessage: (msg) => w.reply(msg) };
  globalThis.self = scope;
  serve(async (p, { progress }) => { progress("half"); return p + 1; });
  const pool = mkPool(1);
  const seen = [];
  const p = pool.run(1, { onProgress: (v) => seen.push(v) });
  var w = FakeWorker.all[0];
  await scope.onmessage({ data: w.posted[0].msg });
  assert.equal(await p, 2);
  assert.deepEqual(seen, ["half"]);
  delete globalThis.self;
}

console.log("ok");
