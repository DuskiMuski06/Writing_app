// Maya-inspired: simple carved shapes with a little tilt (ring, cup, curl,
// crescent, cross, leaf). Dots above and a bar below work like the dot-and-bar
// numbers. Original signs in that visual language, not copies of real glyphs.
import { registerScript } from "./registry.js";
import { bar, dot, dotsAbove, signScript, spiral } from "./signs.js";

registerScript("maya", {
  label: "Maya-inspired",
  note: "free-standing signs",
  ...signScript({
    sw: 6,
    motifs: [
      [["circle", { cx: 50, cy: 52, r: 21 }]],
      [["path", { d: "M27,38 V54 C27,78 73,78 73,54 V38" }]],
      [["path", { d: spiral(50, 52, 1.75, 25) }]],
      [["path", { d: "M66,26 A28,28 0 1 0 66,78 A21,21 0 1 1 66,26 Z" }]],
      [["path", { d: "M50,28 V76 M27,52 H73" }], dot(36, 38, 4), dot(64, 38, 4), dot(36, 66, 4), dot(64, 66, 4)],
      [["path", { d: "M28,72 C28,44 48,30 74,30 C74,56 56,74 28,72 Z" }], ["path", { d: "M28,72 L62,40" }]],
    ],
    // 0 none, 1 one dot above, 2 two dots above, 3 bar below, 4 dot above plus bar below.
    accents: (a) => ({
      1: dotsAbove(1),
      2: dotsAbove(2),
      3: [bar(26, 86, 48, 9)],
      4: [...dotsAbove(1), bar(26, 86, 48, 9)],
    })[a] || [],
  }),
});
