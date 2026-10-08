// Dune: written right to left (inside its own SVG; the page direction never
// changes) with a steeply cut reed, so horizontals are thick and verticals thin.
// Low humps, cups and circles sit along the line.
import { flowScript } from "./flow.js";
import { registerScript } from "./registry.js";

registerScript("dune", {
  label: "Dune",
  note: "reed pen · right to left",
  ...flowScript({
    fam: "C",
    S: 46,
    tf: (x, y, S) => [-x * .95 * S, -y * .6 * S],
    pen: { ang: 70 * Math.PI / 180, Lk: .2, base: 1 / 40 },
  }),
});
