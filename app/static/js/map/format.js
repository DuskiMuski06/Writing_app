// Binary formats for painted maps: region files and chunk packs. The twin of
// app/map_format.py; both must read and write the same bytes. No imports, so it
// runs on the page, in a worker and under Node.

export const CHUNK = 64, CELLS = 4096, RAW_SIZE = 8192, REGION_SIDE = 8, GROUND = 1, POLITICAL = 2, MAX_PAYLOAD = 16384;
const MAGIC = [0x57, 0x4d, 0x52, 0x47];        // "WMRG"
const PACK_MAGIC = [0x57, 0x4d, 0x43, 0x48];   // "WMCH"
const VERSION = 1;
const HEADER = 10, ENTRY = 12, PACK_HEADER = 12, PACK_ITEM = 8;
const MAP_CHUNKS = 64, MAX_PACK_ITEMS = 4096;

let table = null;
export function crc32(bytes) {
    if (!table) {
        table = new Uint32Array(256);
        for (let n = 0; n < 256; n++) {
            let c = n;
            for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
            table[n] = c >>> 0;
        }
    }
    let crc = 0xffffffff;
    for (let i = 0; i < bytes.length; i++) crc = table[(crc ^ bytes[i]) & 0xff] ^ (crc >>> 8);
    return (crc ^ 0xffffffff) >>> 0;
}

// Runs bytes through a (de)compression stream. With a limit, stops reading as soon as
// the output passes it, so a tiny stream can't expand without bound.
async function pump(bytes, stream, limit) {
    const writer = stream.writable.getWriter();
    const reader = stream.readable.getReader();
    const feed = writer.write(bytes).then(() => writer.close());
    feed.catch(() => {});   // a read failure below is the error worth reporting
    const parts = [];
    let total = 0;
    try {
        for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            parts.push(value);
            total += value.length;
            if (limit !== undefined && total > limit) {
                reader.cancel().catch(() => {});
                throw new Error("A map chunk doesn't have the expected size.");
            }
        }
        await feed;
    } catch (e) {
        if (e.message === "A map chunk doesn't have the expected size.") throw e;
        throw new Error("A map chunk isn't a valid compressed block.");
    }
    const out = new Uint8Array(total);
    let at = 0;
    for (const p of parts) { out.set(p, at); at += p.length; }
    return out;
}

export function inflate(bytes, limit) {
    return pump(bytes, new DecompressionStream("deflate"), limit);
}

export function deflate(bytes) {
    return pump(bytes, new CompressionStream("deflate"));
}

function view(buffer) {
    const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
    return { bytes, dv: new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength) };
}

const hasMagic = (bytes, magic) => magic.every((b, i) => bytes[i] === b);

export function parseRegion(buffer) {
    const { bytes, dv } = view(buffer);
    if (bytes.length < HEADER) throw new Error("This region file is too short to be a map region.");
    if (!hasMagic(bytes, MAGIC)) throw new Error("This isn't a map region file.");
    if (dv.getUint16(4, true) !== VERSION) throw new Error("This region file was written by a different version of the app.");
    if (dv.getUint16(6, true) !== CHUNK) throw new Error("This region file uses a chunk size the app doesn't support.");
    const side = dv.getUint8(8), kind = dv.getUint8(9);
    if (side < 1 || side > 16) throw new Error("This region file has an unsupported size.");
    if (kind !== GROUND && kind !== POLITICAL) throw new Error("This region file holds an unknown kind of map layer.");
    const tableEnd = HEADER + side * side * ENTRY;
    if (bytes.length < tableEnd) throw new Error("This region file is cut short in its chunk table.");
    const chunks = new Map(), corrupt = [];
    for (let index = 0; index < side * side; index++) {
        const at = HEADER + index * ENTRY;
        const offset = dv.getUint32(at, true), length = dv.getUint32(at + 4, true), crc = dv.getUint32(at + 8, true);
        if (length === 0) continue;
        if (length > MAX_PAYLOAD || offset < tableEnd || offset + length > bytes.length) { corrupt.push(index); continue; }
        const payload = bytes.subarray(offset, offset + length);
        if (crc32(payload) !== crc) { corrupt.push(index); continue; }
        chunks.set(index, payload);
    }
    return { kind, side, chunks, corrupt };
}

export async function unpackChunk(payload) {
    const raw = await inflate(payload, RAW_SIZE);
    if (raw.length !== RAW_SIZE) throw new Error("A map chunk doesn't have the expected size.");
    return raw;
}

export function packChunk(raw) {
    if (raw.length !== RAW_SIZE) throw new Error("A chunk must be exactly " + RAW_SIZE + " bytes.");
    return deflate(raw);
}

export function buildRegion(kind, chunks, side = REGION_SIDE) {
    if (kind !== GROUND && kind !== POLITICAL) throw new Error("Unknown kind of map layer.");
    if (!(side >= 1 && side <= 16)) throw new Error("A region must be 1 to 16 chunks on a side.");
    const count = side * side;
    const get = chunks instanceof Map ? (i) => chunks.get(i) : (i) => chunks[i];
    const keys = chunks instanceof Map ? [...chunks.keys()] : Object.keys(chunks).map(Number);
    for (const k of keys) {
        if (!Number.isInteger(k) || k < 0 || k >= count) throw new Error("A chunk index is outside the region.");
    }
    const start = HEADER + count * ENTRY;
    let total = start;
    for (let i = 0; i < count; i++) total += get(i)?.length ?? 0;
    const out = new Uint8Array(total);
    const dv = new DataView(out.buffer);
    out.set(MAGIC, 0);
    dv.setUint16(4, VERSION, true);
    dv.setUint16(6, CHUNK, true);
    dv.setUint8(8, side);
    dv.setUint8(9, kind);
    let pos = start;
    for (let i = 0; i < count; i++) {
        const payload = get(i);
        if (!payload || payload.length === 0) continue;
        const at = HEADER + i * ENTRY;
        dv.setUint32(at, pos, true);
        dv.setUint32(at + 4, payload.length, true);
        dv.setUint32(at + 8, crc32(payload), true);
        out.set(payload, pos);
        pos += payload.length;
    }
    return out;
}

export function buildChunkPack(kind, items) {
    let total = PACK_HEADER;
    for (const it of items) total += PACK_ITEM + (it.payload?.length ?? 0);
    const out = new Uint8Array(total);
    const dv = new DataView(out.buffer);
    out.set(PACK_MAGIC, 0);
    dv.setUint16(4, VERSION, true);
    dv.setUint8(6, kind);
    dv.setUint8(7, 0);
    dv.setUint32(8, items.length, true);
    let pos = PACK_HEADER;
    for (const { cx, cy, payload } of items) {
        const len = payload?.length ?? 0;
        dv.setUint16(pos, cx, true);
        dv.setUint16(pos + 2, cy, true);
        dv.setUint32(pos + 4, len, true);
        if (len) out.set(payload, pos + PACK_ITEM);
        pos += PACK_ITEM + len;
    }
    return out;
}

export function parseChunkPack(buffer) {
    const { bytes, dv } = view(buffer);
    if (bytes.length < PACK_HEADER) throw new Error("This chunk upload is too short.");
    if (!hasMagic(bytes, PACK_MAGIC)) throw new Error("This isn't a map chunk upload.");
    if (dv.getUint16(4, true) !== VERSION) throw new Error("This chunk upload was written by a different version of the app.");
    const kind = dv.getUint8(6);
    if (kind !== GROUND && kind !== POLITICAL) throw new Error("This chunk upload holds an unknown kind of map layer.");
    if (dv.getUint8(7) !== 0) throw new Error("This chunk upload has unexpected header bytes.");
    const count = dv.getUint32(8, true);
    if (count > MAX_PACK_ITEMS) throw new Error("This chunk upload has too many chunks.");
    let pos = PACK_HEADER;
    const seen = new Set(), items = [];
    for (let n = 0; n < count; n++) {
        if (pos + PACK_ITEM > bytes.length) throw new Error("This chunk upload is cut short.");
        const cx = dv.getUint16(pos, true), cy = dv.getUint16(pos + 2, true), length = dv.getUint32(pos + 4, true);
        pos += PACK_ITEM;
        if (cx >= MAP_CHUNKS || cy >= MAP_CHUNKS) throw new Error("A chunk in this upload is outside the map.");
        const key = cy * MAP_CHUNKS + cx;
        if (seen.has(key)) throw new Error("This chunk upload names the same chunk twice.");
        seen.add(key);
        if (length > MAX_PAYLOAD) throw new Error("A chunk in this upload is too large.");
        if (pos + length > bytes.length) throw new Error("This chunk upload is cut short.");
        items.push({ cx, cy, payload: bytes.subarray(pos, pos + length) });
        pos += length;
    }
    if (pos !== bytes.length) throw new Error("This chunk upload has extra bytes at the end.");
    return { kind, items };
}

export function regionOf(cx, cy, side = REGION_SIDE) {
    return { rx: Math.floor(cx / side), ry: Math.floor(cy / side), index: (((cy % side) + side) % side) * side + (((cx % side) + side) % side) };
}
