// The two stacking rules of the timeline axis, kept free of the DOM so they can
// be checked on their own.

// Labels above the line. Each label is centred over its dot: { x, width } in px.
// Left to right, a label takes the lowest tier where it clears the label before
// it on that tier by `gap`; otherwise it starts a new tier above. Dots never move
// sideways, only labels lift. Returns the points with a `tier` (0 = lowest).
export function stackLabels(points, gap = 8) {
  const rights = [];  // right edge of the last label on each tier
  return [...points].sort((a, b) => a.x - b.x).map((point) => {
    const left = point.x - point.width / 2;
    let tier = rights.findIndex((right) => right + gap <= left);
    if (tier < 0) tier = rights.push(-Infinity) - 1;
    rights[tier] = left + point.width;
    return { ...point, tier };
  });
}

// Span bars below the line, stacked by their dates rather than their width on
// screen, so a bar keeps its row while zooming. In order of start (longer first
// on a tie), each span takes the first row whose last span ended by the time it
// starts. Spans are { start, end } on the time line; returns them with a `row`.
export function stackSpans(spans) {
  const ends = [];  // end of the last span on each row
  return [...spans].sort((a, b) => a.start - b.start || b.end - a.end).map((span) => {
    let row = ends.findIndex((end) => end <= span.start);
    if (row < 0) row = ends.push(-Infinity) - 1;
    ends[row] = span.end;
    return { ...span, row };
  });
}
