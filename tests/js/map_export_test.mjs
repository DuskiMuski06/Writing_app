// Phase 7 of the map under Node: the pure PNG part of map/export.js (CRC, chunks, row filters, the strip
// writer, the sizes), run by tests/test_map_export_js.py. Prints "ok" last when every check passes. The
// pictures the writer makes are decoded here by an independent reader (chunk walk, CRC check, zlib inflate,
// the PNG unfilter for all five filter types), so the encoder is never trusted to check itself. Expected
// values are worked out by hand from the PNG rules and the comments in the code.
import assert from "node:assert/strict";
import { inflateSync } from "node:zlib";
import {
  crc32, pngChunk, pngHead, pngTail, filterRows, writePng, exportSize, bandCells, SCALES, MAX_SIDE_PX,
} from "../../app/static/js/map/export.js";

let count = 0;
const tests = [];
const test = (name, fn) => tests.push([name, fn]);
const text = (s) => Uint8Array.from(s, (c) => c.charCodeAt(0));
const u32 = (bytes, at) => new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength).getUint32(at);

// A small deterministic random source, so a failure repeats.
const random = (seed) => () => {
  seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
  return seed >>> 24;
};

// RGBA of w x h made of cells (size x size): each cell one random colour. Alpha is part of the colour.
const cellPicture = (w, h, size, seed = 1) => {
  const next = random(seed), out = new Uint8Array(w * h * 4);
  const across = Math.ceil(w / size), down = Math.ceil(h / size);
  const colours = Array.from({ length: across * down }, () => [next(), next(), next(), next()]);
  for (let y = 0; y < h; y += 1) {
    for (let x = 0; x < w; x += 1) out.set(colours[Math.floor(y / size) * across + Math.floor(x / size)], (y * w + x) * 4);
  }
  return out;
};
const noise = (w, h, seed = 7) => {
  const next = random(seed), out = new Uint8Array(w * h * 4);
  for (let i = 0; i < out.length; i += 1) out[i] = next();
  return out;
};

// ------------------------------------------------------------------ an independent PNG reader

const paeth = (a, b, c) => {
  const p = a + b - c, pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c);
  return pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
};

// Walks the file: signature, every chunk's length and CRC (computed here bit by bit, not with crc32),
// then returns { width, height, depth, colour, interlace, chunks: [types], pixels }.
const slowCrc = (bytes) => {
  let c = 0xFFFFFFFF;
  for (const b of bytes) {
    c ^= b;
    for (let k = 0; k < 8; k += 1) c = c & 1 ? (c >>> 1) ^ 0xEDB88320 : c >>> 1;
  }
  return (c ^ 0xFFFFFFFF) >>> 0;
};

const decode = (bytes) => {
  assert.deepEqual([...bytes.subarray(0, 8)], [137, 80, 78, 71, 13, 10, 26, 10], "signature");
  let at = 8;
  const chunks = [], idat = [];
  let head = null;
  while (at < bytes.length) {
    const length = u32(bytes, at), type = String.fromCharCode(...bytes.subarray(at + 4, at + 8));
    const body = bytes.subarray(at + 8, at + 8 + length);
    assert.ok(at + 12 + length <= bytes.length, `chunk ${type} runs past the end`);
    assert.equal(u32(bytes, at + 8 + length), slowCrc(bytes.subarray(at + 4, at + 8 + length)), `CRC of ${type}`);
    chunks.push(type);
    if (type === "IHDR") {
      assert.equal(length, 13);
      head = { width: u32(body, 0), height: u32(body, 4), depth: body[8], colour: body[9], compression: body[10], filter: body[11], interlace: body[12] };
    }
    if (type === "IDAT") idat.push(body);
    at += 12 + length;
  }
  assert.equal(at, bytes.length, "no bytes after IEND");
  assert.equal(chunks[0], "IHDR");
  assert.equal(chunks.at(-1), "IEND");
  assert.ok(idat.length >= 1, "at least one IDAT");
  assert.ok(chunks.slice(1, -1).every((t) => t === "IDAT"), "only IDAT between IHDR and IEND");
  const joined = new Uint8Array(idat.reduce((n, c) => n + c.length, 0));
  let o = 0;
  for (const c of idat) { joined.set(c, o); o += c.length; }
  const raw = inflateSync(joined);
  const { width, height } = head, stride = width * 4;
  assert.equal(raw.length, height * (stride + 1), "inflated length is height x (1 + stride)");
  const pixels = new Uint8Array(height * stride), filters = [];
  for (let y = 0; y < height; y += 1) {
    const type = raw[y * (stride + 1)];
    filters.push(type);
    for (let i = 0; i < stride; i += 1) {
      const x = raw[y * (stride + 1) + 1 + i];
      const a = i >= 4 ? pixels[y * stride + i - 4] : 0;
      const b = y > 0 ? pixels[(y - 1) * stride + i] : 0;
      const c = y > 0 && i >= 4 ? pixels[(y - 1) * stride + i - 4] : 0;
      let v;
      if (type === 0) v = x;
      else if (type === 1) v = x + a;
      else if (type === 2) v = x + b;
      else if (type === 3) v = x + ((a + b) >> 1);
      else if (type === 4) v = x + paeth(a, b, c);
      else assert.fail(`filter type ${type}`);
      pixels[y * stride + i] = v & 255;
    }
  }
  return { ...head, chunks, pixels, filters };
};

const bytesOf = async (blob) => new Uint8Array(await blob.arrayBuffer());

// The writer with a source that hands out `rgba` in strips of `stripRows`.
const write = (w, h, rgba, stripRows, options = {}) => writePng(w, h, stripRows, async (y, rows) => ({
  rgba: rgba.subarray(y * w * 4, (y + rows) * w * 4),
}), options);

// ------------------------------------------------------------------ crc32

test("crc32 of known strings", () => {
  assert.equal(crc32(text("IEND")), 0xAE426082);
  assert.equal(crc32(text("123456789")), 0xCBF43926);
  assert.equal(crc32(new Uint8Array(0)), 0);
  assert.equal(crc32(text("a")), 0xE8B7BE43);
});

test("crc32 continues from an earlier value", () => {
  assert.equal(crc32(text("6789"), crc32(text("12345"))), 0xCBF43926);
  const data = noise(50, 3);
  assert.equal(crc32(data.subarray(100), crc32(data.subarray(0, 100))), crc32(data));
  assert.equal(crc32(data), slowCrc(data));
});

// ------------------------------------------------------------------ chunks and head

test("pngChunk: length, type, data, CRC", () => {
  const data = Uint8Array.of(1, 2, 3, 4, 5);
  const chunk = pngChunk("IDAT", data);
  assert.equal(chunk.length, 12 + 5);
  assert.equal(u32(chunk, 0), 5);
  assert.equal(String.fromCharCode(...chunk.subarray(4, 8)), "IDAT");
  assert.deepEqual([...chunk.subarray(8, 13)], [1, 2, 3, 4, 5]);
  assert.equal(u32(chunk, 13), slowCrc(chunk.subarray(4, 13)));
});

test("pngChunk: an empty chunk is IEND's shape, and pngTail is it", () => {
  const tail = pngTail();
  assert.deepEqual([...tail], [0, 0, 0, 0, 73, 69, 78, 68, 0xAE, 0x42, 0x60, 0x82]);
  assert.deepEqual([...pngChunk("IEND", new Uint8Array(0))], [...tail]);
});

test("pngHead: signature then IHDR with the size, 8 bits, colour type 6", () => {
  const head = pngHead(1024, 300);
  assert.equal(head.length, 8 + 25);
  assert.deepEqual([...head.subarray(0, 8)], [137, 80, 78, 71, 13, 10, 26, 10]);
  assert.equal(u32(head, 8), 13);
  assert.equal(String.fromCharCode(...head.subarray(12, 16)), "IHDR");
  assert.equal(u32(head, 16), 1024);
  assert.equal(u32(head, 20), 300);
  assert.deepEqual([...head.subarray(24, 29)], [8, 6, 0, 0, 0]);
  assert.equal(u32(head, 29), slowCrc(head.subarray(12, 29)));
  const big = pngHead(16384, 16384);
  assert.equal(u32(big, 16), 16384);
  assert.equal(u32(big, 20), 16384);
});

// ------------------------------------------------------------------ filterRows

test("filterRows: Sub on a first row turns a run of one colour into zeros after the first pixel", () => {
  const row = Uint8Array.from({ length: 16 }, (_, i) => [200, 100, 50, 255][i % 4]);
  const out = filterRows(row, 4, 1);
  assert.equal(out.length, 17);
  assert.equal(out[0], 1);
  assert.deepEqual([...out.subarray(1, 5)], [200, 100, 50, 255]);
  assert.deepEqual([...out.subarray(5)], new Array(12).fill(0));
});

test("filterRows: Sub differences wrap modulo 256", () => {
  const row = Uint8Array.of(250, 0, 10, 255, 4, 255, 10, 1);
  const out = filterRows(row, 2, 1);
  assert.deepEqual([...out], [1, 250, 0, 10, 255, (4 - 250) & 255, 255, 0, (1 - 255) & 255]);
});

test("filterRows: a row that repeats the one above is Up, all zeros when equal", () => {
  // two rows of three pixels, the second equal to the first, repeat 2 from row 0
  const a = [9, 8, 7, 6, 1, 2, 3, 4, 250, 251, 252, 253];
  const rgba = Uint8Array.from([...a, ...a]);
  const out = filterRows(rgba, 3, 2, 0, 2);
  const stride = 12;
  assert.equal(out.length, 2 * (stride + 1));
  assert.equal(out[0], 1);
  assert.equal(out[stride + 1], 2);
  assert.deepEqual([...out.subarray(stride + 2)], new Array(stride).fill(0));
  // the first row is Sub: first pixel raw, then differences
  assert.deepEqual([...out.subarray(1, 5)], [9, 8, 7, 6]);
  assert.deepEqual([...out.subarray(5, 9)], [(1 - 9) & 255, (2 - 8) & 255, (3 - 7) & 255, (4 - 6) & 255]);
});

test("filterRows: Up stores differences when the row above is not equal", () => {
  const rgba = Uint8Array.of(10, 20, 30, 40, 11, 18, 30, 5);
  const out = filterRows(rgba, 1, 2, 0, 2);
  assert.deepEqual([...out], [1, 10, 20, 30, 40, 2, 1, (18 - 20) & 255, 0, (5 - 40) & 255]);
});

test("filterRows: first and repeat decide which rows are Up (the row's number in the whole picture)", () => {
  const w = 3, mk = (rows) => new Uint8Array(rows * w * 4);
  const types = (rows, first, repeat) => {
    const out = filterRows(mk(rows), w, rows, first, repeat), got = [];
    for (let r = 0; r < rows; r += 1) got.push(out[r * (w * 4 + 1)]);
    return got;
  };
  assert.deepEqual(types(5, 0, 4), [1, 2, 2, 2, 1]);
  assert.deepEqual(types(4, 1, 2), [1, 1, 2, 1]);      // rows 1,2,3,4: 2 and 4 start a cell; 3 repeats 2
  assert.deepEqual(types(4, 0, 1), [1, 1, 1, 1]);      // repeat 1: no row repeats
  assert.deepEqual(types(3, 0, 2), [1, 2, 1]);
  assert.deepEqual(types(2, 3, 4), [1, 1]);            // row 3 repeats row 2 (not in this piece, so Sub), row 4 starts a cell
  assert.deepEqual(types(3, 6, 4), [1, 2, 1]);        // rows 6,7,8: 6 is first of piece (Sub), 7 repeats 6, 8 starts a cell
});

test("filterRows: the row that starts a cell is Sub even in the middle of a piece", () => {
  const out = filterRows(new Uint8Array(4 * 4), 1, 4, 0, 2), at = (r) => out[r * 5];
  assert.deepEqual([at(0), at(1), at(2), at(3)], [1, 2, 1, 2]);
});

test("filterRows: a one-pixel-wide and an empty-rows call", () => {
  assert.equal(filterRows(new Uint8Array(0), 5, 0).length, 0);
  const out = filterRows(Uint8Array.of(1, 2, 3, 4), 1, 1);
  assert.deepEqual([...out], [1, 1, 2, 3, 4]);
});

// ------------------------------------------------------------------ writePng

test("writePng: a 5 x 3 picture comes back identical (read by the test's own decoder)", async () => {
  const rgba = noise(5, 3, 3);
  const blob = await write(5, 3, rgba, 3);
  assert.equal(blob.type, "image/png");
  const png = decode(await bytesOf(blob));
  assert.equal(png.width, 5);
  assert.equal(png.height, 3);
  assert.equal(png.depth, 8);
  assert.equal(png.colour, 6);
  assert.equal(png.compression, 0);
  assert.equal(png.interlace, 0);
  assert.deepEqual([...png.pixels], [...rgba]);
});

test("writePng: 64 x 64 cells of 2 and 4 pixels, one strip and several, filters Sub and Up, pixels identical", async () => {
  for (const repeat of [1, 2, 4]) {
    for (const stripRows of [64, 16, 8, 5]) {
      const rgba = cellPicture(64, 64, repeat, 10 + repeat);
      const png = decode(await bytesOf(await write(64, 64, rgba, stripRows, { repeat })));
      assert.deepEqual([...png.pixels], [...rgba], `repeat ${repeat}, strips of ${stripRows}`);
      // the filter the encoder promised: Up on rows that repeat, Sub on the others
      if (repeat > 1 && stripRows % repeat === 0) {
        png.filters.forEach((type, y) => {
          const first = y % stripRows === 0 || y % repeat === 0;
          assert.equal(type, first ? 1 : 2, `row ${y} (repeat ${repeat}, strips of ${stripRows})`);
        });
      }
    }
  }
});

test("writePng: not-a-multiple sizes and rows that do not repeat are still lossless", async () => {
  for (const [w, h, repeat, stripRows] of [[7, 13, 1, 4], [7, 13, 3, 6], [1, 1, 1, 1], [1, 9, 4, 8], [33, 2, 2, 1], [300, 65, 4, 64]]) {
    const rgba = noise(w, h, w * 31 + h);
    const png = decode(await bytesOf(await write(w, h, rgba, stripRows, { repeat })));
    assert.equal(png.width, w);
    assert.equal(png.height, h);
    assert.deepEqual([...png.pixels], [...rgba], `${w}x${h} repeat ${repeat}`);
  }
});

test("writePng: a strip taller than the filter's piece (over 1 MB of rows) is split and still right", async () => {
  const w = 700, h = 520;   // 2800 bytes a row, 1.4 MB in one strip: more than one piece
  const rgba = cellPicture(w, h, 2, 99);
  const png = decode(await bytesOf(await write(w, h, rgba, h, { repeat: 2 })));
  assert.deepEqual(Buffer.from(png.pixels).compare(Buffer.from(rgba)), 0);
});

test("writePng: a picture that compresses (flat colour) is much smaller than its pixels", async () => {
  const rgba = new Uint8Array(256 * 256 * 4).fill(77);
  const blob = await write(256, 256, rgba, 64);
  assert.ok(blob.size < 2000, `${blob.size} bytes`);
  assert.deepEqual([...decode(await bytesOf(blob)).pixels.subarray(0, 8)], [77, 77, 77, 77, 77, 77, 77, 77]);
});

test("writePng: the strip function is asked for each strip in order with the right rows", async () => {
  const asked = [];
  const rgba = noise(4, 10, 5);
  const blob = await writePng(4, 10, 4, async (y, rows) => {
    asked.push([y, rows]);
    return { rgba: rgba.subarray(y * 16, (y + rows) * 16) };
  });
  assert.deepEqual(asked, [[0, 4], [4, 4], [8, 2]]);
  assert.deepEqual([...decode(await bytesOf(blob)).pixels], [...rgba]);
});

test("writePng: progress reaches 1, rises, and is called once a strip", async () => {
  const seen = [];
  await write(8, 20, noise(8, 20), 6, { progress: (done) => seen.push(done) });
  assert.equal(seen.length, 4);
  assert.equal(seen.at(-1), 1);
  assert.deepEqual(seen, [...seen].sort((a, b) => a - b));
  assert.ok(seen.every((v) => v > 0 && v <= 1));
  near(seen[0], 6 / 20);
});

const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} is not near ${b}`);

test("writePng: a signal already aborted stops it with an AbortError, before any strip", async () => {
  const controller = new AbortController();
  controller.abort();
  let asked = 0;
  await assert.rejects(
    writePng(4, 8, 4, async () => { asked += 1; return { rgba: new Uint8Array(64) }; }, { signal: controller.signal }),
    (error) => error.name === "AbortError");
  assert.equal(asked, 0);
});

test("writePng: aborting between strips stops it with an AbortError and no further strips are made", async () => {
  const controller = new AbortController();
  let asked = 0;
  await assert.rejects(
    writePng(8, 40, 8, async (y, rows) => { asked += 1; return { rgba: new Uint8Array(8 * rows * 4) }; },
      { signal: controller.signal, progress: (done) => { if (done >= 0.4) controller.abort(); } }),
    (error) => error.name === "AbortError");
  assert.equal(asked, 2);   // progress is 0.2 after the first strip, 0.4 after the second (aborts): no third strip
});

test("writePng: an error from the strip function is passed on, not swallowed", async () => {
  await assert.rejects(writePng(4, 8, 4, async () => { throw new Error("no strip"); }), /no strip/);
});

// ------------------------------------------------------------------ sizes

test("constants", () => {
  assert.deepEqual(SCALES, [1, 2, 4]);
  assert.equal(MAX_SIDE_PX, 16384);
});

test("exportSize: the size at a scale, and whether it fits", () => {
  assert.deepEqual(exportSize(4096, 4096, 4), { width: 16384, height: 16384, fits: true });
  assert.deepEqual(exportSize(4096, 4096, 8), { width: 32768, height: 32768, fits: false });
  assert.deepEqual(exportSize(256, 128, 2), { width: 512, height: 256, fits: true });
  assert.equal(exportSize(4097, 100, 4).fits, false);
  assert.equal(exportSize(100, 4097, 4).fits, false);
  assert.equal(exportSize(4096, 10, 4).fits, true);
  assert.equal(exportSize(4096, 4096, 1).fits, true);
  assert.equal(exportSize(256, 256, 1).width, 256);
});

test("bandCells: a whole number of 64-cell chunks, from 64 to 512, in a strip of at most 2 Mpx when it can be", () => {
  for (const width of [64, 100, 128, 256, 512, 1000, 1024, 2048, 4096]) {
    for (const scale of SCALES) {
      const band = bandCells(width, scale);
      assert.equal(band % 64, 0, `${width} at ${scale}`);
      assert.ok(band >= 64 && band <= 512, `${width} at ${scale}: ${band}`);
      if (band > 64) assert.ok(width * scale * band * scale <= 2 * 1024 * 1024, `${width} at ${scale}: ${band}`);
    }
  }
  assert.equal(bandCells(256, 1), 512);      // 2 Mpx / (256 * 64) = 128 chunks, capped at 8
  assert.equal(bandCells(256, 4), 512);      // 2 Mpx / (256 * 16 * 64) = 8
  assert.equal(bandCells(4096, 2), 128);     // 2 Mpx / (4096 * 4 * 64) = 2
  assert.equal(bandCells(4096, 4), 64);      // under one chunk fits: the minimum is one
  assert.equal(bandCells(1000, 2), 512);     // 8.19 chunks, capped at 8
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
