// Which mark shows where a card name and a dictionary word overlap in the text.
// Pure (no DOM), so tests/test_marks.py runs it under Node.
//
//   the same span            the card name wins
//   one span inside another  the outer span wins, whichever kind it is
//   partly overlapping       the longer span wins; on equal length, the card name
//
// Marks are { start, end, kind } with kind "name" (a card) or "word" (the
// dictionary), offsets in one text node. Marks of one kind never overlap each
// other (each kind's pattern finds non-overlapping matches).

export const overlaps = (a, b) => a.start < b.end && b.start < a.end;

// Whether `a` wins over `b` (they overlap and are of different kinds).
export function beats(a, b) {
  const lengthA = a.end - a.start;
  const lengthB = b.end - b.start;
  if (a.start === b.start && a.end === b.end) return a.kind === "name";
  if (a.start <= b.start && a.end >= b.end) return true;   // a contains b
  if (b.start <= a.start && b.end >= a.end) return false;  // b contains a
  if (lengthA !== lengthB) return lengthA > lengthB;
  return a.kind === "name";
}

// The marks that don't show: each loses to some overlapping mark of the other
// kind. `names` and `words` are arrays of marks in one text node; returns a Set
// of the losing marks.
export function hidden(names, words) {
  const out = new Set();
  if (!names.length || !words.length) return out;
  const byStart = (a, b) => a.start - b.start;
  const n = [...names].sort(byStart);
  const w = [...words].sort(byStart);
  let j = 0;
  for (const name of n) {
    while (j < w.length && w[j].end <= name.start) j += 1;
    for (let k = j; k < w.length && w[k].start < name.end; k += 1) {
      const word = w[k];
      if (!overlaps(name, word)) continue;
      if (beats(name, word)) out.add(word);
      else out.add(name);
    }
  }
  return out;
}
