// Relief, as plain arithmetic: how a cell's slope lights or shades it, how deep
// the sea is over it, and where contour lines go. Shared by the page, the
// workers and the tests (under Node), like map/terrain.js, which uses it.
//
// Hillshade: the slope at a pixel is a 3 x 3 Sobel of the elevation around it;
// the surface's tilt toward or away from the light (one of eight directions,
// 45 degrees up) is cut into a few bands, and each band moves the pixel's
// colour one step lighter or darker along its terrain's own ramp. Flat ground
// is in the middle band, so a map that was never given heights looks as it
// always did.

const H = Math.SQRT1_2;
// Toward the light, as a unit vector: x right, y down the map, z up.
export const LIGHTS = {
  n: { x: 0, y: -H, z: H }, ne: { x: 0.5, y: -0.5, z: H }, e: { x: H, y: 0, z: H }, se: { x: 0.5, y: 0.5, z: H },
  s: { x: 0, y: H, z: H }, sw: { x: -0.5, y: 0.5, z: H }, w: { x: -H, y: 0, z: H }, nw: { x: -0.5, y: -0.5, z: H },
};
export const LIGHT_NAMES = {
  n: "north", ne: "north-east", e: "east", se: "south-east", s: "south", sw: "south-west", w: "west", nw: "north-west",
};

export const EXAGGERATION = 0.25;   // a rise of one level a cell tilts the surface by about 14 degrees
export const BAND_WIDTH = 0.12;     // how much more or less light makes one band
// The steps a pixel can move along its ramp, darker (negative) to lighter, by
// how many bands there are. Shadows get the extra step: they read as relief more.
export const BAND_RANGE = { 2: [-1, 0], 3: [-1, 1], 4: [-2, 1], 5: [-2, 2] };

// The band of a pixel, as a step along its ramp (0 for flat ground).
//   sx, sy: the Sobel sums across and down (each 8 times the rise per pixel)
//   step: cells a pixel stands for (the slope is per cell)
//   light: one of LIGHTS; bands: 2 to 5 (0: no hillshade)
export function shadeShift(sx, sy, step, light, bands) {
  if (!bands || (sx === 0 && sy === 0)) return 0;
  const k = EXAGGERATION / (8 * step);
  const nx = -sx * k, ny = -sy * k;
  const lit = (nx * light.x + ny * light.y + light.z) / Math.sqrt(nx * nx + ny * ny + 1);
  const shift = Math.round((lit - light.z) / BAND_WIDTH);
  const [low, high] = BAND_RANGE[bands];
  return shift < low ? low : shift > high ? high : shift || 0;
}

// The Sobel sums at `at` in a grid of rows `stride` long: [across, down].
export function sobel(z, at, stride) {
  const nw = z[at - stride - 1], n = z[at - stride], ne = z[at - stride + 1];
  const w = z[at - 1], e = z[at + 1];
  const sw = z[at + stride - 1], s = z[at + stride], se = z[at + stride + 1];
  return [(ne + 2 * e + se) - (nw + 2 * w + sw), (sw + 2 * s + se) - (nw + 2 * n + ne)];
}

// Which of the sea's colours a cell takes (0 the shallowest), or -1 when it is
// above the sea: a band every `depthStep` levels below the sea level, the last
// band going on down.
export function depthBand(seaLevel, elevation, depthStep, bands) {
  if (elevation >= seaLevel) return -1;
  return Math.min(bands - 1, Math.floor((seaLevel - 1 - elevation) / depthStep));
}

// Whether a pixel is on a contour line: its level (elevation / every, rounded
// down) is above that of a neighbour above, below, left or right. Lines are
// drawn on the high side of each step.
export function onContour(z, at, stride, every) {
  const level = Math.floor(z[at] / every);
  return Math.floor(z[at - stride] / every) < level || Math.floor(z[at + stride] / every) < level
    || Math.floor(z[at - 1] / every) < level || Math.floor(z[at + 1] / every) < level;
}

// A grid of elevations shrunk by `step` each way: each value is the mean of its
// step x step cells, rounded down.
export function meanDownsample(cells, stride, width, height, step) {
  const out = new Uint8Array(width * height);
  const area = step * step;
  for (let py = 0; py < height; py += 1) {
    for (let px = 0; px < width; px += 1) {
      let sum = 0;
      const row0 = py * step * stride + px * step;
      for (let dy = 0; dy < step; dy += 1) {
        const row = row0 + dy * stride;
        for (let dx = 0; dx < step; dx += 1) sum += cells[row + dx];
      }
      out[py * width + px] = Math.floor(sum / area);
    }
  }
  return out;
}

// A grid of river marks shrunk by `step` each way: a pixel is river when at
// least half a side's worth of its cells are (a line through the square has
// about `step` of them), so a river one cell wide still shows zoomed out.
export function lineDownsample(cells, stride, width, height, step) {
  const out = new Uint8Array(width * height);
  const enough = Math.max(1, step >> 1);
  for (let py = 0; py < height; py += 1) {
    for (let px = 0; px < width; px += 1) {
      let count = 0;
      const row0 = py * step * stride + px * step;
      for (let dy = 0; dy < step && count < enough; dy += 1) {
        const row = row0 + dy * stride;
        for (let dx = 0; dx < step; dx += 1) count += cells[row + dx] ? 1 : 0;
      }
      out[py * width + px] = count >= enough ? 1 : 0;
    }
  }
  return out;
}

// A colour moved toward black (steps < 0) or white, for a pattern pixel, which
// has no ramp to move along: a sixth of the way for each step.
export function tint(colour, steps) {
  const bytes = new Uint8Array(new Uint32Array([colour]).buffer);
  const share = Math.min(1, Math.abs(steps) / 6), toward = steps > 0 ? 255 : 0;
  for (let i = 0; i < 3; i += 1) bytes[i] = Math.round(bytes[i] + (toward - bytes[i]) * share);
  return new Uint32Array(bytes.buffer)[0];
}
