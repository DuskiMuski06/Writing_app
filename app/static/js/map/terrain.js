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
//    the shore colour; water with land beside it takes the foam colour. With a
//    look, water two pixels from land (or touching it corner to corner) takes
//    the look's coast-ring colour: the shallows.
// 3. Contour: land on a contour line takes its ramp's darkest colour.
// 4. Edge: a cell touching a terrain of higher priority (any of its eight
//    neighbours) takes that terrain's outline colour if it has one. Otherwise,
//    without a look, it is mixed with it by a 2 x 2 ordered dither, more of the
//    other terrain the more of its neighbours are that terrain (one, two or
//    three pixels in four). With a look, land beside a higher land terrain
//    (above, below, left or right) takes that terrain's rim colour: a crisp
//    one-pixel border; water still dithers into water.
// 5. Motif (with a look): the terrain's little pictures (trees, dunes, tufts,
//    peaks…), scattered on a jittered grid by a hash of the place and the seed.
//    A picture is only put where its corners and foot are all on its own
//    terrain, and only its pixels over that terrain are drawn; where two
//    overlap, the one whose foot is lower stands in front.
// 6. Texture: its pattern, repeated, if it has one. Else, without a look, a
//    colour of the terrain's own ramp, picked by a hash of the cell's place and
//    the map's seed and weighted toward the ramp's middle. With a look, a
//    smooth noise over the place, cut into a few bands of the ramp with a 4 x 4
//    ordered dither where bands meet (patches, not static); or fields of crops
//    with hedges (the look's "fields" fill).
// Land's texture (also where edges mix it) is then moved along its ramp by the
// hillshade (map/shading.js); a pattern or a field is tinted instead.
//
// A look (app/map_data/looks.json) has a day and a night. By day the terrains'
// own ramps are used; by night each built-in terrain has a night ramp of its
// own, and every other colour (a world's own terrains, patterns, the sea when
// the night doesn't name it) is darkened toward blue by `nightColour`.
//
// Below 100% a pixel stands for a square of cells and takes the terrain most of
// them have (downsample), their mean elevation, and river if a line of river
// crosses it; the same rules then run on those pixels. Motifs keep their size in
// pixels at every level (they are symbols, not things of a size).
//
// The height-map view draws each pixel's elevation as a grey instead.
import { LIGHTS, depthBand, lineDownsample, meanDownsample, onContour, shadeShift, tint } from "./shading.js";

const SLOTS = 16;
// How many sixteenths each colour of a ramp gets, dark to light, by ramp length.
const WEIGHTS = { 1: [16], 2: [8, 8], 3: [2, 12, 2], 4: [2, 6, 6, 2], 5: [1, 3, 8, 3, 1], 6: [1, 2, 5, 5, 2, 1] };
const BAYER = [0, 2, 3, 1];   // the 2 x 2 dither's order: [y & 1][x & 1]
const BAYER4 = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5];   // the 4 x 4 dither's: [(y & 3) * 4 + (x & 3)]
const MAX_DITHER = 3;         // of 4: an edge cell is never wholly the other terrain
export const RIVER = 256;     // what a cell is, past the 255 terrain numbers: river,
export const SEA = 257;       // then the sea's depth bands, shallowest first
export const MAX_SEA = 8;
const VALUES = SEA + MAX_SEA;
const GREYS = new Uint32Array(256);   // the height-map view's colours
// How a terrain's own colour is made (style.mode).
export const SCATTER = 0, NOISE = 1, FIELDS = 2;
const FIELD_W = 9, FIELD_H = 6;      // cells: a field of crops
const NIGHT = { keep: 0.4, tint: [0.6, 0.7, 1.0], scale: 0.45, add: [12, 16, 36] };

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

// A whole number from a piece of text (FNV-1a): a terrain's own noise and motifs.
export function textHash(text) {
  let h = 0x811c9dc5;
  for (let i = 0; i < text.length; i += 1) h = Math.imul(h ^ text.charCodeAt(i), 0x01000193);
  return h >>> 0;
}

for (let z = 0; z < 256; z += 1) GREYS[z] = new Uint32Array(new Uint8Array([z, z, z, 255]).buffer)[0];

// [r, g, b] by night: some of the colour kept, the rest its brightness in blue
// greys, all of it darker, then a little night blue added.
//   rule: { keep, tint: [r, g, b], scale, add: [r, g, b] } (a look's derive_night)
export function nightRgb(r, g, b, rule = NIGHT) {
  const keep = rule?.keep ?? NIGHT.keep, tints = rule?.tint || NIGHT.tint, scale = rule?.scale ?? NIGHT.scale, add = rule?.add || NIGHT.add;
  const luma = 0.299 * r + 0.587 * g + 0.114 * b;
  return [r, g, b].map((c, i) => Math.max(0, Math.min(255, Math.round((keep * c + (1 - keep) * luma * tints[i]) * scale + add[i]))));
}

export function nightColour(hex, rule = NIGHT) {
  const value = parseInt(String(hex).slice(1), 16);
  const [r, g, b] = nightRgb(value >> 16 & 255, value >> 8 & 255, value & 255, rule);
  return `#${((r << 16) | (g << 8) | b).toString(16).padStart(6, "0")}`;
}

// RGBA bytes (a stamp's picture) by night, in place; clear pixels stay clear.
export function nightPixels(data, rule = NIGHT) {
  for (let i = 0; i < data.length; i += 4) {
    if (!data[i + 3]) continue;
    const [r, g, b] = nightRgb(data[i], data[i + 1], data[i + 2], rule);
    data[i] = r; data[i + 1] = g; data[i + 2] = b;
  }
  return data;
}

// A colour part way toward another, as pixels.
function mix(a, b, share) {
  const x = new Uint8Array(Uint32Array.of(a).buffer), y = new Uint8Array(Uint32Array.of(b).buffer);
  for (let i = 0; i < 3; i += 1) x[i] = Math.round(x[i] + (y[i] - x[i]) * share);
  return new Uint32Array(x.buffer)[0];
}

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
//   look: app/map_data/looks.json, or null for the plain rules; time: "day" or "night"
// `margin`: how many pixels round a rectangle renderRect needs to be given
// (1 without a look; with one, enough for the largest motif and the shallows).
export function compileStyle({
  table = [], terrains = [], seed = 0, shore = "#d8c690", foam = "#e6f2f4", unknown = "#808080",
  sea = ["#4b95b3"], river = "#3f88b4", depthStep = 12, seaLevel = 0, light = "nw", bands = 0, contour = 0,
  heightView = false, width = 1 << 30, height = 1 << 30, look = null, time = "day",
} = {}) {
  const night = Boolean(look) && time === "night";
  const day = look?.times?.day || {}, dark = (night && look.times?.night) || {};
  const rule = look?.derive_night || NIGHT;
  const darken = (hex) => (night ? nightColour(hex, rule) : hex);
  // A colour of the look itself: the night's own, or the day's darkened.
  const lookColour = (key, fallback) => dark[key] || (day[key] ? darken(day[key]) : fallback);
  if (night) {
    shore = dark.shore || darken(shore);
    foam = dark.foam || darken(foam);
    river = dark.river || darken(river);
    sea = dark.sea?.length ? dark.sea : sea.map(darken);
  }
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
    // The look's (all zero without one):
    mode: new Uint8Array(VALUES),           // SCATTER, NOISE or FIELDS
    baseFirst: new Uint32Array(VALUES),     // the part of `ramp` the noise is cut into, both ends included
    baseLast: new Uint32Array(VALUES),
    noiseScale: new Float32Array(VALUES),   // cells across one patch of the noise
    noiseSeed: new Uint32Array(VALUES),
    rim: new Uint32Array(VALUES),           // the border drawn on lower land beside it
    hedge: new Uint32Array(VALUES),
    fieldFirst: new Uint32Array(VALUES),    // where each value's field colours are in `fields`
    fieldCount: new Uint8Array(VALUES),
    fields: null,
    fieldDark: null,                        // the same colours, furrowed
    motifs: [],                             // [{ value, grid, density, jitter, salt, width, height, sprites: [{ width, height, pixels }] }]
    rims: Boolean(look),
    coastRing: 0,
    margin: 1,
    time: night ? "night" : "day",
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
  const ramp = [], pattern = [], fields = [], fieldDark = [];
  const ink = look ? lookColour("ink", "#1d2a22") : "", highlight = look ? lookColour("highlight", "#ffffff") : "";
  const shadow = look ? lookColour("shadow", "#808080") : "";
  if (look) {
    const ring = lookColour("coast_ring", "");
    style.coastRing = ring ? pixel(ring) : 0;
    style.margin = 2;   // the shallows look two pixels out
  }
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
    // The look's word on this terrain: its day shape, with the night's colours over it.
    const dayShape = terrain && look ? day.terrains?.[terrain.id] || {} : {};
    const nightShape = terrain && night ? dark.terrains?.[terrain.id] || {} : {};
    const own = (key) => nightShape[key] ?? (dayShape[key] == null ? undefined
      : Array.isArray(dayShape[key]) ? dayShape[key].map(darken) : typeof dayShape[key] === "string" ? darken(dayShape[key]) : dayShape[key]);
    const colours = terrain ? (night ? nightShape.ramp || terrain.ramp.map(darken) : terrain.ramp) : [unknown];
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
    style.outline[value] = terrain.outline ? pixel(darken(terrain.outline)) : 0;
    const patterned = terrain.pattern?.width && terrain.pattern.pixels?.length === terrain.pattern.width * terrain.pattern.height;
    if (patterned) {
      style.patternWidth[value] = terrain.pattern.width;
      style.patternHeight[value] = terrain.pattern.height;
      style.patternStart[value] = pattern.length;
      for (const colour of terrain.pattern.pixels) pattern.push(pixel(darken(colour)));
    }
    if (!look) continue;

    // --- the look ---
    const n = colours.length;
    const extra = { ...(dayShape.extra ? Object.fromEntries(Object.entries(dayShape.extra).map(([k, v]) => [k, darken(v)])) : {}), ...(nightShape.extra || {}) };
    const terrainInk = own("ink") || ink;
    style.rim[value] = pixel(own("rim") || colours[0]);
    style.hedge[value] = pixel(own("hedge") || colours[0]);
    style.noiseSeed[value] = cellHash(textHash(terrain.id), 0x7e11, style.seed);
    style.noiseScale[value] = Math.max(2, Number(dayShape.scale) || 7);
    const [lo, hi] = Array.isArray(dayShape.base) ? dayShape.base : n <= 3 ? [0, n - 1] : [1, n - 2];
    const first = Math.max(0, Math.min(n - 1, lo | 0)), last = Math.max(first, Math.min(n - 1, hi | 0));
    style.baseFirst[value] = start + first;
    style.baseLast[value] = start + last;
    const crops = own("fields") || [];
    if (dayShape.fill === "fields" && crops.length) {
      style.mode[value] = FIELDS;
      style.fieldFirst[value] = fields.length;
      style.fieldCount[value] = Math.min(255, crops.length);
      for (const colour of crops.slice(0, 255)) {
        fields.push(pixel(colour));
        fieldDark.push(mix(pixel(colour), ramp[start], 0.4));
      }
    } else style.mode[value] = NOISE;
    if (patterned) continue;   // a pattern is the whole of the terrain's own picture
    // Motifs: each sprite's letters as this terrain's colours.
    const letter = (ch) => {
      switch (ch) {
        case "a": return colours[n - 1];
        case "b": return colours[Math.max(0, n - 2)];
        case "c": return colours[Math.min(1, n - 1)];
        case "d": return colours[0];
        case "k": return terrainInk;
        case "w": return highlight;
        case "s": return shadow;
        default: return extra[ch] || colours[Math.min(1, n - 1)];
      }
    };
    (dayShape.motifs || []).forEach((set, index) => {
      const sprites = (set.sprites || []).map((name) => look.sprites?.[name]).filter((rows) => rows?.length && rows[0].length)
        .map((rows) => {
          const w = rows[0].length, h = rows.length;
          const pixels = new Uint32Array(w * h);
          rows.forEach((row, y) => { for (let x = 0; x < w; x += 1) if (row[x] && row[x] !== ".") pixels[y * w + x] = pixel(letter(row[x])); });
          return { width: w, height: h, pixels };
        });
      if (!sprites.length) return;
      const grid = Math.max(2, Math.min(64, Number(set.grid) | 0 || 6));
      const motif = {
        value, grid, sprites,
        density: Math.max(0, Math.min(1, Number(set.density) || 0)),
        jitter: Math.max(1, Math.min(grid, Number(set.jitter) | 0 || grid)),
        salt: cellHash(textHash(terrain.id), index, 0x6d07),
        width: Math.max(...sprites.map((s) => s.width)),
        height: Math.max(...sprites.map((s) => s.height)),
      };
      style.motifs.push(motif);
      style.margin = Math.max(style.margin, motif.width, motif.height);
    });
  }
  for (const [value, colour, rank] of later) flatRamp(value, colour, rank);
  style.ramp = Uint32Array.from(ramp);
  style.pattern = Uint32Array.from(pattern);
  style.fields = Uint32Array.from(fields);
  style.fieldDark = Uint32Array.from(fieldDark);
  return style;
}

// Smooth noise from 0 to 1 over the plane, from the corners of a lattice.
function valueNoise(x, y, seed) {
  const ix = Math.floor(x), iy = Math.floor(y), fx = x - ix, fy = y - iy;
  const u = fx * fx * (3 - 2 * fx), v = fy * fy * (3 - 2 * fy);
  const a = cellHash(ix, iy, seed) / 4294967296, b = cellHash(ix + 1, iy, seed) / 4294967296;
  const c = cellHash(ix, iy + 1, seed) / 4294967296, d = cellHash(ix + 1, iy + 1, seed) / 4294967296;
  return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v;
}

// Three octaves of it, `scale` cells across the largest: patches with ragged edges.
export function patchNoise(x, y, scale, seed) {
  const s = 1 / scale;
  return (valueNoise(x * s, y * s, seed) * 4 + valueNoise(x * s * 2, y * s * 2, seed ^ 0x51ed) * 2 + valueNoise(x * s * 4, y * s * 4, seed ^ 0xa3c5)) / 7;
}

// The look's noise fill: an index into style.ramp. x, y: cells; px, py: pixels (the dither).
function noiseAt(style, value, x, y, px, py) {
  const n = patchNoise(x, y, style.noiseScale[value], style.noiseSeed[value]);
  const lo = style.baseFirst[value], hi = style.baseLast[value];
  const f = Math.max(0, Math.min(0.999, (n - 0.3) / 0.4)) * (hi - lo + 1);
  let i = Math.floor(f);
  const frac = f - i;
  if (frac > 0.6 && (BAYER4[(py & 3) * 4 + (px & 3)] + 0.5) / 16 < (frac - 0.6) * 2.5) i += 1;
  return Math.min(hi, lo + i);
}

// The look's fields: rows of fields of crops, each row's fields shifted, with
// hedges between and furrows across (only close up: they'd be noise far out).
function fieldAt(style, value, x, y, step, shift) {
  const seed = style.noiseSeed[value];
  const row = Math.floor(y / FIELD_H);
  const along = x + (cellHash(row, 0, seed) % FIELD_W);
  const h = cellHash(Math.floor(along / FIELD_W), row, seed ^ 0x2f17);
  const k = style.fieldFirst[value] + (h % style.fieldCount[value]);
  let colour;
  if (step <= 2 && (along % FIELD_W < step || y % FIELD_H < step)) colour = style.hedge[value];
  else if (step === 1 && ((h >>> 16) & 1 ? y % 2 === 0 : x % 2 === 0)) colour = style.fieldDark[k];
  else colour = style.fields[k];
  return shift ? tint(colour, shift) : colour;
}

// A terrain's own colour at a cell, before any edge: its pattern, or its ramp;
// `shift` steps lighter (or darker, below 0) along the ramp for the hillshade.
//   px, py: the pixel's place at this level (the look's dither); step: cells a pixel stands for
export function textureAt(style, value, x, y, shift = 0, px = x, py = y, step = 1) {
  const width = style.patternWidth[value];
  if (width) {
    const colour = style.pattern[style.patternStart[value] + (y % style.patternHeight[value]) * width + (x % width)];
    return shift ? tint(colour, shift) : colour;
  }
  const mode = style.mode[value];
  if (mode === FIELDS) return fieldAt(style, value, x, y, step, shift);
  let at = mode === NOISE ? noiseAt(style, value, x, y, px, py) : style.pick[value * SLOTS + (cellHash(x, y, style.seed) >>> 28)];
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

// The look's motifs over a rectangle: a picture's pixel for each pixel one
// covers (0: none), or null when there are none. Every placement is decided by
// its grid square's hash and the grid's cells alone, so neighbouring
// rectangles agree where they meet.
//   grid: what each pixel is, the rectangle and style.margin pixels all round it
export function motifLayer(grid, width, height, x0, y0, level, style) {
  const m = style.margin, stride = width + 2 * m, rows = height + 2 * m;
  const present = new Uint8Array(256);
  for (let k = 0; k < grid.length; k += 1) if (grid[k] < 256) present[grid[k]] = 1;
  const salt = Math.imul(level + 1, 0x632be5ab);
  let out = null, depth = null;
  for (const set of style.motifs) {
    if (!present[set.value]) continue;
    const { value, grid: g, jitter, sprites } = set;
    const threshold = Math.round(set.density * 65536);
    const seed = (style.seed ^ set.salt ^ salt) | 0;
    const fromX = Math.floor((x0 - set.width - jitter + 1) / g), toX = Math.floor((x0 + width - 1) / g);
    const fromY = Math.floor((y0 - set.height - jitter + 1) / g), toY = Math.floor((y0 + height - 1) / g);
    for (let gy = fromY; gy <= toY; gy += 1) {
      for (let gx = fromX; gx <= toX; gx += 1) {
        const h = cellHash(gx, gy, seed);
        if ((h & 0xffff) >= threshold) continue;
        const sprite = sprites[(h >>> 16) % sprites.length];
        const place = cellHash(gx, gy, seed ^ 0x5bd1e995);
        const ox = gx * g + (place & 0xffff) % jitter, oy = gy * g + (place >>> 16) % jitter;
        const sw = sprite.width, sh = sprite.height;
        if (ox + sw <= x0 || oy + sh <= y0 || ox >= x0 + width || oy >= y0 + height) continue;
        // Its corners and foot must all be on its own terrain.
        const lx = ox - x0 + m, ly = oy - y0 + m;
        if (lx < 0 || ly < 0 || lx + sw > stride || ly + sh > rows) continue;   // past the margin (never, with the style's own)
        const top = ly * stride + lx, bottom = (ly + sh - 1) * stride + lx;
        if (grid[top] !== value || grid[top + sw - 1] !== value || grid[bottom] !== value
          || grid[bottom + sw - 1] !== value || grid[bottom + (sw >> 1)] !== value) continue;
        out ??= new Uint32Array(width * height);
        depth ??= new Int32Array(width * height).fill(-0x7fffffff);
        const foot = (oy + sh - 1) * 32768 + ox + (sw >> 1);   // lower feet stand in front
        for (let sy = 0; sy < sh; sy += 1) {
          const py = oy + sy - y0;
          if (py < 0 || py >= height) continue;
          for (let sx = 0; sx < sw; sx += 1) {
            const colour = sprite.pixels[sy * sw + sx];
            const px = ox + sx - x0;
            if (!colour || px < 0 || px >= width || grid[(py + m) * stride + px + m] !== value) continue;
            const k = py * width + px;
            if (foot >= depth[k]) {
              depth[k] = foot;
              out[k] = colour;
            }
          }
        }
      }
    }
  }
  return out;
}

// The pixels of a width x height rectangle, as a Uint32Array (see `pixel`).
//   grid: what each pixel is (terrain values, or `effective`'s) for the
//     rectangle and style.margin more all round it, rows across
//   x0, y0: the rectangle's first pixel, counted in pixels of this level
//   step: cells a pixel stands for along a side (1 at 100% and above)
//   elevation: the same grid's elevations, or null (no hillshade or contours)
//   level: the zoom level (motifs are placed afresh at each)
export function shade(grid, width, height, x0, y0, step, style, elevation = null, level = 0) {
  const out = new Uint32Array(width * height);
  const m = style.margin || 1;
  const stride = width + 2 * m;
  const { water, priority, outline, rims, coastRing } = style;
  const bands = elevation ? style.bands : 0, every = elevation ? style.contour : 0;
  const hasRiver = grid instanceof Uint16Array;
  const near = (value) => (value === RIVER ? 0 : value);   // rivers make no edges
  const land = (value) => value && value !== RIVER && !water[value];
  const motif = style.motifs?.length ? motifLayer(grid, width, height, x0, y0, level, style) : null;
  for (let j = 0; j < height; j += 1) {
    for (let i = 0; i < width; i += 1) {
      const at = (j + m) * stride + i + m;
      const value = grid[at];
      if (!value) continue;
      if (value === RIVER) {
        out[j * width + i] = style.river;
        continue;
      }
      const x = (x0 + i) * step, y = (y0 + j) * step, px = x0 + i, py = y0 + j;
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
      const own = () => (motif && motif[j * width + i]) || textureAt(style, value, x, y, shift, px, py, step);
      if (n === value && s === value && w === value && e === value && nw === value && ne === value && sw === value && se === value) {
        if (wet && coastRing && (land(grid[at - 2 * stride]) || land(grid[at + 2 * stride]) || land(grid[at - 2]) || land(grid[at + 2]))) {
          out[j * width + i] = coastRing;
          continue;
        }
        out[j * width + i] = contour ? style.ramp[style.rampFirst[value]] : own();
        continue;
      }
      if ((n && water[n] !== wet) || (s && water[s] !== wet) || (w && water[w] !== wet) || (e && water[e] !== wet)) {
        out[j * width + i] = wet ? style.foam : style.shore;
        continue;
      }
      // The shallows: water two pixels from land, or touching it corner to corner.
      if (wet && coastRing && (land(nw) || land(ne) || land(sw) || land(se)
        || land(grid[at - 2 * stride]) || land(grid[at + 2 * stride]) || land(grid[at - 2]) || land(grid[at + 2]))) {
        out[j * width + i] = coastRing;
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
      if (top && outline[top]) out[j * width + i] = outline[top];
      else if (rims && !wet) {
        // The look's border: the highest land above this one, above, below, left or right.
        let edge = 0;
        for (const other of [n, e, s, w]) {
          if (!other || other === value || water[other] || priority[other] <= priority[value]) continue;
          if (!edge || priority[other] > priority[edge] || (priority[other] === priority[edge] && other < edge)) edge = other;
        }
        out[j * width + i] = edge ? style.rim[edge] : own();
      } else if (!top) out[j * width + i] = own();
      else {
        const mixed = BAYER[((y0 + j) & 1) << 1 | ((x0 + i) & 1)] < Math.min(MAX_DITHER, count);
        const chosen = mixed ? top : value;
        out[j * width + i] = textureAt(style, chosen, x, y, water[chosen] ? 0 : shift, px, py, step);
      }
    }
  }
  return out;
}

// The pixels of a rectangle at a zoom level, from the map's own cells.
//   cells: the terrain under the rectangle and style.margin pixels more all
//     round it: rows of (width + 2 * margin) * step values, (height + 2 *
//     margin) * step rows, the first cell being ((x0 - margin) * step,
//     (y0 - margin) * step)
//   level: 0 at 100% and above; each level up halves the picture
//   planes: { elevation, river } over the same cells, each optional (a cell
//     past the map's edge takes the elevation of the nearest one on it)
export function renderRect(cells, width, height, x0, y0, level, style, planes = null) {
  const step = 1 << level, m = style.margin || 1;
  const gw = width + 2 * m, gh = height + 2 * m, cellStride = gw * step;
  let elevation = null, river = null;
  if (planes?.elevation && style.needsElevation) {
    elevation = level ? meanDownsample(planes.elevation, cellStride, gw, gh, step) : planes.elevation;
  }
  if (style.heightView && elevation) {
    const out = new Uint32Array(width * height);
    for (let j = 0; j < height; j += 1) {
      for (let i = 0; i < width; i += 1) out[j * width + i] = GREYS[elevation[(j + m) * gw + i + m]];
    }
    return out;
  }
  if (planes?.river) river = level ? lineDownsample(planes.river, cellStride, gw, gh, step) : planes.river;
  let grid = level ? downsample(cells, cellStride, gw, gh, step) : cells;
  grid = effective(grid, elevation, river, gw, gh, x0 - m, y0 - m, step, style);
  return shade(grid, width, height, x0, y0, step, style, elevation, level);
}
