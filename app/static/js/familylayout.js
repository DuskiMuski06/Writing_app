// The family layout of the relations view (§24): ancestors above the centre card,
// descendants below, a generation to a row. Pure (no page), so Node checks it
// (tests/js/familylayout_test.mjs); kinds/relations.js draws what it returns.
//
// What it draws, from three relations (the toolbar picks the first two, so a
// world that renamed or replaced them still works):
//   parent   parent -> child, one-way (default parent-of)
//   partner  two-way (default partner-of): partners stand side by side, joined
//   sibling  sibling-of: a sibling with no known parent in common sits in the
//            centre row, joined by a bracket
//
// The shape:
//   - The centre card's parents are a row above it, their parents above them, and
//     so on (`up` generations): each card's parents are centred over it, with room
//     kept for their own parents, so no two ancestors overlap.
//   - The centre row holds the centre card and its siblings (the other children of
//     its parents), each with its partners; then the siblings known only from a
//     sibling relation, under a bracket. A half-sibling's other parent stands in
//     the parents' row, beside the parent they share.
//   - Below the centre card, `down` generations of descendants. Each card stands
//     with its partners, the first to its right, the next to its left, and so on;
//     a child's other parent who isn't a partner stands there too (no line
//     between them). Children hang from the middle of the couple they come from,
//     or from their one parent.
//   - Brothers and sisters are ordered by the card's World date (earliest first,
//     dated before undated), then by title.
//   - A card is drawn once, where it's first reached (ancestors first, then the
//     centre row, then each generation down). Any parent, partner or sibling
//     relation between drawn cards that the shape doesn't already show is a
//     dashed line: shared ancestry, a partner drawn elsewhere, and the like.
//
// Placement is by widths, not contours: every unit (a card and its partners) gets
// a slot as wide as itself or its descendants, whichever is wider. Less compact
// than a contour layout, but it never overlaps and stays the same for the same
// cards, and it's linear in the cards drawn.

export const FAMILY_ROW = 120;  // px between generations
export const FAMILY_GAP = 36;   // px between cards side by side
const BUS_STAGGER = 8;          // px between the child lines of one card's couples
const JOIN = 10;                // px below two parents with no partner line, where their children's line starts

const byId = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

// Card id -> list, without repeats.
function pusher() {
  const map = new Map();
  const push = (key, value) => {
    let list = map.get(key);
    if (!list) map.set(key, (list = []));
    if (!list.includes(value)) list.push(value);
  };
  return [map, push];
}

/**
 * @param {object} o
 * @param {string} o.focus  the centre card
 * @param {Array<{type: string, source: string, target: string}>} o.edges  relations in view
 * @param {(id: string) => string} [o.titleOf]
 * @param {(id: string) => (number|null|undefined)} [o.dateOf]  a card's World date position
 * @param {(id: string) => number} [o.widthOf]  a card's drawn width (px)
 */
export function familyLayout({
  focus, edges, parentType = "parent-of", partnerType = "partner-of", siblingType = "sibling-of",
  up = 2, down = 2, titleOf = (id) => id, dateOf = () => null, widthOf = () => 160,
}) {
  const [parents, pushParent] = pusher();
  const [children, pushChild] = pusher();
  const [partners, pushPartner] = pusher();
  const [siblings, pushSibling] = pusher();
  for (const edge of edges) {
    const { source: a, target: b } = edge;
    if (a === b) continue;
    if (edge.type === parentType) {
      pushParent(b, a);
      pushChild(a, b);
    } else if (edge.type === partnerType) {
      pushPartner(a, b);
      pushPartner(b, a);
    } else if (edge.type === siblingType) {
      pushSibling(a, b);
      pushSibling(b, a);
    }
  }
  const dates = new Map();
  const dateFor = (id) => {
    if (!dates.has(id)) {
      const at = dateOf(id);
      dates.set(id, Number.isFinite(at) ? at : null);
    }
    return dates.get(id);
  };
  const order = (ids) => [...ids].sort((a, b) => {
    const da = dateFor(a);
    const db = dateFor(b);
    if (da !== null && db !== null && da !== db) return da - db;
    if ((da === null) !== (db === null)) return da === null ? 1 : -1;
    return titleOf(a).localeCompare(titleOf(b)) || byId(a, b);
  });

  // --- who is drawn, and in which generation ---
  const gen = new Map([[focus, 0]]);
  const pedigree = new Map();  // a card -> its parents drawn above it
  let frontier = [focus];
  for (let k = 1; k <= up && frontier.length; k++) {
    const next = [];
    for (const id of frontier) {
      const placed = [];
      for (const p of order(parents.get(id) || [])) {
        if (gen.has(p)) continue;
        gen.set(p, -k);
        placed.push(p);
        next.push(p);
      }
      pedigree.set(id, placed);
    }
    frontier = next;
  }

  // A unit: a card, its partners and its children's other parents, side by side.
  const units = [];
  const makeUnit = (person, g) => {
    const unit = { person, gen: g, left: [], right: [], side: 0, groups: [] };
    for (const p of order(partners.get(person) || [])) {
      if (gen.has(p)) continue;
      gen.set(p, g);
      (unit.side++ % 2 === 0 ? unit.right : unit.left).push(p);
    }
    units.push(unit);
    return unit;
  };
  const membersOf = (unit) => [...[...unit.left].reverse(), unit.person, ...unit.right];

  // The centre row: siblings through a parent first, then partners, then
  // siblings known only from a sibling relation.
  const parentsUnit = pedigree.get(focus) || [];
  const brothers = [];
  for (const p of parentsUnit) {
    for (const c of children.get(p) || []) {
      if (gen.has(c)) continue;
      gen.set(c, 0);
      brothers.push(c);
    }
  }
  // A half-sibling's other parent stands in the parents' row too, beside the
  // parent they share it with, on the outside.
  const parentRow = [...parentsUnit];
  for (const brother of brothers) {
    const own = parents.get(brother) || [];
    const shared = own.find((p) => parentsUnit.includes(p));
    for (const p of order(own)) {
      if (gen.has(p)) continue;
      gen.set(p, -1);
      if (parentRow.indexOf(shared) <= (parentRow.length - 1) / 2) parentRow.unshift(p);
      else parentRow.push(p);
    }
  }
  const coParents = parentRow.filter((p) => !parentsUnit.includes(p));
  const bracketed = order((siblings.get(focus) || []).filter((id) => !gen.has(id)));
  for (const id of bracketed) gen.set(id, 0);
  const focusUnit = makeUnit(focus, 0);
  const rowUnits = order([focus, ...brothers]).map((id) => (id === focus ? focusUnit : makeUnit(id, 0)));
  const bracketUnits = bracketed.map((id) => makeUnit(id, 0));

  // Down, a generation at a time: every child of the level is claimed before any
  // of them brings in partners, so a child stands under its parents rather than
  // beside someone it partners.
  let level = [focusUnit];
  for (let g = 0; g < down && level.length; g++) {
    const claimed = [];
    for (const unit of level) {
      const members = new Set(membersOf(unit));
      const groups = new Map();
      for (const kid of order(children.get(unit.person) || [])) {
        if (gen.has(kid)) continue;
        const others = (parents.get(kid) || []).filter((p) => p !== unit.person);
        let co = others.find((p) => members.has(p)) || "";
        if (!co) {
          co = others.find((p) => !gen.has(p)) || "";
          if (co) {
            gen.set(co, g);
            (unit.side++ % 2 === 0 ? unit.right : unit.left).push(co);
            members.add(co);
          }
        }
        gen.set(kid, g + 1);
        if (!groups.has(co)) groups.set(co, []);
        groups.get(co).push(kid);
      }
      unit.pending = groups;
      claimed.push(unit);
    }
    const next = [];
    for (const unit of claimed) {
      for (const [co, kids] of unit.pending) {
        const kidUnits = kids.map((kid) => makeUnit(kid, g + 1));
        unit.groups.push({ anchor: co ? [unit.person, co] : [unit.person], kids: kidUnits });
        next.push(...kidUnits);
      }
      delete unit.pending;
    }
    level = next;
  }

  // --- where ---
  const pos = new Map();
  const slot = (id) => widthOf(id) + FAMILY_GAP;
  const set = (id, x) => pos.set(id, { x, y: gen.get(id) * FAMILY_ROW, gen: gen.get(id) });
  const widths = new Map();
  const memberWidth = (unit) => membersOf(unit).reduce((sum, id) => sum + slot(id), 0);
  const subtreeWidth = (unit) => {
    if (!widths.has(unit)) {
      let kids = 0;
      for (const group of unit.groups) for (const kid of group.kids) kids += subtreeWidth(kid);
      widths.set(unit, Math.max(memberWidth(unit), kids));
    }
    return widths.get(unit);
  };
  const anchorX = (anchor) => anchor.reduce((sum, id) => sum + pos.get(id).x, 0) / anchor.length;
  const placeKids = (groups, centre) => {
    for (const group of groups) group.x = anchorX(group.anchor);
    groups.sort((a, b) => a.x - b.x);
    const total = groups.reduce((sum, group) => sum + group.kids.reduce((s, kid) => s + subtreeWidth(kid), 0), 0);
    let left = centre - total / 2;
    for (const group of groups) {
      for (const kid of group.kids) {
        place(kid, left);
        left += subtreeWidth(kid);
      }
    }
  };
  function place(unit, left) {
    const width = subtreeWidth(unit);
    let x = left + (width - memberWidth(unit)) / 2;
    for (const id of membersOf(unit)) {
      set(id, x + slot(id) / 2);
      x += slot(id);
    }
    placeKids(unit.groups, left + width / 2);
  }

  // The centre row hangs from the centre card's parents, grouped by which of
  // them each sibling shares (half-siblings hang from their one parent).
  const rootGroups = new Map();
  for (const unit of rowUnits) {
    const key = unit.person === focus ? parentsUnit : parentRow.filter((p) => (parents.get(unit.person) || []).includes(p));
    const k = key.join("|");
    if (!rootGroups.has(k)) rootGroups.set(k, { anchor: key, kids: [] });
    rootGroups.get(k).kids.push(unit);
  }
  const rowWidth = rowUnits.reduce((sum, unit) => sum + subtreeWidth(unit), 0);
  const parentWidth = parentRow.reduce((sum, id) => sum + slot(id), 0);
  const rootWidth = Math.max(rowWidth, parentWidth);
  const centre = rootWidth / 2;

  // Ancestors: each card's parents centred over it, inside a slot as wide as
  // their own ancestors need.
  const pedWidths = new Map();
  const pedWidth = (id) => {
    if (!pedWidths.has(id)) {
      const above = (pedigree.get(id) || []).reduce((sum, p) => sum + pedWidth(p), 0);
      pedWidths.set(id, Math.max(slot(id), above));
    }
    return pedWidths.get(id);
  };
  if (parentRow.length) {
    // The parents side by side, then pushed apart as far as their ancestors need,
    // keeping their middle where it was.
    let x = centre - parentWidth / 2;
    const xs = parentRow.map((id) => {
      const at = x + slot(id) / 2;
      x += slot(id);
      return at;
    });
    for (let i = 1; i < xs.length; i++) {
      xs[i] = Math.max(xs[i], xs[i - 1] + (pedWidth(parentRow[i - 1]) + pedWidth(parentRow[i])) / 2);
    }
    const shift = centre - (xs[0] + xs.at(-1)) / 2;
    parentRow.forEach((id, i) => set(id, xs[i] + shift));
  }
  // Without parents the centre row is the centre card alone (siblings came
  // through a parent; those known only from a sibling relation go further right).
  const groups = parentsUnit.length ? [...rootGroups.values()] : [];
  if (groups.length) placeKids(groups, centre);
  else place(focusUnit, centre - subtreeWidth(focusUnit) / 2);
  const placeUp = (id) => {
    const above = pedigree.get(id) || [];
    const total = above.reduce((sum, p) => sum + pedWidth(p), 0);
    let left = pos.get(id).x - total / 2;
    for (const p of above) {
      set(p, left + pedWidth(p) / 2);
      left += pedWidth(p);
      placeUp(p);
    }
  };
  for (const p of parentsUnit) placeUp(p);
  let right = -Infinity;
  for (const unit of rowUnits) for (const id of membersOf(unit)) right = Math.max(right, pos.get(id).x + slot(id) / 2);
  for (const unit of bracketUnits) {
    place(unit, right);
    right += subtreeWidth(unit);
  }

  // --- the lines ---
  const lines = [];
  const pairKey = (a, b) => (a < b ? `${a}|${b}` : `${b}|${a}`);
  const isPartner = (a, b) => (partners.get(a) || []).includes(b);
  const shownPartners = new Set();
  const shownParents = new Set();  // "parent>child"
  const partnerLines = (members) => {
    for (let i = 0; i < members.length; i++) {
      for (let j = i + 1; j < members.length; j++) {
        const [a, b] = [members[i], members[j]];
        if (!isPartner(a, b) || shownPartners.has(pairKey(a, b))) continue;
        shownPartners.add(pairKey(a, b));
        lines.push({ kind: j === i + 1 ? "partner" : "partner-arc", a, b });
      }
    }
  };
  const descent = (anchor, kids, stagger = 0) => {
    const coupled = anchor.length === 2 && isPartner(anchor[0], anchor[1])
      && Math.abs(membersIndex(anchor[0]) - membersIndex(anchor[1])) === 1;
    for (const kid of kids) {
      for (const p of anchor) shownParents.add(`${p}>${kid}`);
      lines.push({ kind: "descent", anchor: [...anchor].sort((a, b) => pos.get(a).x - pos.get(b).x), kid, coupled, stagger });
    }
  };
  // Which side-by-side row a card stands in, and where (for "are these two next to each other").
  const rowIndex = new Map();
  const membersIndex = (id) => rowIndex.get(id) ?? -99;
  const rows = [parentRow, ...[...pedigree.values()].filter((above) => above !== parentsUnit && above.length), ...units.map(membersOf)];
  rows.forEach((members, r) => members.forEach((id, i) => rowIndex.set(id, r * 10000 + i)));

  partnerLines(parentRow);
  for (const above of pedigree.values()) partnerLines(above);
  for (const unit of units) partnerLines(membersOf(unit));
  for (const group of groups) descent(group.anchor, group.kids.map((unit) => unit.person));
  for (const unit of units) {
    unit.groups.forEach((group, i) => descent(group.anchor, group.kids.map((kid) => kid.person), (i - (unit.groups.length - 1) / 2) * BUS_STAGGER));
  }
  for (const [id, above] of pedigree) {
    if (id === focus || !above.length) continue;
    descent(above, [id]);
  }
  for (const id of bracketed) lines.push({ kind: "bracket", a: focus, b: id });

  // Relations between drawn cards that the shape doesn't show: dashed.
  const siblingByParent = (a, b) => (parents.get(a) || []).some((p) => gen.has(p) && (parents.get(b) || []).includes(p));
  const extras = new Set();
  for (const edge of edges) {
    const { source: a, target: b } = edge;
    if (a === b || !gen.has(a) || !gen.has(b)) continue;
    let shown = true;
    if (edge.type === parentType) shown = shownParents.has(`${a}>${b}`);
    else if (edge.type === partnerType) shown = shownPartners.has(pairKey(a, b));
    else if (edge.type === siblingType) shown = siblingByParent(a, b) || (bracketed.includes(a) && b === focus) || (bracketed.includes(b) && a === focus);
    else continue;
    const key = `${edge.type}:${pairKey(a, b)}`;
    if (shown || extras.has(key)) continue;
    extras.add(key);
    lines.push({ kind: "extra", a, b, type: edge.type });
  }

  // --- for the page: drawing order, generations, the keys, the Outline ---
  const ids = [...pos.keys()].sort((a, b) => pos.get(a).gen - pos.get(b).gen || pos.get(a).x - pos.get(b).x);
  const generations = new Map();
  for (const id of ids) {
    const g = pos.get(id).gen;
    if (!generations.has(g)) generations.set(g, []);
    generations.get(g).push(id);
  }
  const drawnOnly = (list) => (list || []).filter((id) => gen.has(id));
  const ancestorTree = (id) => ({ id, parents: (pedigree.get(id) || []).map(ancestorTree) });
  const unitOf = new Map(units.map((unit) => [unit.person, unit]));
  const partnersOf = (unit) => [...unit.left, ...unit.right].sort((a, b) => pos.get(a).x - pos.get(b).x);
  const descendantTree = (unit) => ({
    id: unit.person, partners: partnersOf(unit),
    children: unit.groups.flatMap((group) => group.kids).sort((a, b) => pos.get(a.person).x - pos.get(b.person).x).map(descendantTree),
  });
  return {
    positions: pos,
    ids,
    lines,
    generations,
    parentsOf: (id) => drawnOnly(parents.get(id)),
    childrenOf: (id) => drawnOnly(children.get(id)),
    outline: {
      ancestors: ancestorTree(focus).parents,
      coParents,  // half-siblings' other parents, in the parents' row
      row: [...rowUnits, ...bracketUnits].sort((a, b) => pos.get(a.person).x - pos.get(b.person).x).map((unit) => ({ id: unit.person, partners: partnersOf(unit), bracket: bracketed.includes(unit.person) })),
      descendants: descendantTree(unitOf.get(focus)).children,
    },
    up: Math.max(0, -Math.min(0, ...generations.keys())),
    down: Math.max(0, ...generations.keys()),
  };
}

// A line's path (an SVG path, as the view paints it), and the points that bound
// it. `at(id)` is a card's centre, `half(id)` half its drawn size plus a margin.
export function familyPath(line, at, half) {
  const top = (id) => at(id).y - half(id).h;
  const bottom = (id) => at(id).y + half(id).h;
  if (line.kind === "partner" || line.kind === "partner-arc") {
    const [a, b] = at(line.a).x <= at(line.b).x ? [line.a, line.b] : [line.b, line.a];
    const pa = at(a);
    const pb = at(b);
    if (line.kind === "partner") {
      const x1 = pa.x + half(a).w;
      const x2 = pb.x - half(b).w;
      return { d: `M${x1},${pa.y} L${x2},${pb.y}`, points: [[x1, pa.y], [x2, pb.y]] };
    }
    // Not next to each other: an arc over the cards between.
    const lift = Math.max(half(a).h, half(b).h) + 22;
    const [y1, y2] = [top(a), top(b)];
    return {
      d: `M${pa.x},${y1} C${pa.x},${y1 - lift} ${pb.x},${y2 - lift} ${pb.x},${y2}`,
      points: [[pa.x, y1], [pa.x, y1 - lift], [pb.x, y2 - lift], [pb.x, y2]],
    };
  }
  if (line.kind === "descent") {
    const xs = line.anchor.map((id) => at(id).x);
    const y = at(line.anchor[0]).y;
    const kid = at(line.kid);
    const kidTop = top(line.kid);
    const busY = (y + kid.y) / 2 + (line.stagger || 0);
    let start;
    let join = "";
    const points = [];
    if (line.anchor.length === 1) {
      start = [xs[0], bottom(line.anchor[0])];
    } else if (line.coupled) {
      start = [(xs[0] + xs[1]) / 2, y];  // the middle of the partner line
    } else {
      // Parents with no partner line between them: their children's line starts
      // just under them, from a short line joining their bottoms.
      const low = Math.max(...line.anchor.map(bottom)) + JOIN;
      join = line.anchor.map((id) => `M${at(id).x},${bottom(id)} L${at(id).x},${low} `).join("")
        + `M${Math.min(...xs)},${low} L${Math.max(...xs)},${low} `;
      for (const id of line.anchor) points.push([at(id).x, bottom(id)]);
      start = [(Math.min(...xs) + Math.max(...xs)) / 2, low];
    }
    points.push(start, [start[0], busY], [kid.x, busY], [kid.x, kidTop]);
    return { d: `${join}M${start[0]},${start[1]} L${start[0]},${busY} L${kid.x},${busY} L${kid.x},${kidTop}`, points };
  }
  if (line.kind === "bracket") {
    const ya = top(line.a);
    const yb = top(line.b);
    const over = Math.min(ya, yb) - 16;
    const [xa, xb] = [at(line.a).x, at(line.b).x];
    return { d: `M${xa},${ya} L${xa},${over} L${xb},${over} L${xb},${yb}`, points: [[xa, ya], [xa, over], [xb, over], [xb, yb]] };
  }
  // A dashed line straight between the two cards' edges.
  const a = at(line.a);
  const b = at(line.b);
  const exit = (c, h, dx, dy) => {
    const scale = Math.min(dx ? h.w / Math.abs(dx) : Infinity, dy ? h.h / Math.abs(dy) : Infinity);
    return [c.x + dx * scale, c.y + dy * scale];
  };
  const s = exit(a, half(line.a), b.x - a.x, b.y - a.y);
  const e = exit(b, half(line.b), a.x - b.x, a.y - b.y);
  return { d: `M${s[0]},${s[1]} L${e[0]},${e[1]}`, points: [s, e] };
}

// Which cards a line belongs to (it lights with them, and is redrawn when one moves).
export function familyLineIds(line) {
  return line.kind === "descent" ? [...line.anchor, line.kid] : [line.a, line.b];
}
