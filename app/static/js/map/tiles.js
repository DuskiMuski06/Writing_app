// The arithmetic of a map's picture, shared by the page and the worker (and run
// under Node by the tests): zoom steps, the tiles a view needs, and how cells
// become pixels.
//
// The picture is drawn from square tiles of TILE x TILE pixels. At 100% and
// above (level 0) a tile is one chunk, a pixel a cell, and the tile is drawn
// enlarged by a whole number. Below 100% each level halves the picture: at
// level n a tile covers 2^n chunks a side and a pixel stands for 2^n x 2^n
// cells, taking the terrain most of them have (never a blend of colours).
import { CHUNK } from "./format.js";

export const TILE = CHUNK;   // px a side
export const ZOOMS = [0.125, 0.25, 0.5, 1, 2, 3, 4, 6, 8, 12, 16];
export const MAX_LEVEL = 3;  // 1/8: the smallest picture, also what the minimap shows

// Zoom is screen pixels per cell. The level whose tiles a zoom is drawn from.
export function levelOf(zoom) {
  return zoom >= 1 ? 0 : Math.min(MAX_LEVEL, Math.round(Math.log2(1 / zoom)));
}

// Cells along one side of a tile at a level.
export const tileCells = (level) => CHUNK << level;

// Screen pixels along one side of a tile at a zoom.
export function tilePixels(zoom) {
  return zoom >= 1 ? TILE * zoom : TILE;
}

// How many tiles a level has across and down, for a map of this many cells.
export function tileCount(cells, level) {
  return Math.ceil(cells / tileCells(level));
}

// The zoom step after (direction 1) or before (-1) this one; the same at an end.
export function stepZoom(zoom, direction) {
  let index = 0;
  for (let i = 0; i < ZOOMS.length; i += 1) {
    if (Math.abs(ZOOMS[i] - zoom) < Math.abs(ZOOMS[index] - zoom)) index = i;
  }
  return ZOOMS[Math.max(0, Math.min(ZOOMS.length - 1, index + direction))];
}

// The largest zoom step at which a map of width x height cells fits in a view
// of viewWidth x viewHeight pixels (with a margin), or the smallest step.
export function fitZoom(width, height, viewWidth, viewHeight, margin = 16) {
  let best = ZOOMS[0];
  for (const zoom of ZOOMS) {
    if (width * zoom <= viewWidth - 2 * margin && height * zoom <= viewHeight - 2 * margin) best = zoom;
  }
  return best;
}

// The tiles a view shows: { level, x0, y0, x1, y1 } (x1 and y1 excluded), where
// `left` and `top` are the screen position of the map's first cell.
export function visibleTiles({ left, top, zoom, viewWidth, viewHeight, width, height }) {
  const level = levelOf(zoom);
  const size = tilePixels(zoom);
  const across = tileCount(width, level), down = tileCount(height, level);
  return {
    level,
    x0: Math.max(0, Math.floor(-left / size)),
    y0: Math.max(0, Math.floor(-top / size)),
    x1: Math.min(across, Math.ceil((viewWidth - left) / size)),
    y1: Math.min(down, Math.ceil((viewHeight - top) / size)),
  };
}

// A tile's pixels as RGBA bytes.
//   cells: the terrain of the tileCells(level)-square area the tile covers
//   palette: Uint32Array(256), a terrain's colour as the 4 bytes R, G, B, A in
//     memory order (0 for unpainted: left clear, so the paper shows)
// Level 0 is one pixel a cell. Above it, each pixel takes the terrain most of
// its cells have; on a tie, the one that got to that count first, reading
// across then down.
export function tilePixelsOf(cells, level, palette) {
  const out = new Uint32Array(TILE * TILE);
  if (level === 0) {
    for (let i = 0; i < out.length; i += 1) out[i] = palette[cells[i]];
    return new Uint8ClampedArray(out.buffer);
  }
  const step = 1 << level, side = TILE * step;
  const counts = new Uint16Array(256);
  for (let py = 0; py < TILE; py += 1) {
    for (let px = 0; px < TILE; px += 1) {
      let best = 0, bestCount = 0;
      const row0 = py * step * side + px * step;
      for (let dy = 0; dy < step; dy += 1) {
        const row = row0 + dy * side;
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
        const row = row0 + dy * side;
        for (let dx = 0; dx < step; dx += 1) counts[cells[row + dx]] = 0;
      }
      out[py * TILE + px] = palette[best];
    }
  }
  return new Uint8ClampedArray(out.buffer);
}

// "#rrggbb" as a palette entry (see tilePixelsOf), fully opaque.
export function paletteColour(hex) {
  const value = parseInt(hex.slice(1), 16);
  const bytes = new Uint8Array([value >> 16 & 255, value >> 8 & 255, value & 255, 255]);
  return new Uint32Array(bytes.buffer)[0];
}
