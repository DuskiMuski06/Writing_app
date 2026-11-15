// How painted terrain looks, as plain arithmetic: the same cells, seed and
// terrains always give the same pixels. Shared by the page (a brush stroke is
// redrawn at once), the worker (whole tiles) and the tests (under Node).
//
// What a cell is, before its colour: below the sea level it is sea, in one of
// the sea's depth bands (unless its terrain is land that keeps above water);
// else, under a river, it is river; else its own terrain.
//
// A pixel's colour, in this order:
// 1. Unpainted: clear, so the paper shows. River: the river colour (rivers
//    take no part in edges or shorelines: their banks stay as they are).
// 2. Shoreline: land with water beside it (above, below, left or right) takes
//    the shore colour; water with land beside it takes the foam colour.
// 3. Contour: land on a contour line takes its ramp's darkest colour.
// 4. Edge: a cell touching a terrain of higher priority (any of its eight
//    neighbours) takes that terrain's outline colour if it has one; otherwise
//    it is mixed with it by a 2 x 2 ordered dither, more of the other terrain
//    the more of its neighbours are that terrain (one, two or three pixels in
//    four).
// 5. Texture: a colour of the terrain's own ramp, picked by a hash of the
//    cell's place and the map's seed and weighted toward the ramp's middle; or
//    its pattern, repeated, if it has one.
// Land's texture (also where edges mix it) is then moved along its ramp by the
// hillshade (map/shading.js); a pattern is tinted instead.
//
// Below 100% a pixel stands for a square of cells and takes the terrain most of
// them have (downsample), their mean elevation, and river if a line of river
// crosses it; the same rules then run on those pixels.
//
// The height-map view draws each pixel's elevation as a grey instead.
import { LIGHTS, depthBand, lineDownsample, meanDownsample, onContour, shadeShift, tint } from "./shading.js";

const SLOTS = 16;
// How many sixteenths each colour of a ramp gets, dark to light, by ramp length.
const WEIGHTS = { 1: [16], 2: [8, 8], 3: [2, 12, 2], 4: [2, 6, 6, 2], 5: [1, 3, 8, 3, 1], 6: [1, 2, 5, 5, 2, 1] };
const BAYER = [0, 2, 3, 1];   // the 2 x 2 dither's order: [y & 1][x & 1]
const MAX_DITHER = 3;         // of 4: an edge cell is never wholly the other terrain
export const RIVER = 256;     // what a cell is, past the 255 terrain numbers: river,
export const SEA = 257;       // then the sea's depth bands, shallowest first
export const MAX_SEA = 8;
const VALUES = SEA + MAX_SEA;
const GREYS = new Uint32Array(256);   // the height-map view's colours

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

for (let z = 0; z < 256; z += 1) GREYS[z] = new Uint32Array(new Uint8Array([z, z, z, 255]).buffer)[0];

// Everything drawing needs to know about a map's terrains and relief, in typed
// arrays and plain numbers (so it can be sent to a worker as it is).
//   table: the map's terrain table (cell value n is table[n - 1], a terrain id)
//   terrains: the world's library, [{ id, ramp, priority, is_water, keep_above_water, outline, pattern }]
//     pattern: { width, height, pixels } with pixels "#rrggbb" strings row by row, or absent
//   shore, foam, unknown, river: "#rrggbb"; sea: the sea's colours, shallow to deep
//   seaLevel: 0 to 255 (0: no sea); depthStep: levels a depth band spans
//   light: "n" to "nw"; bands: 0 (no hillshade) or 2 to 5; contour: levels between lines (0: none)
//   heightView: draw elevation as grey
//   width, height: the map's size in cells (cells past it are never sea)
export function compileStyle({
  table = [], terrains = [], seed = 0, shore = "#d8c690", foam = "#e6f2f4", unknown = "#808080",
  sea = ["#4b95b3"], river = "#3f88b4", depthStep = 12, seaLevel = 0, light = "nw", bands = 0, contour = 0,
  heightView = false, width = 1 << 30, height = 1 << 30,
} = {}) {
  const byId = new Map(terrains.map((terrain) => [terrain.id, terrain]));
  const seaColours = (sea.length ? sea : ["#4b95b3"]).slice(0, MAX_SEA);
  const style = {
    seed: seed >>> 0,
    shore: pixel(shore),
    foam: pixel(foam),
    river: pixel(river),
    water: new Uint8Array(VALUES),
    keep: new Uint8Array(256),              // land that keeps above water
    priority: new Uint16Array(VALUES),
    outline: new Uint32Array(VALUES),       // 0: none
    pick: new Uint16Array(VALUES * SLOTS),  // [value * 16 + slot] -> index into `ramp` (past 255 with many terrains)
    ramp: null,                             // every terrain's ramp colours, one after another
    rampFirst: new Uint32Array(VALUES),     // where each value's ramp is in `ramp`, both ends included
    rampLast: new Uint32Array(VALUES),
    flat: new Uint32Array(VALUES),          // the middle of the ramp: the terrain's one colour (swatches, the minimap's legend)
    patternWidth: new Uint8Array(VALUES),   // 0: no pattern
    patternHeight: new Uint8Array(VALUES),
    patternStart: new Uint32Array(VALUES),
    pattern: null,
    seaLevel: Math.max(0, Math.min(255, seaLevel | 0)),
    seaBands: seaColours.length,
    depthStep: Math.max(1, depthStep | 0),
    light: LIGHTS[light] || LIGHTS.nw,
    bands: [2, 3, 4, 5].includes(bands) ? bands : 0,
    contour: contour >= 2 ? Math.min(255, contour | 0) : 0,
    heightView: Boolean(heightView),
    width, height,
  };
  // Elevation is read only when something is drawn from it.
  style.needsElevation = Boolean(style.seaLevel || style.bands || style.contour || style.heightView);
  const ramp = [], pattern = [];
  // River and the sea's bands: one colour each, and water.
  const flatRamp = (value, colour, rank) => {
    style.rampFirst[value] = style.rampLast[value] = ramp.length;
    style.pick.fill(ramp.length, value * SLOTS, (value + 1) * SLOTS);
    style.flat[value] = pixel(colour);
    ramp.push(style.flat[value]);
    style.water[value] = 1;
    style.priority[value] = rank;
  };
  // Shallower bands rank higher, so each one's edge dithers into the deeper one.
  const later = [[RIVER, river, 0], ...seaColours.map((colour, band) => [SEA + band, colour, seaColours.length - band])];
  for (let value = 1; value < 256; value += 1) {
    // A value the table doesn't explain, or whose terrain is gone from the
    // library, is drawn flat in a plain colour and takes no part in edges.
    const terrain = byId.get(table[value - 1]);
    const colours = terrain ? terrain.ramp : [unknown];
    const start = ramp.length;
    for (const colour of colours) ramp.push(pixel(colour));
    style.rampFirst[value] = start;
    style.rampLast[value] = ramp.length - 1;
    const weights = WEIGHTS[colours.length] || WEIGHTS[1];
    let slot = 0;
    weights.forEach((count, index) => {
      for (let i = 0; i < count; i += 1) style.pick[value * SLOTS + slot++] = start + (colours.length in WEIGHTS ? index : 0);
    });
    style.flat[value] = ramp[start + Math.floor(colours.length / 2)];
    if (!terrain) continue;
    style.water[value] = terrain.is_water ? 1 : 0;
    style.keep[value] = terrain.keep_above_water && !terrain.is_water ? 1 : 0;
    style.priority[value] = terrain.priority || 0;
    style.outline[value] = terrain.outline ? pixel(terrain.outline) : 0;
    if (terrain.pattern?.width && terrain.pattern.pixels?.length === terrain.pattern.width * terrain.pattern.height) {
      style.patternWidth[value] = terrain.pattern.width;
      style.patternHeight[value] = terrain.pattern.height;
      style.patternStart[value] = pattern.length;
      for (const colour of terrain.pattern.pixels) pattern.push(pixel(colour));
    }
  }
  for (const [value, colour, rank] of later) flatRamp(value, colour, rank);
  style.ramp = Uint32Array.from(ramp);
  style.pattern = Uint32Array.from(pattern);
  return style;
}

// A terrain's own colour at a cell, before any edge: its pattern, or its ramp;
// `shift` steps lighter (or darker, below 0) along the ramp for the hillshade.
export function textureAt(style, value, x, y, shift = 0) {
  const width = style.patternWidth[value];
  if (width) {
    const colour = style.pattern[style.patternStart[value] + (y % style.patternHeight[value]) * width + (x % width)];
    return shift ? tint(colour, shift) : colour;
  }
  let at = style.pick[value * SLOTS + (cellHash(x, y, style.seed) >>> 28)];
  if (shift) {
    at += shift;
    if (at < style.rampFirst[value]) at = style.rampFirst[value];
    else if (at > style.rampLast[value]) at = style.rampLast[value];
  }
  return style.ramp[at];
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

// What each pixel of a grid is (see the top): sea bands and river laid over the
// terrain. Returns a Uint16Array, or the terrain itself when there's neither.
//   px0, py0: the grid's first pixel, counted in pixels of this level
export function effective(grid, elevation, river, width, height, px0, py0, step, style) {
  const sea = elevation ? style.seaLevel : 0;
  if (!sea && !river) return grid;
  const out = new Uint16Array(width * height);
  const right = Math.ceil(style.width / step), bottom = Math.ceil(style.height / step);
  const { keep, depthStep, seaBands } = style;
  for (let j = 0; j < height; j += 1) {
    const py = py0 + j, rowInside = py >= 0 && py < bottom;
    for (let i = 0; i < width; i += 1) {
      const at = j * width + i, value = grid[at];
      const px = px0 + i;
      if (sea && rowInside && px >= 0 && px < right && elevation[at] < sea && !keep[value]) {
        out[at] = SEA + depthBand(sea, elevation[at], depthStep, seaBands);
      } else if (river && river[at]) out[at] = RIVER;
      else out[at] = value;
    }
  }
  return out;
}

// The pixels of a width x height rectangle, as a Uint32Array (see `pixel`).
//   grid: what each pixel is (terrain values, or `effective`'s) for the
//     rectangle and one more all round it: (width + 2) x (height + 2), rows across
//   x0, y0: the rectangle's first pixel, counted in pixels of this level
//   step: cells a pixel stands for along a side (1 at 100% and above)
//   elevation: the same grid's elevations, or null (no hillshade or contours)
export function shade(grid, width, height, x0, y0, step, style, elevation = null) {
  const out = new Uint32Array(width * height);
  const stride = width + 2;
  const { water, priority, outline } = style;
  const bands = elevation ? style.bands : 0, every = elevation ? style.contour : 0;
  const hasRiver = grid instanceof Uint16Array;
  const near = (value) => (value === RIVER ? 0 : value);   // rivers make no edges
  for (let j = 0; j < height; j += 1) {
    for (let i = 0; i < width; i += 1) {
      const at = (j + 1) * stride + i + 1;
      const value = grid[at];
      if (!value) continue;
      if (value === RIVER) {
        out[j * width + i] = style.river;
        continue;
      }
      const x = (x0 + i) * step, y = (y0 + j) * step;
      let n = grid[at - stride], s = grid[at + stride], w = grid[at - 1], e = grid[at + 1];
      let nw = grid[at - stride - 1], ne = grid[at - stride + 1], sw = grid[at + stride - 1], se = grid[at + stride + 1];
      if (hasRiver) {
        n = near(n); s = near(s); w = near(w); e = near(e); nw = near(nw); ne = near(ne); sw = near(sw); se = near(se);
      }
      const wet = water[value];
      // Land's light and shadow, and whether it's on a contour line.
      let shift = 0, contour = false;
      if (!wet && (bands || every)) {
        if (bands) {
          const zn = elevation[at - stride], zs = elevation[at + stride], zw = elevation[at - 1], ze = elevation[at + 1];
          const znw = elevation[at - stride - 1], zne = elevation[at - stride + 1], zsw = elevation[at + stride - 1], zse = elevation[at + stride + 1];
          const sx = (zne + 2 * ze + zse) - (znw + 2 * zw + zsw), sy = (zsw + 2 * zs + zse) - (znw + 2 * zn + zne);
          if (sx || sy) shift = shadeShift(sx, sy, step, style.light, bands);
        }
        if (every) contour = onContour(elevation, at, stride, every);
      }
      if (n === value && s === value && w === value && e === value && nw === value && ne === value && sw === value && se === value) {
        out[j * width + i] = contour ? style.ramp[style.rampFirst[value]] : textureAt(style, value, x, y, shift);
        continue;
      }
      if ((n && water[n] !== wet) || (s && water[s] !== wet) || (w && water[w] !== wet) || (e && water[e] !== wet)) {
        out[j * width + i] = wet ? style.foam : style.shore;
        continue;
      }
      if (contour) {
        out[j * width + i] = style.ramp[style.rampFirst[value]];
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
      if (!top) out[j * width + i] = textureAt(style, value, x, y, shift);
      else if (outline[top]) out[j * width + i] = outline[top];
      else {
        const mixed = BAYER[((y0 + j) & 1) << 1 | ((x0 + i) & 1)] < Math.min(MAX_DITHER, count);
        const chosen = mixed ? top : value;
        out[j * width + i] = textureAt(style, chosen, x, y, water[chosen] ? 0 : shift);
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
//   planes: { elevation, river } over the same cells, each optional (a cell
//     past the map's edge takes the elevation of the nearest one on it)
export function renderRect(cells, width, height, x0, y0, level, style, planes = null) {
  const step = 1 << level;
  const gw = width + 2, gh = height + 2, cellStride = gw * step;
  let elevation = null, river = null;
  if (planes?.elevation && style.needsElevation) {
    elevation = level ? meanDownsample(planes.elevation, cellStride, gw, gh, step) : planes.elevation;
  }
  if (style.heightView && elevation) {
    const out = new Uint32Array(width * height);
    for (let j = 0; j < height; j += 1) {
      for (let i = 0; i < width; i += 1) out[j * width + i] = GREYS[elevation[(j + 1) * gw + i + 1]];
    }
    return out;
  }
  if (planes?.river) river = level ? lineDownsample(planes.river, cellStride, gw, gh, step) : planes.river;
  let grid = level ? downsample(cells, cellStride, gw, gh, step) : cells;
  grid = effective(grid, elevation, river, gw, gh, x0 - 1, y0 - 1, step, style);
  return shade(grid, width, height, x0, y0, step, style, elevation);
}
