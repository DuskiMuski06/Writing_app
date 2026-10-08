// Vellum: one unbroken line written with a slanted broad nib, left to right, so
// strokes thicken and thin; loops above and below the line run into the next letter.
import { flowScript } from "./flow.js";
import { registerScript } from "./registry.js";

registerScript("vellum", {
  label: "Vellum",
  note: "broad nib · left to right",
  ...flowScript({
    fam: "A",
    S: 46,
    tf: (x, y, S) => [(x + .28 * y) * S, -y * S],
    pen: { ang: Math.PI / 4, Lk: .18, base: 1 / 40 },
  }),
});
