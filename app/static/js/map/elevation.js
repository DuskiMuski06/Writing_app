// The height brush, as plain arithmetic: what a cell's elevation becomes under
// it. map/editor.js applies it; the tests run it under Node.
//
// A stroke changes each cell it covers once, from what the cell held before the
// stroke, however often the brush passes over it: going over a place again in
// the same stroke adds nothing, so a stroke always does the same to the same
// cells. Raising a hill higher is another stroke.
//   raise, lower: by `strength` levels
//   flatten: `strength` percent of the way to the height where the stroke began
//   smooth: `strength` percent of the way to the mean of the cell and its eight
//     neighbours (as they were before the stroke)
//   set: to `value`

export const HEIGHT_MODES = [
  { id: "raise", label: "Raise" },
  { id: "lower", label: "Lower" },
  { id: "flatten", label: "Flatten" },
  { id: "smooth", label: "Smooth" },
  { id: "set", label: "Set to" },
];

const clampLevel = (value) => (value < 0 ? 0 : value > 255 ? 255 : value);

//   before: the cell's elevation before the stroke
//   strength: 1 to 100; value: 0 to 255 (set); target: 0 to 255 (flatten);
//   mean: the 3 x 3 mean before the stroke (smooth)
export function heightValue(mode, before, { strength = 8, value = 128, target = before, mean = before } = {}) {
  switch (mode) {
    case "raise": return clampLevel(before + strength);
    case "lower": return clampLevel(before - strength);
    case "flatten": return clampLevel(before + Math.round(((target - before) * strength) / 100));
    case "smooth": return clampLevel(before + Math.round(((mean - before) * strength) / 100));
    case "set": return clampLevel(Math.round(value));
    default: return before;
  }
}

// The mean of a cell and its neighbours that are on the map, as `read(x, y)`
// gives them (the elevations before the stroke).
export function meanAround(read, x, y, width, height) {
  let sum = 0, count = 0;
  for (let dy = -1; dy <= 1; dy += 1) {
    const ny = y + dy;
    if (ny < 0 || ny >= height) continue;
    for (let dx = -1; dx <= 1; dx += 1) {
      const nx = x + dx;
      if (nx < 0 || nx >= width) continue;
      sum += read(nx, ny);
      count += 1;
    }
  }
  return sum / count;
}
