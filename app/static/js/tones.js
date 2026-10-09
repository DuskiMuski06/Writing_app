// A card type's colour, and readable variants of it for the current style.
//
// A type is coloured by a quick-pick tone (--tone-1 … --tone-6, one set per style)
// or by its own custom hex. That colour is never altered: fills mix it thinly, and
// for icons, borders and text two variants are derived, each the colour mixed toward
// the style's text colour in 5% steps until it reads on every ground in
// --tone-grounds (theme.css):
//   --tone-ui    3:1   icons, borders, outlines
//   --tone-text  4.5:1 text
// Each type's three values live in one generated stylesheet, so a style change
// rewrites that sheet and every element follows.
//
// The maths is plain functions (no DOM) so tests can run it under Node.

export const STEP = 5;
export const TARGET_UI = 3;
export const TARGET_TEXT = 4.5;

/** "#rrggbb", "rgb(…)", "rgba(…)" or "color(srgb r g b)" → [r, g, b] in 0–255. */
export function parseColor(text) {
  const value = String(text).trim();
  let match = value.match(/^#([0-9a-f]{6})$/i);
  if (match) return [0, 2, 4].map((i) => parseInt(match[1].slice(i, i + 2), 16));
  match = value.match(/^rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)/i);
  if (match) return match.slice(1, 4).map(Number);
  match = value.match(/^color\(srgb\s+([\d.e-]+)\s+([\d.e-]+)\s+([\d.e-]+)/i);
  if (match) return match.slice(1, 4).map((v) => Number(v) * 255);
  throw new Error(`Can't read the colour ${value}`);
}

export function luminance([r, g, b]) {
  const linear = (v) => {
    const c = v / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b);
}

export function contrast(a, b) {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (light + 0.05) / (dark + 0.05);
}

/** color-mix(in srgb, a weight%, b). */
export function mix(a, b, weight) {
  const w = weight / 100;
  return a.map((v, i) => v * w + b[i] * (1 - w));
}

/**
 * The largest share of `raw` (from `start` down, in STEP steps) whose mix with
 * `text` reaches `target` contrast on every ground. 0 is the text colour itself.
 */
export function readableWeight(raw, text, grounds, start, target) {
  for (let weight = start; weight > 0; weight -= STEP) {
    const colour = mix(raw, text, weight);
    if (grounds.every((ground) => contrast(colour, ground) >= target)) return weight;
  }
  return 0;
}

export const HEX = /^#[0-9a-fA-F]{6}$/;

// ---------- in the page ----------

/** A type's colour as CSS: its custom hex, else its tone (3 for no type). */
export function toneSource(cardType) {
  return cardType?.color || `var(--tone-${cardType?.tone || 3})`;
}

let probe = null;
function resolve(value) {
  if (!probe) {
    probe = document.createElement("span");
    probe.hidden = true;
    document.documentElement.append(probe);
  }
  probe.style.color = "";
  probe.style.color = value;
  return parseColor(getComputedStyle(probe).color);
}

/** What the current style asks of type colours (theme.css). */
export function styleInputs() {
  const root = getComputedStyle(document.documentElement);
  return {
    text: resolve("var(--text)"),
    grounds: root.getPropertyValue("--tone-grounds").split(",").map((ground) => resolve(ground.trim())),
    start: Number(root.getPropertyValue("--tone-mix-start")) || 100,
  };
}

/** CSS for the readable variants of `source` (any CSS colour) in the current style. */
export function variants(source, inputs = styleInputs()) {
  const raw = resolve(source);
  const at = (target) => `color-mix(in srgb, ${source} ${readableWeight(raw, inputs.text, inputs.grounds, inputs.start, target)}%, var(--text))`;
  return { ui: at(TARGET_UI), text: at(TARGET_TEXT) };
}

const known = new Map();  // css key → source
let sheet = null;

function writeSheet() {
  if (!known.size) return;
  sheet ??= document.head.appendChild(document.createElement("style"));
  const inputs = styleInputs();
  const lines = [...known].map(([key, source]) => {
    const { ui, text } = variants(source, inputs);
    return `  --type-${key}: ${source};\n  --type-${key}-ui: ${ui};\n  --type-${key}-text: ${text};`;
  });
  sheet.textContent = `:root {\n${lines.join("\n")}\n}`;
}

if (typeof document !== "undefined") document.addEventListener("stylechange", writeSheet);

const cssKey = (cardType) => (cardType?.id ? `t-${cardType.id.replace(/[^a-zA-Z0-9-]/g, "_")}` : "none");

/** Inline style for an element coloured by `cardType`: --tone, --tone-ui, --tone-text. */
export function toneStyle(cardType) {
  const key = cssKey(cardType);
  const source = toneSource(cardType);
  if (known.get(key) !== source) {
    known.set(key, source);
    writeSheet();
  }
  return { "--tone": `var(--type-${key})`, "--tone-ui": `var(--type-${key}-ui)`, "--tone-text": `var(--type-${key}-text)` };
}

/** Sets (or, with no type, clears) the tone properties on an element. */
export function setTone(el, cardType, { clear = false } = {}) {
  for (const [name, value] of Object.entries(toneStyle(cardType))) {
    if (clear) el.style.removeProperty(name);
    else el.style.setProperty(name, value);
  }
}
