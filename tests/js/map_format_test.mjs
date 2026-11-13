// app/static/js/map/format.js under Node, against files Python wrote
// (tests/test_map_format.py). Usage: node map_format_test.mjs <dir>
// Reads <dir>/expect.json, <dir>/region.bin, <dir>/pack_in.bin; writes
// <dir>/region_out.bin and <dir>/pack_out.bin. Prints "ok" when every check passes.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import {
    crc32, inflate, deflate, parseRegion, unpackChunk, packChunk, buildRegion,
    buildChunkPack, parseChunkPack, regionOf, RAW_SIZE,
} from "../../app/static/js/map/format.js";

const hex = (u8) => Buffer.from(u8).toString("hex");
const fromHex = (s) => new Uint8Array(Buffer.from(s, "hex"));

assert.equal(crc32(new TextEncoder().encode("123456789")), 0xcbf43926);
assert.equal(crc32(new Uint8Array(0)), 0);

assert.deepEqual(regionOf(0, 0), { rx: 0, ry: 0, index: 0 });
assert.deepEqual(regionOf(9, 17), { rx: 1, ry: 2, index: 9 });
assert.deepEqual(regionOf(63, 63), { rx: 7, ry: 7, index: 63 });

{   // zlib round trip, and the limit
    const data = Uint8Array.from({ length: 5000 }, (_, i) => (i * 7 + 3) % 256);
    assert.deepEqual(await inflate(await deflate(data)), data);
    await assert.rejects(inflate(await deflate(new Uint8Array(1 << 20)), RAW_SIZE));
    await assert.rejects(unpackChunk(await deflate(new Uint8Array(RAW_SIZE + 1))));
    await assert.rejects(unpackChunk(await deflate(new Uint8Array(10))));
    await assert.rejects(unpackChunk(new Uint8Array([1, 2, 3, 4, 5])));
}

const dir = process.argv[2];
const expect = JSON.parse(readFileSync(join(dir, "expect.json"), "utf8"));

{   // (a) parse the region Python wrote
    const buf = readFileSync(join(dir, "region.bin"));
    const region = parseRegion(new Uint8Array(buf.buffer, buf.byteOffset, buf.length));
    assert.equal(region.kind, expect.kind);
    assert.equal(region.side, expect.side);
    assert.deepEqual(region.corrupt, expect.corrupt);
    assert.deepEqual([...region.chunks.keys()].sort((a, b) => a - b), Object.keys(expect.raw).map(Number).sort((a, b) => a - b));
    for (const [index, payload] of region.chunks) {
        assert.equal(hex(await unpackChunk(payload)), expect.raw[index]);
    }
    // (b) rebuild it
    const rebuilt = buildRegion(region.kind, region.chunks, region.side);
    writeFileSync(join(dir, "region_out.bin"), rebuilt);
    assert.deepEqual(buildRegion(region.kind, Object.fromEntries(region.chunks), region.side), rebuilt);
}

{   // parse a pack Python wrote
    const buf = readFileSync(join(dir, "pack_in.bin"));
    const pack = parseChunkPack(new Uint8Array(buf.buffer, buf.byteOffset, buf.length));
    assert.equal(pack.kind, expect.pack.kind);
    assert.equal(pack.items.length, expect.pack.items.length);
    for (const [i, want] of expect.pack.items.entries()) {
        const got = pack.items[i];
        assert.equal(got.cx, want.cx);
        assert.equal(got.cy, want.cy);
        if (want.raw === null) assert.equal(got.payload.length, 0);
        else assert.equal(hex(await unpackChunk(got.payload)), want.raw);
    }
    const dupe = buildChunkPack(1, [{ cx: 1, cy: 1, payload: null }, { cx: 1, cy: 1, payload: null }]);
    assert.throws(() => parseChunkPack(dupe));
    assert.throws(() => parseChunkPack(buildChunkPack(1, [{ cx: 64, cy: 0, payload: null }])));
    assert.throws(() => parseChunkPack(new Uint8Array([...buildChunkPack(1, []), 0])));
}

{   // (c) write a pack with packChunk
    const items = [];
    for (const it of expect.out_pack.items) {
        items.push({ cx: it.cx, cy: it.cy, payload: it.raw === null ? null : await packChunk(fromHex(it.raw)) });
    }
    writeFileSync(join(dir, "pack_out.bin"), buildChunkPack(expect.out_pack.kind, items));
}

console.log("ok");
