// The graph's force layout, free of the page so it can run in a worker
// (workers/graphlayout.js) as well as on the page (kinds/relations.js). Moved
// here unchanged: the same sums in the same order, so a layout comes out the
// same to the last bit wherever it runs.

export const IDEAL = 170;    // preferred length of a relation
const SLICE_WORK = 20000;    // pairs of cards between progress reports

// A stable number in [0, 1) per id, so layouts come out the same every time.
export function hash(text) {
  let x = 2166136261;
  for (const ch of text) x = Math.imul(x ^ ch.codePointAt(0), 16777619);
  return (x >>> 0) / 4294967296;
}

// Force layout (Fruchterman–Reingold) for the whole world. `previous` positions
// are kept as the starting point, so a refresh only nudges cards that changed.
// Written as a generator so a big graph can be laid out a slice at a time
// (RelationsView.layOut: in a worker, or in slices on the page): now and then it yields how far it has got (0–1),
// and it returns the positions. In one go (forceLayout) or in slices, it does the
// same sums in the same order, so the cards land in exactly the same places.
export function* forceSteps(ids, edges, previous, widthOf) {
  const known = ids.filter((id) => previous.has(id));
  const settled = known.length > 0 && known.length >= ids.length * 0.6;
  const radius = (IDEAL * Math.sqrt(ids.length)) / 2;
  const index = new Map(ids.map((id, i) => [id, i]));
  const pos = ids.map((id, i) => {
    const old = previous.get(id);
    if (old) return { x: old.x, y: old.y };
    const angle = (i / ids.length) * Math.PI * 2 + hash(id);
    return { x: Math.cos(angle) * radius, y: Math.sin(angle) * radius };
  });
  if (settled) {
    // A newcomer starts beside a card it's related to.
    for (const edge of edges) {
      for (const [mine, theirs] of [[edge.source, edge.target], [edge.target, edge.source]]) {
        if (!previous.has(mine) && previous.has(theirs) && index.has(mine)) {
          const anchor = previous.get(theirs);
          const angle = hash(mine) * Math.PI * 2;
          pos[index.get(mine)] = { x: anchor.x + Math.cos(angle) * IDEAL, y: anchor.y + Math.sin(angle) * IDEAL };
        }
      }
    }
  }
  const links = edges.map((e) => [index.get(e.source), index.get(e.target)]).filter(([a, b]) => a != null && b != null);

  const rounds = settled ? 80 : 320;
  let heat = settled ? IDEAL * 0.3 : IDEAL * 1.5;
  const cooling = heat / rounds;
  let work = 0;  // pairs looked at since the last yield
  for (let round = 0; round < rounds; round++) {
    const push = pos.map(() => ({ x: 0, y: 0 }));
    for (let a = 0; a < pos.length; a++) {
      for (let b = a + 1; b < pos.length; b++) {
        let dx = pos[a].x - pos[b].x;
        let dy = pos[a].y - pos[b].y;
        if (!dx && !dy) dx = hash(ids[a] + ids[b]) - 0.5;
        const d = Math.max(Math.hypot(dx, dy), 1);
        const force = (IDEAL * IDEAL) / d;
        push[a].x += (dx / d) * force; push[a].y += (dy / d) * force;
        push[b].x -= (dx / d) * force; push[b].y -= (dy / d) * force;
      }
      work += pos.length - a;
      if (work >= SLICE_WORK) {
        work = 0;
        yield ((round + a / pos.length) / rounds) * 0.9;
      }
    }
    for (const [a, b] of links) {
      const dx = pos[a].x - pos[b].x;
      const dy = pos[a].y - pos[b].y;
      const d = Math.max(Math.hypot(dx, dy), 1);
      const force = (d * d) / IDEAL;
      push[a].x -= (dx / d) * force; push[a].y -= (dy / d) * force;
      push[b].x += (dx / d) * force; push[b].y += (dy / d) * force;
    }
    pos.forEach((p, i) => {
      // A gentle pull to the middle keeps separate clusters from drifting apart.
      const x = push[i].x - p.x * 0.04;
      const y = push[i].y - p.y * 0.04;
      const length = Math.hypot(x, y) || 1;
      const step = Math.min(length, heat);
      p.x += (x / length) * step;
      p.y += (y / length) * step;
    });
    heat = Math.max(heat - cooling, 1);
  }

  // Cards are wide and short; nudge apart any whose boxes still overlap.
  for (let pass = 0; pass < 12; pass++) {
    let moved = false;
    for (let a = 0; a < pos.length; a++) {
      for (let b = a + 1; b < pos.length; b++) {
        const needX = (widthOf(ids[a]) + widthOf(ids[b])) / 2 + 16;
        const dx = pos[b].x - pos[a].x;
        const dy = pos[b].y - pos[a].y;
        if (Math.abs(dx) < needX && Math.abs(dy) < 44) {
          const shift = (44 - Math.abs(dy)) / 2 + 1;
          const dir = dy >= 0 ? 1 : -1;
          pos[a].y -= dir * shift;
          pos[b].y += dir * shift;
          moved = true;
        }
      }
      work += pos.length - a;
      if (work >= SLICE_WORK) {
        work = 0;
        yield 0.9 + ((pass + a / pos.length) / 12) * 0.1;
      }
    }
    if (!moved) break;
  }
  return new Map(ids.map((id, i) => [id, pos[i]]));
}

// The same layout in one go.
export function forceLayout(ids, edges, previous, widthOf) {
  const steps = forceSteps(ids, edges, previous, widthOf);
  for (;;) {
    const { done, value } = steps.next();
    if (done) return value;
  }
}
