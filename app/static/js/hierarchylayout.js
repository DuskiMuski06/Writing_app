// The hierarchy (org-chart) layout of the relations view (§24): one one-way
// relation read as a tree, top down. Pure (no page), so Node checks it
// (tests/js/hierarchylayout_test.mjs); kinds/relations.js draws what it returns.
//
// The relation is read so that its reverse points down: for "member of", a group
// stands above its members ("has member" points down); for "located in", a
// place above what's in it. `reverse` turns it over, for relations that read the
// other way ("parent of", "owns").
//
// What's drawn: the centre card's chain upward (its first container by title,
// that one's, and so on to the top), and everything below the centre card.
//   - A card under several containers stands under the first by title (of
//     those drawn above it); its lines to the others are dashed.
//   - A loop (a card that is, through the relation, inside itself) is found:
//     the card is drawn once, the line that closes the loop is dashed, and both
//     ends are marked, so the walk never goes round for ever.
//   - A collapsed card hides what's below it and says how many that is.
// Placement is a tidy tree by widths (each card's slot is as wide as itself or
// what's below it), children centred under their parent; the chain stands in a
// column over the centre card.

export const HIERARCHY_ROW = 110;  // px between levels
export const HIERARCHY_GAP = 28;   // px between cards side by side

const byId = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

export function hierarchyLayout({
  focus, edges, type = "member-of", reverse = false, collapsed = new Set(),
  titleOf = (id) => id, widthOf = () => 160,
}) {
  const ups = new Map();    // card -> the cards above it
  const downs = new Map();  // card -> the cards below it
  const push = (map, a, b) => {
    let list = map.get(a);
    if (!list) map.set(a, (list = []));
    if (!list.includes(b)) list.push(b);
  };
  for (const edge of edges) {
    if (edge.type !== type || edge.source === edge.target) continue;
    const [below, above] = reverse ? [edge.target, edge.source] : [edge.source, edge.target];
    push(ups, below, above);
    push(downs, above, below);
  }
  const order = (ids) => [...ids].sort((a, b) => titleOf(a).localeCompare(titleOf(b)) || byId(a, b));
  const cycles = new Set();

  // The chain up: the first container by title, again and again, to the top.
  const chain = [focus];
  const inChain = new Set([focus]);
  for (let at = focus; ;) {
    const up = order(ups.get(at) || [])[0];
    if (!up) break;
    if (inChain.has(up)) {
      cycles.add(up).add(at);  // round in a loop: stop here
      break;
    }
    chain.unshift(up);
    inChain.add(up);
    at = up;
  }

  // Below the centre card: every card reachable, each at its least depth.
  const depth = new Map([[focus, 0]]);
  const queue = [focus];
  for (let i = 0; i < queue.length; i++) {
    const at = queue[i];
    for (const below of downs.get(at) || []) {
      if (depth.has(below) || inChain.has(below)) continue;
      depth.set(below, depth.get(at) + 1);
      queue.push(below);
    }
  }
  // Each card's place in the tree: under the first (by title) of its containers
  // that sits higher in it; there's always one, the card it was reached from.
  const parent = new Map();
  const kids = new Map();
  for (const id of queue) {
    if (id === focus) continue;
    const above = order(ups.get(id) || []).find((up) => depth.has(up) && depth.get(up) < depth.get(id));
    parent.set(id, above);
    push(kids, above, id);
  }
  for (const [id, list] of kids) kids.set(id, order(list));
  // Whether `candidate` is drawn above `of` (a line from `of` down to it closes a loop).
  const isAncestor = (candidate, of) => {
    if (inChain.has(of)) return inChain.has(candidate) && chain.indexOf(candidate) < chain.indexOf(of);
    for (let at = of; at !== undefined; at = parent.get(at)) if (at === candidate) return true;
    return inChain.has(candidate);
  };

  // What shows: everything under the centre card except below a collapsed card.
  const below = new Map();  // card -> how many cards are in its whole subtree
  const count = (id) => {
    if (!below.has(id)) below.set(id, (kids.get(id) || []).reduce((sum, kid) => sum + 1 + count(kid), 0));
    return below.get(id);
  };
  const shown = [];
  const visit = (id) => {
    shown.push(id);
    if (collapsed.has(id)) return;
    for (const kid of kids.get(id) || []) visit(kid);
  };
  visit(focus);
  const shownSet = new Set([...chain, ...shown]);
  const open = (id) => !collapsed.has(id);

  // Where: a tidy tree by widths, then the chain in a column above.
  const slot = (id) => widthOf(id) + HIERARCHY_GAP;
  const widths = new Map();
  const width = (id) => {
    if (!widths.has(id)) {
      const sub = open(id) ? (kids.get(id) || []).reduce((sum, kid) => sum + width(kid), 0) : 0;
      widths.set(id, Math.max(slot(id), sub));
    }
    return widths.get(id);
  };
  const pos = new Map();
  const place = (id, left, level) => {
    const w = width(id);
    pos.set(id, { x: left + w / 2, y: level * HIERARCHY_ROW, gen: level });
    if (!open(id)) return;
    const list = kids.get(id) || [];
    let x = left + (w - list.reduce((sum, kid) => sum + width(kid), 0)) / 2;
    for (const kid of list) {
      place(kid, x, level + 1);
      x += width(kid);
    }
    if (!list.length) return;
    // Over the middle of its first and last child, kept inside its own slot.
    const middle = (pos.get(list[0]).x + pos.get(list.at(-1)).x) / 2;
    const half = slot(id) / 2;
    pos.get(id).x = Math.min(Math.max(middle, left + half), left + w - half);
  };
  place(focus, -width(focus) / 2, 0);
  const shift = pos.get(focus).x;  // the centre card at x = 0
  for (const at of pos.values()) at.x -= shift;
  chain.slice(0, -1).forEach((id, i) => pos.set(id, { x: 0, y: (i - (chain.length - 1)) * HIERARCHY_ROW, gen: i - (chain.length - 1) }));

  // The lines: each card from its place in the tree (the chain from the next
  // card up), then dashed ones for other containers drawn, and for loops.
  const lines = [];
  for (let i = 1; i < chain.length; i++) {
    lines.push({ kind: "descent", anchor: [chain[i - 1]], kid: chain[i], coupled: false, stagger: 0 });
  }
  for (const id of shown) {
    if (id === focus) continue;
    lines.push({ kind: "descent", anchor: [parent.get(id)], kid: id, coupled: false, stagger: 0 });
  }
  // Loops are found in the whole tree, folded branches too; lines only between
  // cards drawn.
  for (const id of new Set([...chain, ...queue])) {
    for (const up of ups.get(id) || []) {
      const placed = id === focus || inChain.has(id) ? inChain.has(up) && chain.indexOf(up) === chain.indexOf(id) - 1 : parent.get(id) === up;
      if (placed || !(inChain.has(up) || depth.has(up))) continue;
      const loop = isAncestor(id, up);
      if (loop) cycles.add(id).add(up);
      if (shownSet.has(id) && shownSet.has(up)) lines.push({ kind: "extra", a: up, b: id, type, loop });
    }
  }

  const ids = [...pos.keys()].sort((a, b) => pos.get(a).gen - pos.get(b).gen || pos.get(a).x - pos.get(b).x);
  const rows = new Map();
  for (const id of ids) {
    const g = pos.get(id).gen;
    if (!rows.has(g)) rows.set(g, []);
    rows.get(g).push(id);
  }
  const tree = (id) => ({
    id, count: count(id), collapsed: collapsed.has(id) && count(id) > 0,
    children: open(id) ? (kids.get(id) || []).map(tree) : [],
  });
  return {
    positions: pos,
    ids,
    lines,
    rows,
    chain,
    cycles,
    // The tree as drawn: a card's place above, and below (when it's open).
    parentOf: (id) => (id === focus || inChain.has(id) ? chain[chain.indexOf(id) - 1] : parent.get(id)),
    childrenOf: (id) => (inChain.has(id) && id !== focus ? [chain[chain.indexOf(id) + 1]] : open(id) ? kids.get(id) || [] : []),
    // How many cards are below a card in the tree (shown or not).
    countBelow: (id) => (inChain.has(id) && id !== focus ? 0 : count(id)),
    outline: { chain: chain.slice(0, -1), tree: tree(focus) },
    levels: { up: chain.length - 1, down: Math.max(0, ...[...pos.values()].map((at) => at.gen)) },
  };
}
