// A map as a PNG picture (Phase 7): at 1, 2 or 4 screen pixels a cell, with
// the layers chosen. 4096 cells at 4x is 16,384 pixels a side: a quarter of a
// gigapixel, a gigabyte as one canvas. So the picture is never one canvas: it
// is made in horizontal strips (a few megapixels each), and each strip's rows
// go straight into the PNG's compressed stream (CompressionStream "deflate",
// which is the zlib format PNG wants). The result is a Blob, which the browser
// may keep on disk rather than in the page's memory.
//
// Rows are filtered as PNG allows, to compress well: a row that repeats the
// one above (every row but the first of each cell's row, when cells are 2 or 4
// pixels tall) is "Up", which makes it all zeros; the others are "Sub", which
// makes a run of one colour all zeros after its first pixel.
//
// The pure part (CRC, chunks, filters, the writer) runs under Node:
// tests/js/map_export_test.mjs.
import { territoryPixels } from "./political.js";
import { drawOverlays } from "./pins.js";

export const SCALES = [1, 2, 4];
export const MAX_SIDE_PX = 16_384;
const STRIP_PIXELS = 2 * 1024 * 1024;     // pixels in one strip at most (8 MB of RGBA)
const PIECE_BYTES = 1024 * 1024;           // rows filtered between two pauses, so the page stays free
const BATCH = 16;                          // ground tiles in one worker job, as the view sends them
const SIGNATURE = Uint8Array.of(137, 80, 78, 71, 13, 10, 26, 10);

// --- the PNG format (pure) ---

let crcTable = null;
export function crc32(bytes, crc = 0) {
  if (!crcTable) {
    crcTable = new Uint32Array(256);
    for (let n = 0; n < 256; n += 1) {
      let c = n;
      for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1;
      crcTable[n] = c >>> 0;
    }
  }
  crc = ~crc >>> 0;
  for (let i = 0; i < bytes.length; i += 1) crc = crcTable[(crc ^ bytes[i]) & 255] ^ (crc >>> 8);
  return ~crc >>> 0;
}

const ascii = (text) => Uint8Array.from(text, (c) => c.charCodeAt(0));

// One PNG chunk: length, type, data, CRC of type and data.
export function pngChunk(type, data) {
  const out = new Uint8Array(12 + data.length);
  const view = new DataView(out.buffer);
  view.setUint32(0, data.length);
  out.set(ascii(type), 4);
  out.set(data, 8);
  view.setUint32(8 + data.length, crc32(out.subarray(4, 8 + data.length)));
  return out;
}

// The signature and IHDR of an 8-bit RGBA picture.
export function pngHead(width, height) {
  const ihdr = new Uint8Array(13);
  const view = new DataView(ihdr.buffer);
  view.setUint32(0, width);
  view.setUint32(4, height);
  ihdr.set([8, 6, 0, 0, 0], 8);   // 8 bits, RGBA, deflate, adaptive filters, no interlace
  const out = new Uint8Array(SIGNATURE.length + 25);
  out.set(SIGNATURE, 0);
  out.set(pngChunk("IHDR", ihdr), SIGNATURE.length);
  return out;
}

export const pngTail = () => pngChunk("IEND", new Uint8Array(0));

// Rows of RGBA pixels as PNG stores them: each row starts with its filter.
// `rows` rows of `width` pixels from `rgba`; `first` is the first row's number
// in the whole picture and `repeat` how many rows each cell's row spans (a
// row that isn't a cell's first repeats the one above: Up).
export function filterRows(rgba, width, rows, first = 0, repeat = 1) {
  const stride = width * 4, out = new Uint8Array(rows * (stride + 1));
  for (let r = 0; r < rows; r += 1) {
    const at = r * (stride + 1), from = r * stride;
    if (r > 0 && (first + r) % repeat !== 0) {
      out[at] = 2;   // Up
      for (let i = 0; i < stride; i += 1) out[at + 1 + i] = (rgba[from + i] - rgba[from - stride + i]) & 255;
    } else {
      out[at] = 1;   // Sub
      for (let i = 0; i < 4 && i < stride; i += 1) out[at + 1 + i] = rgba[from + i];
      for (let i = 4; i < stride; i += 1) out[at + 1 + i] = (rgba[from + i] - rgba[from + i - 4]) & 255;
    }
  }
  return out;
}

// Write a PNG of width x height, asking `strip(y, rows)` for its RGBA rows a
// strip at a time ({ rgba, rows }), in order. Returns a Blob. `progress(done)`
// (0 to 1) after each strip; `signal` stops it (an AbortError).
export async function writePng(width, height, stripRows, strip, { repeat = 1, progress = () => {}, signal = null } = {}) {
  const parts = [pngHead(width, height)];
  const stream = new CompressionStream("deflate");
  const writer = stream.writable.getWriter();
  const reading = (async () => {
    const reader = stream.readable.getReader();
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      if (value.length) parts.push(pngChunk("IDAT", value));
    }
  })();
  try {
    for (let y = 0; y < height; y += stripRows) {
      if (signal?.aborted) throw new DOMException("Export cancelled.", "AbortError");
      const rows = Math.min(stripRows, height - y);
      const { rgba } = await strip(y, rows);
      // Filtered a piece at a time, with a pause between, so no task holds the
      // page long. A piece's first row is Sub (Up would need the row before it).
      const stride = width * 4, per = Math.max(1, Math.floor(PIECE_BYTES / stride));
      for (let r = 0; r < rows; r += per) {
        const n = Math.min(per, rows - r);
        await writer.write(filterRows(rgba.subarray(r * stride, (r + n) * stride), width, n, y + r, repeat));
        await new Promise((done) => setTimeout(done, 0));
      }
      progress(Math.min(1, (y + rows) / height));
    }
    // A Cancel during the last strip still counts: nothing is saved.
    if (signal?.aborted) throw new DOMException("Export cancelled.", "AbortError");
    await writer.close();
  } catch (error) {
    writer.abort(error).catch(() => {});
    await reading.catch(() => {});
    throw error;
  }
  await reading;
  parts.push(pngTail());
  return new Blob(parts, { type: "image/png" });
}

// The picture's size at a scale, and whether a side would be too long.
export function exportSize(width, height, scale) {
  const w = width * scale, h = height * scale;
  return { width: w, height: h, fits: w <= MAX_SIDE_PX && h <= MAX_SIDE_PX };
}

// Map rows in one strip: a whole number of chunks (64 cells), as many as keep
// the strip under STRIP_PIXELS.
export function bandCells(width, scale) {
  return 64 * Math.max(1, Math.min(8, Math.floor(STRIP_PIXELS / (width * scale * scale * 64))));
}

// --- the map's picture, strip by strip (needs a page: OffscreenCanvas) ---

// view: the MapView (its model, renderer style, stamps, territories, places).
// options: { scale, territories, stamps, layers: [overlay layer ids] }.
export async function exportMap(view, { scale = 1, territories = true, stamps = true, layers = [] }, { progress, signal } = {}) {
  const model = view.model, style = view.compileStyle({ heightView: false });
  const width = model.width * scale, height = model.height * scale;
  const band = bandCells(model.width, scale);
  const small = new OffscreenCanvas(model.width, band);
  const sctx = small.getContext("2d");
  const big = new OffscreenCanvas(width, band * scale);
  const bctx = big.getContext("2d", { willReadFrequently: true });
  const chosen = new Set(layers);
  const overlayLayers = (view.editor.placing.layers || []).filter((layer) => chosen.has(layer.id)).map((layer) => ({ ...layer, visible: true }));
  const placing = view.editor.placing;
  const colours = placing.colours();
  const territoryRgb = (number) => view.territoryRgb(number);

  return writePng(width, height, band * scale, async (y) => {
    const y0 = y / scale, rows = Math.min(band, model.height - y0);
    // Ground: one pixel a cell, by the map's own rules (terrain.js), made by the
    // view's workers as its tiles are, a tile (64 cells) at a time.
    sctx.clearRect(0, 0, small.width, small.height);
    const across = Math.ceil(model.width / 64);
    const wanted = [];
    for (let ty = y0 / 64; ty < (y0 + rows) / 64; ty += 1) {
      for (let tx = 0; tx < across; tx += 1) wanted.push({ key: ty * 64 + tx, tx, ty, ...view.renderer.cellsFor(0, tx * 64, ty * 64, 64, 64) });
    }
    const jobs = [];
    for (let i = 0; i < wanted.length; i += BATCH) {
      const tiles = wanted.slice(i, i + BATCH);
      const transfer = tiles.flatMap((t) => [t.cells, t.elevation, t.river].filter(Boolean).map((plane) => plane.buffer));
      jobs.push(view.renderer.pool.run({ op: "tiles", level: 0, style, tiles }, { transfer }));
    }
    for (const made of await Promise.all(jobs)) {
      for (const { key, bitmap } of made) {
        sctx.drawImage(bitmap, (key % 64) * 64, Math.floor(key / 64) * 64 - y0);
        bitmap.close();
      }
    }
    for (let ty = y0 / 64; ty < (y0 + rows) / 64; ty += 1) {
      for (let tx = 0; tx < across; tx += 1) {
        if (territories && model.territory) {
          const pixels = territoryPixels(model.territory, model.stride, model.width, model.height, 0, tx, ty, territoryRgb);
          if (pixels) {
            const tile = new OffscreenCanvas(64, 64);
            tile.getContext("2d").putImageData(new ImageData(pixels, 64, 64), 0, 0);
            sctx.drawImage(tile, tx * 64, ty * 64 - y0);
          }
        }
        if (stamps && view.stamps) {
          view.stamps.startFrame();   // no share of time here: every tile is drawn
          const picture = view.stamps.tile(0, tx, ty);
          if (picture) sctx.drawImage(picture, tx * 64, ty * 64 - y0);
        }
      }
      await new Promise((done) => setTimeout(done, 0));
    }
    // Up to the scale, sharp; then places drawn at that size.
    bctx.setTransform(1, 0, 0, 1, 0, 0);
    bctx.clearRect(0, 0, big.width, big.height);
    bctx.imageSmoothingEnabled = false;
    bctx.drawImage(small, 0, 0, model.width, rows, 0, 0, width, rows * scale);
    if (overlayLayers.length) {
      drawOverlays(bctx, overlayLayers, { left: 0, top: -y0 * scale, zoom: scale, scale, width, height: rows * scale },
        { colours, icons: placing.library.pinSprites, cluster: false });
    }
    await new Promise((done) => setTimeout(done, 0));   // the page breathes between strips
    return { rgba: bctx.getImageData(0, 0, width, rows * scale).data };
  }, { repeat: scale, progress, signal });
}

// --- the dialog: the scale, the layers, then the picture ---

// Save a Blob as a file, as the app's other exports do.
function saveBlob(blob, name) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  link.hidden = true;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}

const fileSafe = (title) => (title || "Map").replace(/[\/:*?"<>|]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 80) || "Map";

export async function exportDialog(view, { h, dialogShell, announce, formatDate }) {
  const model = view.model;
  const dialog = dialogShell("Export the map as a picture");
  const scales = SCALES.map((scale) => {
    const size = exportSize(model.width, model.height, scale);
    const input = h("input", { type: "radio", name: "scale", value: String(scale), checked: scale === 1, disabled: !size.fits });
    return h("label", { class: "map-export-option" }, input,
      `${scale}× (${size.width.toLocaleString()} × ${size.height.toLocaleString()} pixels)`);
  });
  const date = view.political?.date;
  const territories = h("input", { type: "checkbox", name: "territories", checked: Boolean(view.politicalOn && model.territory) , disabled: !model.territory });
  const stamps = h("input", { type: "checkbox", name: "stamps", checked: true });
  const layers = (view.editor.placing.layers || []).map((layer) => h("label", { class: "map-export-option" },
    h("input", { type: "checkbox", name: "layer", value: layer.id, checked: layer.visible }), layer.name || "Unnamed layer"));
  const meter = h("progress", { class: "map-export-progress", max: "100", value: "0", hidden: true, "aria-label": "Making the picture" });
  const status = h("p", { class: "form-hint", role: "status" });
  const error = h("p", { class: "form-error", role: "alert" });
  const go = h("button", { type: "submit", class: "button primary" }, "Export");
  const cancel = h("button", { type: "button", class: "button ghost" }, "Cancel");
  const form = h("form", { class: "dialog-body", method: "dialog" },
    h("fieldset", { class: "map-export-group" }, h("legend", {}, "Pixels a cell"), ...scales),
    h("fieldset", { class: "map-export-group" }, h("legend", {}, "What it shows"),
      h("p", { class: "form-hint" }, "The ground always, with its relief and rivers."),
      h("label", { class: "map-export-option" }, territories, date ? `Territories, as at ${formatDate(date)}` : "Territories (the base)"),
      h("label", { class: "map-export-option" }, stamps, "Stamps"),
      layers.length ? h("p", { class: "form-hint" }, "Layers of places:") : null, ...layers),
    meter, status, error,
    h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }), cancel, go));
  dialog.append(form);
  document.body.append(dialog);
  let running = null;
  cancel.addEventListener("click", () => (running ? running.abort() : dialog.close("")));
  dialog.addEventListener("cancel", (event) => { if (running) { event.preventDefault(); running.abort(); } });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = new FormData(form);
    const scale = Number(values.get("scale") || 1);
    const chosen = { scale, territories: values.get("territories") === "on", stamps: values.get("stamps") === "on", layers: values.getAll("layer") };
    running = new AbortController();
    go.disabled = true;
    meter.hidden = false;
    error.textContent = "";
    status.textContent = "Making the picture…";
    const started = performance.now();
    try {
      const blob = await exportMap(view, chosen, {
        signal: running.signal,
        progress: (done) => { meter.value = String(Math.round(done * 100)); },
      });
      const name = `${fileSafe(view.doc?.title)} (${scale}x).png`;
      saveBlob(blob, name);
      view.lastExport = { name, bytes: blob.size, ms: performance.now() - started, scale };
      announce(`Saved ${name}.`);
      dialog.close("ok");
    } catch (failure) {
      if (failure.name === "AbortError") {
        status.textContent = "";
        announce("Export cancelled.");
        dialog.close("");
      } else {
        error.textContent = `Couldn't make the picture. ${failure.message || ""}`;
        status.textContent = "";
      }
    } finally {
      running = null;
      go.disabled = false;
      meter.hidden = true;
    }
  });
  dialog.showModal();
  scales[0].querySelector("input").focus();
}
