// Worker: flood fill and the downhill tracer, off the page's thread (either can
// cover millions of cells).
//
// In:  { plane, stride, width, height, x, y }
//        plane: a copy of the map's terrain (it is written on while filling)
// Out: { spans, cells }: the rows the fill covers as [y, x0, x1, …] (x1
//      included) and how many cells that is (map/tools.js floodSpans)
//
// In:  { op: "trace", map, x, y }: map as map/rivers.js traceDownhill takes it
// Out: { path, reason }
import { traceDownhill } from "../map/rivers.js";
import { floodSpans } from "../map/tools.js";
import { serve, transferring } from "../workerpool.js";

serve((job) => {
  if (job.op === "trace") return traceDownhill(job.map, job.x, job.y);
  const { plane, stride, width, height, x, y } = job;
  const result = floodSpans(plane, stride, width, height, x, y);
  return transferring(result, [result.spans.buffer]);
});
