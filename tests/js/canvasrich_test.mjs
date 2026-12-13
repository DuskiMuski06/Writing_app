// A note's formatting model (kinds/canvasrich.js, §25 P5), run by
// tests/test_canvas_js.py under Node. Prints "ok" when every check passes.
import assert from "node:assert/strict";
import { lineRuns, spliceModel, toggleSpan, toggleLines, isOnAt, storedFormat, normalFormat, linesOf } from "../../app/static/js/kinds/canvasrich.js";

const m = (text, format = {}) => ({ text, format: normalFormat(format, Array.from(text).length, text.split("\n").length) });

// Bold on, off, and in the middle of a span.
{
  let model = m("alpha beta");
  ({ model } = toggleSpan(model, "bold", 0, 5));
  assert.deepEqual(storedFormat(model), { bold: [[0, 5]] });
  assert.equal(isOnAt(model, "bold", 1, 3), true);
  assert.equal(isOnAt(model, "bold", 3, 7), false);
  const both = toggleSpan(model, "bold", 3, 7);  // part lacks it: on for all
  assert.equal(both.on, true);
  assert.deepEqual(storedFormat(both.model), { bold: [[0, 7]] });
  const off = toggleSpan(both.model, "bold", 2, 4);
  assert.equal(off.on, false);
  assert.deepEqual(storedFormat(off.model), { bold: [[0, 2], [4, 7]] });
}

// Lines: heading and bullets, on and off; nothing formatted is null.
{
  let model = m("one\ntwo\nthree");
  ({ model } = toggleLines(model, "b", 4, 9));  // "two" and "three"
  assert.deepEqual(model.format.lines, ["", "b", "b"]);
  assert.equal(isOnAt(model, "bullet", 5, 5), true);
  ({ model } = toggleLines(model, "h", 0, 0));
  assert.deepEqual(model.format.lines, ["h", "b", "b"]);
  ({ model } = toggleLines(model, "b", 4, 12));
  ({ model } = toggleLines(model, "h", 0, 0));
  assert.equal(storedFormat(model), null);
  assert.deepEqual(linesOf("a\nb\nc", 2, 4), [1, 2]);
}

// Splicing moves spans and line kinds; a new line after a bullet is a bullet.
{
  let model = m("alpha beta", { bold: [[6, 10]], lines: ["b"] });
  model = spliceModel(model, 0, 0, "x ");
  assert.deepEqual(model.format.bold, [[8, 12]]);
  model = spliceModel(model, 7, 7, "\n");
  assert.equal(model.text, "x alpha\n beta");
  assert.deepEqual(model.format.lines, ["b", "b"]);
  assert.deepEqual(model.format.bold, [[9, 13]]);
  model = spliceModel(model, 0, 9, "");  // across the line break
  assert.equal(model.text, "beta");
  assert.deepEqual(model.format.bold, [[0, 4]]);
  assert.deepEqual(model.format.lines, ["b"]);
}

// Offsets count code points, as the server does.
{
  const model = toggleSpan(m("😀 ab"), "italic", 2, 4).model;
  assert.deepEqual(storedFormat(model), { italic: [[2, 4]] });
  const runs = lineRuns(model.text, model.format);
  assert.deepEqual(runs[0].runs.map((r) => [r.text, r.i]), [["😀 ", false], ["ab", true]]);
}

// A stored format out of step with its text is fitted, as the server fits it.
{
  const f = normalFormat({ bold: [[3, 1], [0, 1], [1, 2], [4, 99]], lines: ["h", "", ""] }, 5, 2);
  assert.deepEqual(f, { bold: [[0, 2], [4, 5]], italic: [], lines: ["h"] });
}
console.log("ok");
