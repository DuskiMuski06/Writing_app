// Worker: flood fill, off the page's thread (a fill can cover millions of cells).
//
// In:  { plane, stride, width, height, x, y }
//        plane: a copy of the map's terrain (it is written on while filling)
// Out: { spans, cells }: the rows the fill covers as [y, x0, x1, …] (x1
//      included) and how many cells that is (map/tools.js floodSpans)
import { floodSpans } from "../map/tools.js";
import { serve, transferring } from "../workerpool.js";

serve(({ plane, stride, width, height, x, y }) => {
  const result = floodSpans(plane, stride, width, height, x, y);
  return transferring(result, [result.spans.buffer]);
});
