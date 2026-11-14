// How painted terrain looks, as plain arithmetic: the same cells, seed and
// terrains always give the same pixels. Shared by the page (a brush stroke is
// redrawn at once), the worker (whole tiles) and the tests (under Node).
//
// A pixel's colour, in this order:
// 1. Unpainted: clear, so the paper shows.
// 2. Shoreline: land with water beside it (above, below, left or right) takes
//    the shore colour; water with land beside it takes the foam colour.
// 3. Edge: a cell touching a terrain of higher priority (any of its eight
//    neighbours) takes that terrain's outline colour if it has one; otherwise
//    it is mixed with it by a 2 x 2 ordered dither, more of the other terrain
//    the more of its neighbours are that terrain (one, two or three pixels in
//    four).
// 4. Texture: a colour of the terrain's own ramp, picked by a hash of the
//    cell's place and the map's seed and weighted toward the ramp's middle; or
//    its pattern, repeated, if it has one.
//
// Below 100% a pixel stands for a square of cells and takes the terrain most of
// them have (downsample); the same rules then run on those pixels.

const SLOTS = 16;
// How many sixteenths each colour of a ramp gets, dark to light, by ramp length.
const WEIGHTS = { 1: [16], 2: [8, 8], 3: [2, 12, 2], 4: [2, 6, 6, 2], 5: [1, 3, 8, 3, 1], 6: [1, 2, 5, 5, 2, 1] };
const BAYER = [0, 2, 3, 1];   // the 2 x 2 dither's order: [y & 1][x & 1]
const MAX_DITHER = 3;         // of 4: an edge cell is never wholly the other terrain

// "#rrggbb" as one pixel: the 4 bytes R, G, B, A in memory order, opaque.
export function pixel(hex) {
  const value = parseInt(String(hex).slice(1), 16);
  return new Uint32Array(new Uint8Array([value >> 16 & 255, value >> 8 & 255, value & 255, 255]).buffer)[0];
}

// A whole number that looks random, from a cell's place and the map's seed.
export function cellHash(x, y, seed) {
  let h = Math.imul(x | 0, 0x9e3779b1) ^ Math.imul(y | 0, 0x85ebca77) ^ (seed | 0);
  h = Math.imul(h ^ (h >>> 15), 0x2c1b3c6d);
  h = Math.imul(h ^ (h >>> 12), 0x297a2d39);
  return (h ^ (h >>> 15)) >>> 0;
}

// Everything drawing needs to know about a map's terrains, in typed arrays (so
// it can be sent to a worker as it is).
//   table: the map's terrain table (cell value n is table[n - 1], a terrain id)
//   terrains: the world's library, [{ id, ramp, priority, is_water, outline, pattern }]
//     pattern: { width, height, pixels } with pixels "#rrggbb" strings row by row, or absent
//   shore, foam, unknown: "#rrggbb"
export function compileStyle({ table = [], terrains = [], seed = 0, shore = "#d8c690", foam = "#e6f2f4", unknown = "#808080" } = {}) {
  const byId = new Map(terrains.map((terrain) => [terrain.id, terrain]));
  const style = {
    seed: seed >>> 0,
    shore: pixel(shore),
    foam: pixel(foam),
    water: new Uint8Array(256),
    priority: new Uint16Array(256),
    outline: new Uint32Array(256),          // 0: none
    pick: new Uint8Array(256 * SLOTS),      // [value * 16 + slot] -> index into `ramp`
    ramp: null,                             // every terrain's ramp colours, one after another
    flat: new Uint32Array(256),             // the middle of the ramp: the terrain's one colour (swatches, the minimap's legend)
    patternWidth: new Uint8Array(256),      // 0: no pattern
    patternHeight: new Uint8Array(256),
    patternStart: new Uint32Array(256),
    pattern: null,
  };
  const ramp = [], pattern = [];
  for (let value = 1; value < 256; value += 1) {
    // A value the table doesn't explain, or whose terrain is gone from the
    // library, is drawn flat in a plain colour and takes no part in edges.
    const terrain = byId.get(table[value - 1]);
    const colours = terrain ? terrain.ramp : [unknown];
    const start = ramp.length;
    for (const colour of colours) ramp.push(pixel(colour));
    const weights = WEIGHTS[colours.length] || WEIGHTS[1];
    let slot = 0;
    weights.forEach((count, index) => {
      for (let i = 0; i < count; i += 1) style.pick[value * SLOTS + slot++] = start + (colours.length in WEIGHTS ? index : 0);
    });
    style.flat[value] = ramp[start + Math.floor(colours.length / 2)];
    if (!terrain) continue;
    style.water[value] = terrain.is_water ? 1 : 0;
    style.priority[value] = terrain.priority || 0;
    style.outline[value] = terrain.outline ? pixel(terrain.outline) : 0;
    if (terrain.pattern?.width && terrain.pattern.pixels?.length === terrain.pattern.width * terrain.pattern.height) {
      style.patternWidth[value] = terrain.pattern.width;
      style.patternHeight[value] = terrain.pattern.height;
      style.patternStart[value] = pattern.length;
      for (const colour of terrain.pattern.pixels) pattern.push(pixel(colour));
    }
  }
  style.ramp = Uint32Array.from(ramp);
  style.pattern = Uint32Array.from(pattern);
  return style;
}

// A terrain's own colour at a cell, before any edge: its pattern, or its ramp.
export function textureAt(style, value, x, y) {
  const width = style.patternWidth[value];
  if (width) return style.pattern[style.patternStart[value] + (y % style.patternHeight[value]) * width + (x % width)];
  return style.ramp[style.pick[value * SLOTS + (cellHash(x, y, style.seed) >>> 28)]];
}

// A grid of cells shrunk by `step` each way: each value is the terrain most of
// its step x step cells have; on a tie, the one that got to that count first,
// reading across then down.
//   cells: rows of `stride` values, at least width * step by height * step of them
export function downsample(cells, stride, width, height, step) {
  const out = new Uint8Array(width * height);
  const counts = new Uint16Array(256);
  for (let py = 0; py < height; py += 1) {
    for (let px = 0; px < width; px += 1) {
      let best = 0, bestCount = 0;
      const row0 = py * step * stride + px * step;
      for (let dy = 0; dy < step; dy += 1) {
        const row = row0 + dy * stride;
        for (let dx = 0; dx < step; dx += 1) {
          const value = cells[row + dx];
          const count = counts[value] += 1;
          if (count > bestCount) {
            best = value;
            bestCount = count;
          }
        }
      }
      for (let dy = 0; dy < step; dy += 1) {
        const row = row0 + dy * stride;
        for (let dx = 0; dx < step; dx += 1) counts[cells[row + dx]] = 0;
      }
      out[py * width + px] = best;
    }
  }
  return out;
}

// The pixels of a width x height rectangle, as a Uint32Array (see `pixel`).
//   grid: terrain values for the rectangle and one more all round it:
//     (width + 2) x (height + 2), rows across
//   x0, y0: the rectangle's first pixel, counted in pixels of this level
//   step: cells a pixel stands for along a side (1 at 100% and above)
export function shade(grid, width, height, x0, y0, step, style) {
  const out = new Uint32Array(width * height);
  const stride = width + 2;
  const { water, priority, outline } = style;
  for (let j = 0; j < height; j += 1) {
    for (let i = 0; i < width; i += 1) {
      const at = (j + 1) * stride + i + 1;
      const value = grid[at];
      if (!value) continue;
      const x = (x0 + i) * step, y = (y0 + j) * step;
      const n = grid[at - stride], s = grid[at + stride], w = grid[at - 1], e = grid[at + 1];
      const nw = grid[at - stride - 1], ne = grid[at - stride + 1], sw = grid[at + stride - 1], se = grid[at + stride + 1];
      if (n === value && s === value && w === value && e === value && nw === value && ne === value && sw === value && se === value) {
        out[j * width + i] = textureAt(style, value, x, y);
        continue;
      }
      const wet = water[value];
      if ((n && water[n] !== wet) || (s && water[s] !== wet) || (w && water[w] !== wet) || (e && water[e] !== wet)) {
        out[j * width + i] = wet ? style.foam : style.shore;
        continue;
      }
      // The neighbouring terrain of the highest priority above this one's
      // (between equals, the lower value), and how many neighbours are it.
      let top = 0, topPriority = priority[value], count = 0;
      for (const other of [n, ne, e, se, s, sw, w, nw]) {
        if (!other || other === value) continue;
        const p = priority[other];
        if (p > topPriority || (top && p === topPriority && other < top)) {
          top = other;
          topPriority = p;
          count = 1;
        } else if (other === top) count += 1;
      }
      if (!top) out[j * width + i] = textureAt(style, value, x, y);
      else if (outline[top]) out[j * width + i] = outline[top];
      else {
        const mixed = BAYER[((y0 + j) & 1) << 1 | ((x0 + i) & 1)] < Math.min(MAX_DITHER, count);
        out[j * width + i] = textureAt(style, mixed ? top : value, x, y);
      }
    }
  }
  return out;
}

// The pixels of a rectangle at a zoom level, from the map's own cells.
//   cells: the terrain under the rectangle and one pixel more all round it:
//     rows of (width + 2) * step values, (height + 2) * step rows, the first
//     cell being ((x0 - 1) * step, (y0 - 1) * step)
//   level: 0 at 100% and above; each level up halves the picture
export function renderRect(cells, width, height, x0, y0, level, style) {
  const step = 1 << level;
  const grid = level ? downsample(cells, (width + 2) * step, width + 2, height + 2, step) : cells;
  return shade(grid, width, height, x0, y0, step, style);
}
