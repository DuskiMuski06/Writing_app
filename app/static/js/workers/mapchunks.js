// Worker: the heavy parts of showing a map, off the page's thread.
//
// In:  { op: "region", buffer, defaultElevation }
//        a region file as fetched (map/format.js)
// Out: { kind, side, present, corrupt, terrain, elevation } for a ground region,
//      { kind, side, present, corrupt, territory } for a political one: every
//      chunk inflated into planes of side*64 cells a side (rows across the
//      region), absent and damaged chunks reading as unpainted. `present` has 1
//      for each chunk that was in the file; `corrupt` lists the damaged ones.
//
// In:  { op: "tiles", level, style, tiles: [{ key, tx, ty, cells, elevation, river }] }
//        style: the map's terrains and relief as map/terrain.js compiles them
//        cells: the terrain under each tile and the style's margin more all round it
//          (map/terrain.js renderRect); elevation and river: the same cells'
//          planes, or null
// Out: [{ key, bitmap }], each an ImageBitmap of TILE x TILE pixels
import { CELLS, CHUNK, GROUND, parseRegion, unpackChunk } from "../map/format.js";
import { renderRect } from "../map/terrain.js";
import { TILE } from "../map/tiles.js";
import { serve, transferring } from "../workerpool.js";

async function region({ buffer, defaultElevation }) {
  const { kind, side, chunks, corrupt } = parseRegion(buffer);
  const across = side * CHUNK;
  const present = new Uint8Array(side * side);
  const ground = kind === GROUND;
  const terrain = ground ? new Uint8Array(across * across) : null;
  const elevation = ground ? new Uint8Array(across * across).fill(defaultElevation) : null;
  const territory = ground ? null : new Uint16Array(across * across);
  const damaged = [...corrupt];
  await Promise.all([...chunks].map(async ([index, payload]) => {
    let raw;
    try {
      raw = await unpackChunk(payload);
    } catch {
      damaged.push(index);   // its checksum matched but it isn't a chunk: as damaged
      return;
    }
    present[index] = 1;
    const x0 = (index % side) * CHUNK, y0 = Math.floor(index / side) * CHUNK;
    if (ground) {
      for (let row = 0; row < CHUNK; row += 1) {
        const at = (y0 + row) * across + x0;
        terrain.set(raw.subarray(row * CHUNK, (row + 1) * CHUNK), at);
        elevation.set(raw.subarray(CELLS + row * CHUNK, CELLS + (row + 1) * CHUNK), at);
      }
    } else {
      const values = new Uint16Array(raw.buffer, raw.byteOffset, CELLS);
      for (let row = 0; row < CHUNK; row += 1) {
        territory.set(values.subarray(row * CHUNK, (row + 1) * CHUNK), (y0 + row) * across + x0);
      }
    }
  }));
  damaged.sort((a, b) => a - b);
  const result = { kind, side, present, corrupt: damaged, terrain, elevation, territory };
  return transferring(result, [present.buffer, ...[terrain, elevation, territory].filter(Boolean).map((plane) => plane.buffer)]);
}

async function tiles({ level, style, tiles: wanted }) {
  const made = await Promise.all(wanted.map(async ({ key, tx, ty, cells, elevation, river }) => {
    const pixels = renderRect(cells, TILE, TILE, tx * TILE, ty * TILE, level, style, { elevation, river });
    const image = new ImageData(new Uint8ClampedArray(pixels.buffer), TILE, TILE);
    return { key, bitmap: await createImageBitmap(image) };
  }));
  return transferring(made, made.map((tile) => tile.bitmap));
}

serve((job) => (job.op === "region" ? region(job) : tiles(job)));
