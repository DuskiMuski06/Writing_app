// Aztec-inspired: bold outlines with a light flat fill, codex style (hill, speech
// scroll, flower, water drop, flint blade, footprint). Dots above count like a day
// number. Original signs in that visual language, not copies of real glyphs.
import { registerScript } from "./registry.js";
import { dot, dotsAbove, signScript, spiral } from "./signs.js";

const tint = { fill: "currentColor", "fill-opacity": ".2" };

registerScript("aztec", {
  label: "Aztec-inspired",
  note: "free-standing signs · codex style",
  ...signScript({
    sw: 5,
    motifs: [
      [["path", { d: "M16,78 C18,46 32,30 50,30 C68,30 82,46 84,78 Q75,66 67,78 Q58,66 50,78 Q42,66 33,78 Q25,66 16,78 Z", ...tint }]],
      [["path", { d: spiral(46, 52, 2.0, 25) }], ["path", { d: "M60,66 L78,80" }]],
      [
        ["ellipse", { cx: 50, cy: 33, rx: 10, ry: 14, ...tint }],
        ["ellipse", { cx: 50, cy: 71, rx: 10, ry: 14, ...tint }],
        ["ellipse", { cx: 31, cy: 52, rx: 14, ry: 10, ...tint }],
        ["ellipse", { cx: 69, cy: 52, rx: 14, ry: 10, ...tint }],
        dot(50, 52, 5),
      ],
      [["path", { d: "M50,22 C70,48 76,62 50,82 C24,62 30,48 50,22 Z", ...tint }]],
      [["path", { d: "M50,20 L66,38 L58,46 L68,64 L50,84 L32,64 L42,46 L34,38 Z", ...tint }]],
      [["ellipse", { cx: 50, cy: 64, rx: 13, ry: 18, ...tint }], dot(34, 36, 4.5), dot(45, 29, 4.5), dot(56, 29, 4.5), dot(67, 36, 4.5)],
    ],
    accents: (a) => dotsAbove(a),  // accent N = N dots above
  }),
});
