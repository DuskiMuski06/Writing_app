// Drawing the overlay layers onto the map's canvas, over the ground and the
// stamps: regions (a tinted fill and an outline), paths (solid, dashed or
// dotted), pins (a shape in a colour, or a world's own icon) and labels (text
// with a halo of the paper's colour, so it reads on any terrain).
//
// Regions and paths are in cells, so they grow with the zoom; pins and labels
// keep their size on screen. Pins that fall close together on screen are drawn
// as one round badge with how many there are (map/overlays.js clusterPins).
// Positions are canvas pixels (device pixels); `scale` is the device pixel ratio.
import { PIN_SHAPES, clusterPins, layerShows } from "./overlays.js";

const PIN = 7;              // px: a pin's half-size at 100% screen scaling
const CLUSTER = 28;         // px: pins closer than this on screen are one badge
const LABEL_SIZES = { small: 12, medium: 15, large: 20 };
const DASHES = { solid: [], dashed: [8, 6], dotted: [2, 5] };

export const labelPixels = (size, scale) => (LABEL_SIZES[size] || LABEL_SIZES.medium) * scale;

// A shape's outline around (x, y), r pixels from its middle to its edge.
function shapePath(ctx, shape, x, y, r) {
  ctx.beginPath();
  switch (shape) {
    case "square": ctx.rect(x - r * 0.85, y - r * 0.85, r * 1.7, r * 1.7); break;
    case "triangle": ctx.moveTo(x, y - r); ctx.lineTo(x + r, y + r * 0.8); ctx.lineTo(x - r, y + r * 0.8); ctx.closePath(); break;
    case "diamond": ctx.moveTo(x, y - r); ctx.lineTo(x + r, y); ctx.lineTo(x, y + r); ctx.lineTo(x - r, y); ctx.closePath(); break;
    case "star":
      for (let i = 0; i < 10; i += 1) {
        const angle = -Math.PI / 2 + (i * Math.PI) / 5, reach = i % 2 ? r * 0.45 : r * 1.1;
        ctx[i ? "lineTo" : "moveTo"](x + reach * Math.cos(angle), y + reach * Math.sin(angle));
      }
      ctx.closePath();
      break;
    case "flag": ctx.moveTo(x - r * 0.7, y + r); ctx.lineTo(x - r * 0.7, y - r); ctx.lineTo(x + r, y - r * 0.45); ctx.lineTo(x - r * 0.7, y + r * 0.1); ctx.closePath(); break;
    case "cross":
      ctx.rect(x - r * 0.3, y - r, r * 0.6, r * 2);
      ctx.rect(x - r, y - r * 0.3, r * 2, r * 0.6);
      break;
    default: ctx.arc(x, y, r, 0, Math.PI * 2);   // dot and ring
  }
}

// One pin: its shape filled with its colour and edged with the paper's, or the
// world's own icon (a picture keeps its colours), at its size on screen.
export function drawPin(ctx, pin, x, y, { scale, colours, icons }) {
  const r = PIN * scale;
  const picture = pin.icon && !PIN_SHAPES.includes(pin.icon) ? icons?.get(pin.icon) : null;
  if (picture) {
    const side = Math.round(r * 2.4);
    ctx.drawImage(picture, Math.round(x - side / 2), Math.round(y - side / 2), side, side);
    return;
  }
  const shape = PIN_SHAPES.includes(pin.icon) ? pin.icon : "dot";
  shapePath(ctx, shape, x, y, r);
  ctx.lineWidth = Math.max(1.5, 2 * scale);
  ctx.strokeStyle = colours.paper;
  ctx.fillStyle = pin.color || colours.accent;
  if (shape === "ring") {
    ctx.stroke();
    shapePath(ctx, "ring", x, y, r * 0.55);
    ctx.lineWidth = Math.max(2, 3 * scale);
    ctx.strokeStyle = pin.color || colours.accent;
    ctx.stroke();
    return;
  }
  ctx.stroke();
  ctx.fill();
}

function drawCluster(ctx, x, y, count, { scale, colours }) {
  const r = (count > 99 ? 13 : 11) * scale;
  ctx.beginPath();
  ctx.arc(x, y, r, 0, Math.PI * 2);
  ctx.fillStyle = colours.accent;
  ctx.fill();
  ctx.lineWidth = Math.max(1.5, 2 * scale);
  ctx.strokeStyle = colours.paper;
  ctx.stroke();
  ctx.fillStyle = colours.onAccent;
  ctx.font = `600 ${Math.round(11 * scale)}px system-ui, sans-serif`;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(count > 999 ? "999+" : String(count), x, y + 0.5);
}

export function drawLabel(ctx, label, x, y, { scale, colours }) {
  ctx.font = `600 ${Math.round(labelPixels(label.size, scale))}px system-ui, sans-serif`;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.lineJoin = "round";
  ctx.lineWidth = Math.max(2, 3 * scale);
  ctx.strokeStyle = colours.paper;
  ctx.strokeText(label.text, x, y);
  ctx.fillStyle = label.color || colours.ink;
  ctx.fillText(label.text, x, y);
}

// Every layer shown at this zoom. `view` is { left, top, zoom, scale, width,
// height }; `colours` { accent, onAccent, paper, ink }; `icons` the world's own
// pin icons by id; `selected` a Set of item ids drawn with a frame; `editing`
// { kind, item } whose vertices get handles. Returns the clusters drawn, as
// [{ x, y, layer, pins: [pin, …] }] in canvas pixels, for a click to zoom into.
export function drawOverlays(ctx, layers, view, { colours, icons, selected = new Set(), editing = null, cluster = true }) {
  const { left, top, zoom, scale, width, height } = view;
  const sx = (x) => left + x * zoom, sy = (y) => top + y * zoom;
  const margin = 40 * scale;
  const onScreen = (x, y) => x > -margin && y > -margin && x < width + margin && y < height + margin;
  const visibleBox = (points) => {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const [x, y] of points) {
      if (x < x0) x0 = x;
      if (x > x1) x1 = x;
      if (y < y0) y0 = y;
      if (y > y1) y1 = y;
    }
    return sx(x1) > -margin && sy(y1) > -margin && sx(x0) < width + margin && sy(y0) < height + margin;
  };
  const clusters = [];
  ctx.save();
  for (const layer of layers) {
    if (!layerShows(layer, zoom)) continue;
    ctx.globalAlpha = layer.opacity ?? 1;
    for (const region of layer.regions) {
      if (!visibleBox(region.points)) continue;
      ctx.beginPath();
      region.points.forEach(([x, y], i) => ctx[i ? "lineTo" : "moveTo"](sx(x), sy(y)));
      ctx.closePath();
      ctx.fillStyle = region.color || colours.accent;
      ctx.globalAlpha = (layer.opacity ?? 1) * 0.22;
      ctx.fill();
      ctx.globalAlpha = layer.opacity ?? 1;
      ctx.lineWidth = Math.max(1, 1.5 * scale);
      ctx.strokeStyle = region.color || colours.accent;
      ctx.stroke();
    }
    for (const path of layer.paths) {
      if (!visibleBox(path.points)) continue;
      ctx.beginPath();
      path.points.forEach(([x, y], i) => ctx[i ? "lineTo" : "moveTo"](sx(x), sy(y)));
      ctx.lineWidth = (path.width || 2) * scale;
      ctx.lineCap = path.style === "dotted" ? "round" : "butt";
      ctx.lineJoin = "round";
      ctx.setLineDash((DASHES[path.style] || []).map((d) => d * scale));
      ctx.strokeStyle = path.color || colours.ink;
      ctx.stroke();
      ctx.setLineDash([]);
    }
    const places = [], shown = [];
    for (const pin of layer.pins) {
      const x = sx(pin.x), y = sy(pin.y);
      if (!onScreen(x, y)) continue;
      places.push([x, y]);
      shown.push(pin);
    }
    const groups = cluster ? clusterPins(places, CLUSTER * scale, left, top) : places.map(([x, y], i) => ({ x, y, pins: [i] }));
    for (const group of groups) {
      if (group.pins.length === 1) {
        const [x, y] = places[group.pins[0]];
        drawPin(ctx, shown[group.pins[0]], x, y, { scale, colours, icons });
      } else {
        drawCluster(ctx, group.x, group.y, group.pins.length, { scale, colours });
        clusters.push({ x: group.x, y: group.y, layer, pins: group.pins.map((i) => shown[i]) });
      }
    }
    for (const label of layer.labels) {
      const x = sx(label.x), y = sy(label.y);
      if (onScreen(x, y)) drawLabel(ctx, label, x, y, { scale, colours });
    }
  }
  ctx.globalAlpha = 1;
  // The selection on top: a frame round each selected item, handles on the one being edited.
  if (selected.size) {
    ctx.lineWidth = Math.max(1, scale);
    ctx.setLineDash([4 * scale, 3 * scale]);
    for (const layer of layers) {
      if (!layerShows(layer, zoom)) continue;
      for (const kind of ["pins", "regions", "paths", "labels"]) {
        for (const item of layer[kind]) {
          if (!selected.has(item.id)) continue;
          const box = frameOf(ctx, kind, item, { sx, sy, scale });
          ctx.strokeStyle = colours.paper;
          ctx.lineDashOffset = 0;
          ctx.strokeRect(box.x, box.y, box.w, box.h);
          ctx.strokeStyle = colours.accent;
          ctx.lineDashOffset = 3.5 * scale;
          ctx.strokeRect(box.x, box.y, box.w, box.h);
        }
      }
    }
    ctx.setLineDash([]);
    ctx.lineDashOffset = 0;
  }
  if (editing && (editing.kind === "regions" || editing.kind === "paths")) {
    const h = 4 * scale;
    for (const [x, y] of editing.item.points) {
      ctx.fillStyle = colours.paper;
      ctx.fillRect(sx(x) - h - 1, sy(y) - h - 1, 2 * h + 2, 2 * h + 2);
      ctx.fillStyle = colours.accent;
      ctx.fillRect(sx(x) - h, sy(y) - h, 2 * h, 2 * h);
    }
  }
  ctx.restore();
  return clusters;
}

// The screen box round an item, a little larger than it.
function frameOf(ctx, kind, item, { sx, sy, scale }) {
  const pad = 4 * scale;
  if (kind === "pins") {
    const r = PIN * scale + pad;
    return { x: sx(item.x) - r, y: sy(item.y) - r, w: 2 * r, h: 2 * r };
  }
  if (kind === "labels") {
    ctx.font = `600 ${Math.round(labelPixels(item.size, scale))}px system-ui, sans-serif`;
    const w = ctx.measureText(item.text).width, hgt = labelPixels(item.size, scale);
    return { x: sx(item.x) - w / 2 - pad, y: sy(item.y) - hgt / 2 - pad, w: w + 2 * pad, h: hgt + 2 * pad };
  }
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of item.points) {
    x0 = Math.min(x0, sx(x)); x1 = Math.max(x1, sx(x));
    y0 = Math.min(y0, sy(y)); y1 = Math.max(y1, sy(y));
  }
  return { x: x0 - pad, y: y0 - pad, w: x1 - x0 + 2 * pad, h: y1 - y0 + 2 * pad };
}

// A label's half-width and half-height on screen, for finding it under the pointer.
export function labelExtent(ctx, label, scale) {
  ctx.save();
  ctx.font = `600 ${Math.round(labelPixels(label.size, scale))}px system-ui, sans-serif`;
  const w = ctx.measureText(label.text).width;
  ctx.restore();
  return { w: w / 2, h: labelPixels(label.size, scale) / 2 };
}
