// Worker: lays out the relations graph off the page's thread, with the very code
// the page would run (graphlayout.js), so the cards land in the same places.
//
// In:  { ids, pairs: [[source, target]], previous: [[id, x, y]], widths: [per id] }
// Out: progress (0–1) now and then, and [[x, y]] per id, in the order of ids.
import { forceSteps } from "../graphlayout.js";
import { serve } from "../workerpool.js";

const REPORT_MS = 50;  // between progress reports

serve(({ ids, pairs, previous, widths }, { progress }) => {
  const before = new Map(previous.map(([id, x, y]) => [id, { x, y }]));
  const width = new Map(ids.map((id, index) => [id, widths[index]]));
  const steps = forceSteps(ids, pairs.map(([source, target]) => ({ source, target })), before, (id) => width.get(id));
  let said = performance.now();
  for (;;) {
    const { done, value } = steps.next();
    if (done) return ids.map((id) => [value.get(id).x, value.get(id).y]);
    if (performance.now() - said >= REPORT_MS) {
      said = performance.now();
      progress(value);
    }
  }
});
