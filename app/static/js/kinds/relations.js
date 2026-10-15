// The relations view: how cards are related, from the world's links and
// card-reference fields (GET /relations, see app/relations.py). Three layouts:
//
//   Tree     centred on one card and read left to right like sentences: what the
//            card says about others sits to its right ("Varn → located in →
//            Kalud"), what others say about it to its left. Further steps carry on
//            outward on the same side.
//   Graph    every related card in the world, spread out by a small force layout.
//            Selecting a card lights its relations and their labels.
//   Outline  the same relations as text, grouped by type: quick to scan, and the
//            way to read them with a screen reader.
//
// Graph and Outline also show (F6): how connected each card is (node size grows
// with its connections, "Most connected"), the cards with no relations (a tray at
// the edge of the graph), the separate groups of related cards, and a layer of
// mentions (cards naming each other in their text or tags, app/mentions.py), drawn
// as dashed arrows. What's shown can be narrowed to card types, tags or the cards
// a saved filter matches. Everything the graph shows can be reached in the Outline.
// A drawing that could freeze the tab (more than DRAW_ITEMS elements: cards and
// lines) asks first, and "Show anyway" approves only the size it showed. A big
// layout runs in slices so it never freezes the tab; selecting a card only
// re-lights it.
//
// Two ways in. The live view ("Show relations") keeps its settings (layout, centre
// card, depth, filters, zoom) in its tab's `tab.state`, saved with the workspace.
// A saved relation tree (kinds/tree.js) is the same view whose settings live in a
// named document on the server. The view doesn't care which: it gets a `source`
// with the starting settings and a `save(snapshot)` to call when they change.
// Dragging cards around only lasts until the layout is redrawn; keeping
// positions is the canvas's job.
import { api, urls } from "../api.js";
import { announce, h, icon, iconButton, svg, toneStyle, typeIcon, uid } from "../dom.js";
import { closeMenu, isMenuOpenFor, openMenu } from "../menu.js";
import { tagGroups, tagKey } from "../tags.js";
import { getKind, registerKind } from "./index.js";

const WORLD = "world";       // tab id of the whole-world view
const COL_W = 250;           // tree: distance between columns
const ROW_H = 64;            // tree: distance between rows
const IDEAL = 170;           // graph: preferred length of a relation
const MIN_ZOOM = 0.2;
const MAX_ZOOM = 2.5;
const TREE_MIN_FIT = 0.75;   // a tree is never fitted smaller than this: labels stay readable
const FAN = 32;              // px between relations that join the same two cards
const DRAG_SLOP = 4;         // px a press may move and still count as a click
const MOST_CONNECTED = 10;   // cards in the "Most connected" list
const TRAY_CELL = { w: 230, h: 52 };  // the isolated-cards tray's grid
const TRAY_GAP = 120;        // between the graph and the tray
const OUTLINE_FIRST = 50;    // rows of a long Outline list before "Show all"
const SLICE_WORK = 20000;    // force layout: pairs of cards between checks of the clock
const SLICE_MS = 12;         // a sliced layout works this long, then lets the browser draw
// A drawing of more elements than this asks first (see render and drawSize). The
// browser's time to build, style and paint a drawing grows with its elements:
// each card is 5 (7 when hidden from readers), each line 3, or 4 with an
// arrowhead. On the synthetic world (headless Edge, the slower runs) it took
// 0.055–0.067 ms an element, from 8,000 elements (0.5 s) to 140,000 (7.3 s);
// 32,000–38,000 took 1.1–2.0 s. At the worst rate, 25,000 elements is about
// 1.7 s, leaving room for a small layout in the same frame.
const DRAW_ITEMS = 25000;
// A force layout of more cards than this runs in slices (layOutInSlices), so the
// layout itself never freezes the tab; a smaller one runs at once. Unsliced, on
// the synthetic world's densest lines: 100 cards 0.12 s, 200 0.5 s, 350 1.25 s.
const SLICE_FROM = 100;

export { svg };  // the canvas imports it from here

// A stable number in [0, 1) per id, so layouts come out the same every time.
function hash(text) {
  let x = 2166136261;
  for (const ch of text) x = Math.imul(x ^ ch.codePointAt(0), 16777619);
  return (x >>> 0) / 4294967296;
}

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

// "7 mentions (2 by tag)": text and tag references counted apart (app/mentions.py).
export const mentionText = (text, tag) => `${plural(text + tag, "mention")}${tag ? ` (${tag} by tag)` : ""}`;

// How much bigger a card is drawn for its connections (relations, plus mention
// links when that layer is on): 1 for none, growing slowly, at most 1.9.
const scaleFor = (links) => 1 + Math.min(0.9, Math.log2(1 + links) * 0.18);

// Separate groups of connected cards: [{ key (its smallest id), ids }], biggest first.
function componentsOf(ids, edges) {
  const parent = new Map(ids.map((id) => [id, id]));
  const find = (id) => {
    while (parent.get(id) !== id) {
      parent.set(id, parent.get(parent.get(id)));
      id = parent.get(id);
    }
    return id;
  };
  for (const edge of edges) {
    if (!parent.has(edge.source) || !parent.has(edge.target)) continue;
    const a = find(edge.source);
    const b = find(edge.target);
    if (a !== b) parent.set(a < b ? b : a, a < b ? a : b);
  }
  const groups = new Map();
  for (const id of ids) {
    const root = find(id);
    if (!groups.has(root)) groups.set(root, []);
    groups.get(root).push(id);
  }
  return [...groups.values()]
    .map((members) => ({ key: members.reduce((a, b) => (a < b ? a : b)), ids: members }))
    .sort((a, b) => b.ids.length - a.ids.length || (a.key < b.key ? -1 : 1));
}

// View settings from whatever was saved, with anything missing or wrong replaced
// by defaults. `focus` is the card to centre on when nothing says otherwise.
// `sizeDefault`: "Size by connections" when nothing was saved. The live view starts
// with it on; a tree saved before F6 has no such key and stays as it was (off).
function settings(saved = {}, focus = "", { sizeDefault = true } = {}) {
  return {
    mode: ["tree", "graph", "outline"].includes(saved.mode) ? saved.mode : focus ? "tree" : "graph",
    focus: typeof saved.focus === "string" ? saved.focus : focus,
    depth: [1, 2, 3].includes(saved.depth) ? saved.depth : 2,
    hiddenRelations: Array.isArray(saved.hiddenRelations) ? saved.hiddenRelations : [],
    hiddenTypes: Array.isArray(saved.hiddenTypes) ? saved.hiddenTypes : [],
    fields: saved.fields !== false,
    sizeByDegree: typeof saved.sizeByDegree === "boolean" ? saved.sizeByDegree : sizeDefault,
    showIsolated: saved.showIsolated === true,
    mentions: saved.mentions === true,
    group: typeof saved.group === "string" ? saved.group : "",
    tags: Array.isArray(saved.tags) ? saved.tags.filter((t) => typeof t === "string") : [],
    scopeFilter: typeof saved.scopeFilter === "string" ? saved.scopeFilter : "",
  };
}

const viewOf = (saved) => (saved?.view && Number.isFinite(saved.view.k) ? { ...saved.view } : null);

// A saved tree's document data (snake_case, see app/doc_kinds.py TreeData) to the
// view's snapshot ({ ...settings, view }) and back.
export function fromTreeData(data = {}) {
  return {
    ...settings({
      ...data, hiddenRelations: data.hidden_relations, hiddenTypes: data.hidden_types,
      sizeByDegree: data.size_by_degree ?? undefined, showIsolated: data.show_isolated, mentions: data.mentions,
      group: data.group, tags: data.tags, scopeFilter: data.scope_filter,
    }, "", { sizeDefault: false }),
    view: viewOf(data),
  };
}

export function toTreeData(snapshot) {
  return {
    mode: snapshot.mode,
    focus: snapshot.focus,
    depth: snapshot.depth,
    hidden_relations: snapshot.hiddenRelations,
    hidden_types: snapshot.hiddenTypes,
    fields: snapshot.fields,
    view: snapshot.view || null,
    size_by_degree: snapshot.sizeByDegree,
    show_isolated: snapshot.showIsolated,
    mentions: snapshot.mentions,
    group: snapshot.group,
    tags: snapshot.tags,
    scope_filter: snapshot.scopeFilter,
  };
}

// --- layouts (positions are node centres, in stage pixels) ---

function adjacencyOf(edges) {
  const adjacency = new Map();
  const add = (id, entry) => {
    if (!adjacency.has(id)) adjacency.set(id, []);
    adjacency.get(id).push(entry);
  };
  for (const edge of edges) {
    add(edge.source, { edge, other: edge.target, out: true });
    add(edge.target, { edge, other: edge.source, out: false });
  }
  return adjacency;
}

// Tree around `focus`, at most `depth` steps out. Returns id -> { x, y, col }.
function treeLayout(focus, edges, depth, typeOf, titleOf) {
  const adjacency = adjacencyOf(edges);
  const nodes = new Map([[focus, { col: 0, row: 0, children: [] }]]);
  let frontier = [focus];
  for (let step = 1; step <= depth && frontier.length; step++) {
    const next = [];
    for (const id of frontier) {
      const here = nodes.get(id);
      const links = [...(adjacency.get(id) || [])].sort((a, b) =>
        typeOf(a.edge).label.localeCompare(typeOf(b.edge).label) || titleOf(a.other).localeCompare(titleOf(b.other)));
      for (const { edge, other, out } of links) {
        if (nodes.has(other)) continue;
        // From the centre: its own relations go right, others' relations left.
        const side = here.col === 0 ? (out || typeOf(edge).symmetric ? 1 : -1) : Math.sign(here.col);
        nodes.set(other, { col: here.col + side, row: 0, children: [] });
        here.children.push(other);
        next.push(other);
      }
    }
    frontier = next;
  }

  // Rows: each leaf takes the next free row; a parent sits level with the middle
  // of its children. Each side is then centred on the focus card.
  const root = nodes.get(focus);
  for (const side of [1, -1]) {
    let row = 0;
    const place = (id) => {
      const node = nodes.get(id);
      if (!node.children.length) {
        node.row = row++;
        return;
      }
      node.children.forEach(place);
      node.row = (nodes.get(node.children[0]).row + nodes.get(node.children.at(-1)).row) / 2;
    };
    const roots = root.children.filter((id) => Math.sign(nodes.get(id).col) === side);
    roots.forEach(place);
    const shift = (row - 1) / 2;
    const move = (id) => {
      nodes.get(id).row -= shift;
      nodes.get(id).children.forEach(move);
    };
    roots.forEach(move);
  }
  return new Map([...nodes].map(([id, node]) => [id, { x: node.col * COL_W, y: node.row * ROW_H, col: node.col }]));
}

// Force layout (Fruchterman–Reingold) for the whole world. `previous` positions
// are kept as the starting point, so a refresh only nudges cards that changed.
// Written as a generator so a big graph can be laid out a slice at a time
// (RelationsView.layOutInSlices): now and then it yields how far it has got (0–1),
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

// Where a line from a box's centre towards (dx, dy) leaves the box.
export function boxExit(center, half, dx, dy) {
  const scale = Math.min(dx ? half.w / Math.abs(dx) : Infinity, dy ? half.h / Math.abs(dy) : Infinity);
  return { x: center.x + dx * scale, y: center.y + dy * scale };
}

// --- the view ---

// The live view's source: settings live in the tab, saved with the workspace layout.
function tabSource(ctx, id) {
  const saved = ctx.tab?.state || {};
  return {
    live: true,
    state: { ...settings(saved, id === WORLD ? "" : id), view: viewOf(saved) },
    save(snapshot) {
      if (!ctx.tab) return;
      ctx.tab.state = snapshot;
      ctx.workspace.tabChanged(ctx.tab.key);  // the title follows the centre card
    },
  };
}

export class RelationsView {
  constructor(container, id, ctx, source = tabSource(ctx, id)) {
    this.ctx = ctx;
    this.id = id;
    this.uid = uid("rel-");
    this.alive = true;
    this.data = null;
    this.positions = new Map();   // graph layout, kept between redraws so cards don't jump
    this.moved = new Map();       // cards dragged by hand since the last layout change
    this.layout = new Map();      // what's on screen now: id -> { x, y, col }
    this.nodeEls = new Map();
    this.current = "";            // the node that takes Tab (roving tabindex)
    this.hover = "";
    this.fittedKey = null;
    this.view = null;
    this.stats = null;            // per render: degree, isolated cards, groups, mention links
    this.trayIds = new Set();     // isolated cards drawn in the tray
    this.whole = true;            // showing the whole world (not a tree around one card)
    this.scopeIds = null;         // the cards a chosen saved filter matches
    this.positionsKey = null;     // what this.positions was laid out from (cards, lines, widths)
    this.drawLimit = DRAW_ITEMS;  // elements a drawing may have without asking (checks lower it to try every route on a small world)
    this.approved = 0;            // "Show anyway": the size (elements) approved; a bigger drawing asks again
    this.size = null;             // what the current settings draw: { items, cards, lines }
    this.drawn = null;            // the settings last drawn, and the approval then (Cancel goes back to them)
    this.job = null;              // a layout running in slices
    this.onlyGroup = null;        // over the limit with a group chosen: only it is drawn

    this.source = source;
    this.state = settings(source.state);
    this.view = viewOf(source.state);

    this.build(container);
    this.onData = () => this.scheduleLoad();
    ctx.store.addEventListener("card", this.onData);
    ctx.store.addEventListener("documents", this.onData);
    ctx.store.addEventListener("world", this.onData);
    this.resizeObserver = new ResizeObserver(() => {
      if (this.edgesStale && !this.canvas.hidden) {
        this.drawEdges();
        this.applyLit();
      }
      if (this.pendingFit) this.fit();
    });
    this.resizeObserver.observe(this.canvas);
    this.load();
  }

  // --- building ---

  build(container) {
    const modeButton = (mode, label, iconName) => {
      const button = h("button", { type: "button", class: "rel-mode", "aria-pressed": "false", dataset: { mode } },
        icon(iconName, "icon small"), label);
      button.addEventListener("click", () => this.setMode(mode));
      return button;
    };
    this.modeButtons = [modeButton("tree", "Tree", "tree"), modeButton("graph", "Graph", "globe"), modeButton("outline", "Outline", "file")];

    this.centre = h("div", { class: "rel-centre" });
    this.depth = h("select", { class: "link-input rel-depth", "aria-label": "Steps out from the centre card" },
      [1, 2, 3].map((n) => h("option", { value: String(n) }, plural(n, "step"))));
    this.depth.addEventListener("change", () => {
      this.state.depth = Number(this.depth.value);
      this.save();
      this.render();
    });
    this.filterButton = iconButton("filter", "Filter relations", { class: "icon-button rel-filter", "aria-haspopup": "menu", "aria-expanded": "false" });
    this.filterButton.addEventListener("click", () => {
      if (isMenuOpenFor(this.filterButton)) closeMenu();
      else openMenu(this.filterButton, this.filterItems(), { label: "Filter relations", rebuild: () => this.filterItems() });
    });

    const zoomOut = iconButton("minus", "Zoom out", { class: "icon-button" });
    const zoomIn = iconButton("plus", "Zoom in", { class: "icon-button" });
    const fit = iconButton("maximize", "Fit to view", { class: "icon-button" });
    zoomOut.addEventListener("click", () => this.zoomBy(1 / 1.25));
    zoomIn.addEventListener("click", () => this.zoomBy(1.25));
    fit.addEventListener("click", () => this.fit());  // everything, even with a group chosen
    this.zoomLabel = h("span", { class: "rel-zoom-label", "aria-hidden": "true" }, "100%");
    this.zoomTools = h("div", { class: "rel-zoom", role: "group", "aria-label": "Zoom" }, zoomOut, this.zoomLabel, zoomIn, fit);

    // The live view can be kept as a named relation tree (kinds/tree.js).
    let saveAs = null;
    if (this.source.live && getKind("tree")?.saveAs) {
      saveAs = h("button", { type: "button", class: "button ghost small rel-save" }, icon("plus", "icon small"), "Save as tree…");
      saveAs.addEventListener("click", () => getKind("tree").saveAs(this.ctx, this.snapshot(), this.suggestedName()));
    }

    // Connections (Graph and Outline): cards with no relations, groups, hubs.
    this.isolatedButton = h("button", { type: "button", class: "button ghost small rel-extra", "aria-pressed": "false" });
    this.isolatedButton.addEventListener("click", () => this.toggleIsolated());
    this.groupsButton = h("button", { type: "button", class: "button ghost small rel-extra", "aria-haspopup": "menu", "aria-expanded": "false" });
    this.groupsButton.addEventListener("click", () => {
      if (isMenuOpenFor(this.groupsButton)) closeMenu();
      else openMenu(this.groupsButton, this.groupItems(), { label: "Groups" });
    });
    this.hubsButton = h("button", { type: "button", class: "button ghost small rel-extra", "aria-haspopup": "menu", "aria-expanded": "false" },
      "Most connected");
    this.hubsButton.addEventListener("click", () => {
      if (isMenuOpenFor(this.hubsButton)) closeMenu();
      else openMenu(this.hubsButton, this.hubItems(), { label: "Most connected cards" });
    });
    this.extras = h("div", { class: "rel-extras", role: "group", "aria-label": "Connections" },
      this.isolatedButton, this.groupsButton, this.hubsButton);

    this.toolbar = h("div", { class: "rel-toolbar" },
      h("div", { class: "rel-modes", role: "group", "aria-label": "Layout" }, this.modeButtons),
      this.centre, this.depth, this.filterButton, saveAs, this.extras,
      h("span", { class: "rel-spacer" }),
      this.zoomTools);
    this.summary = h("p", { class: "rel-summary" });

    this.edgeLayer = svg("svg", { class: "rel-edges", "aria-hidden": "true" });
    this.labelLayer = h("div", { class: "rel-labels", "aria-hidden": "true" });
    this.nodeLayer = h("div", { class: "rel-nodes" });
    this.stage = h("div", { class: "rel-stage" }, this.edgeLayer, this.labelLayer, this.nodeLayer);
    const helpId = `${this.uid}-help`;
    this.canvas = h("div", { class: "rel-canvas", role: "group", "aria-label": "Relations", "aria-describedby": helpId },
      this.stage,
      h("p", { class: "visually-hidden", id: helpId },
        "Arrow keys move between related cards. Enter opens the card, Space centres on it. Plus and minus zoom, 0 fits everything in view."));
    this.message = h("div", { class: "rel-message", hidden: true });
    this.outline = h("div", { class: "rel-outline", hidden: true });

    this.root = h("div", { class: "rel-view" }, this.toolbar, this.summary, this.canvas, this.outline, this.message);
    container.append(this.root);
    this.bindCanvas();
  }

  suggestedName() {
    const focus = this.state.focus && this.doc(this.state.focus)?.title;
    return focus ? `${focus} relations` : `${this.ctx.store.world?.name || "World"} relations`;
  }

  // --- data ---

  async load() {
    clearTimeout(this.loadTimer);
    const world = urls.world(this.ctx.store.worldId);
    const { mentions, scopeFilter } = this.state;
    try {
      // The mentions layer and a saved filter's cards come with the relations.
      const [data, scope] = await Promise.all([
        api.get(`${world}/relations${mentions ? "?mentions=1" : ""}`),
        // A saved filter the store no longer lists is gone: not asked for, flagged.
        scopeFilter && this.ctx.store.getDoc("filter", scopeFilter)
          ? api.get(`${world}/documents/${encodeURIComponent(scopeFilter)}/results`).catch((error) => {
            if (error.status === 404) return null;  // the saved filter is gone: kept, flagged, ignored
            throw error;
          })
          : null,
      ]);
      this.data = data;
      this.scopeIds = scope ? new Set(scope.rows.map((row) => row.id)) : null;
      this.scopeMissing = Boolean(scopeFilter) && !scope;
    } catch (error) {
      if (!this.alive) return;
      if (!this.data) this.showMessage(`Couldn't load the relations. ${error.message}`, { retry: true });
      return;
    }
    if (!this.alive) return;
    this.render();
    if (this.focusWhenReady) {
      this.focusWhenReady = false;
      this.focus();
    }
  }

  // Card saves, renames, deletions and type changes can all change what's drawn.
  scheduleLoad() {
    clearTimeout(this.loadTimer);
    this.loadTimer = setTimeout(() => this.load(), 400);
  }

  snapshot() {
    return { ...this.state, view: this.view ? { ...this.view } : null };
  }

  save() {
    this.source.save(this.snapshot());
  }

  // Settings changed somewhere else (a saved tree edited in another pane or
  // window): show them, keeping the zoom they were saved with.
  applyRemote(snapshot) {
    this.state = settings(snapshot);
    this.view = viewOf(snapshot);
    this.layoutKey = undefined;  // redraw as on first load: use the saved view, don't refit
    this.render();
  }

  get types() {
    return new Map((this.data?.relation_types || []).map((t) => [t.id, t]));
  }

  typeOf(edge) {
    return this.types.get(edge.type) || { id: edge.type, label: edge.type.replace(/-/g, " "), inverse: "", symmetric: false };
  }

  doc(id) {
    return this.ctx.store.getDoc("card", id);
  }

  title(id) {
    return this.doc(id)?.title || "Missing card";
  }

  filtersActive() {
    const { hiddenRelations, hiddenTypes, fields, tags, scopeFilter } = this.state;
    return hiddenRelations.length > 0 || hiddenTypes.length > 0 || !fields || tags.length > 0 || Boolean(scopeFilter);
  }

  // Whether a card is in view: it exists, its type isn't hidden, it has one of the
  // chosen tags and the saved filter matches it. The centre card always is
  // (unless `asFocus` is false: would it be, were it not the centre?).
  inScope(id, { asFocus = true } = {}) {
    const doc = this.doc(id);
    if (!doc) return false;
    if (asFocus && id === this.state.focus) return true;
    if (this.state.hiddenTypes.includes(doc.type)) return false;
    if (this.state.tags.length) {
      const has = new Set((doc.tags || []).map(tagKey));
      if (!this.state.tags.some((tag) => has.has(tagKey(tag)))) return false;
    }
    return !this.scopeIds || this.scopeIds.has(id);
  }

  // Edges left after the filters, between cards that still exist. The centre card
  // always stays, even if its card type is filtered out.
  visibleEdges() {
    const { hiddenRelations, fields } = this.state;
    return (this.data?.edges || []).filter((edge) =>
      !hiddenRelations.includes(edge.type) && (fields || edge.origin !== "field") && this.inScope(edge.source) && this.inScope(edge.target));
  }

  // The mentions layer: one edge per (mentioning card, mentioned card) in view.
  mentionEdges() {
    if (!this.state.mentions || !this.data?.mentions) return [];
    return this.data.mentions
      .filter((m) => this.inScope(m.source) && this.inScope(m.target))
      .map((m) => ({ ...m, kind: "mention", type: "mention", origin: "mention" }));
  }

  // Cards in view with no edge in the layers that are on.
  isolatedIds(connected) {
    return [...this.ctx.store.documents.values()]
      .filter((doc) => doc.kind === "card" && !connected.has(doc.id) && this.inScope(doc.id))
      .map((doc) => doc.id)
      .sort((a, b) => this.title(a).localeCompare(this.title(b)));
  }

  // Per card: relations, mention links and mentions (text and tag apart).
  statsFor(ids, relationEdges, mentionEdges) {
    const degree = new Map(ids.map((id) => [id, { relations: 0, links: 0, text: 0, tag: 0 }]));
    for (const edge of relationEdges) {
      for (const id of [edge.source, edge.target]) {
        const d = degree.get(id);
        if (d) { d.relations += 1; d.links += 1; }
      }
    }
    for (const edge of mentionEdges) {
      for (const id of [edge.source, edge.target]) {
        const d = degree.get(id);
        if (d) { d.links += 1; d.text += edge.text; d.tag += edge.tag; }
      }
    }
    return degree;
  }

  degreeText(id) {
    const d = this.stats?.degree.get(id);
    if (!d) return "";
    return [plural(d.relations, "relation"), this.state.mentions ? mentionText(d.text, d.tag) : ""].filter(Boolean).join(" · ");
  }

  // --- rendering ---

  render() {
    if (!this.data) return;
    this.stopJob();
    this.onlyGroup = null;
    if (this.state.focus && !this.doc(this.state.focus)) this.state.focus = "";  // deleted meanwhile
    if (!this.state.focus && this.state.mode === "tree") this.state.mode = "graph";

    const edges = this.visibleEdges();
    const { mode, focus, depth } = this.state;
    this.root.classList.toggle("is-graph", mode === "graph");
    this.root.classList.toggle("is-tree", mode === "tree");

    let ids;
    let shownEdges = edges;
    let mentionEdges = [];
    this.whole = !(focus && mode !== "graph");  // the whole world (graph, or outline with no centre)
    if (!this.whole) {
      const tree = treeLayout(focus, edges, depth, (e) => this.typeOf(e), (id) => this.title(id));
      ids = [...tree.keys()];
      const inTree = new Set(ids);
      shownEdges = edges.filter((e) => inTree.has(e.source) && inTree.has(e.target));
      this.layout = tree;
    } else {
      mentionEdges = this.mentionEdges();
      shownEdges = mentionEdges.length ? [...edges, ...mentionEdges] : edges;
      ids = [...new Set(shownEdges.flatMap((e) => [e.source, e.target]))];
    }
    const connected = new Set(ids);
    this.stats = {
      degree: this.statsFor(ids, shownEdges.filter((e) => e.kind !== "mention"), mentionEdges),
      isolated: this.whole ? this.isolatedIds(connected) : [],
      groups: this.whole ? componentsOf(ids, shownEdges).filter((g) => g.ids.length > 1) : [],
      mentionEdges,
    };
    if (this.state.group && !this.stats.groups.some((g) => g.key === this.state.group)) this.state.group = "";
    this.renderToolbar();
    this.renderExtras();
    this.renderSummary(ids, shownEdges);
    const tray = this.whole && this.state.showIsolated ? this.stats.isolated : [];
    this.trayIds = new Set(this.state.mode === "graph" ? tray : []);
    this.trayLabel = null;

    if (!(this.data.edges || []).length && !mentionEdges.length && !tray.length) {
      this.showMessage("No relationships yet. Add one with “Add link” at the bottom of a card, or fill in a card-link property such as Located in.");
      return;
    }
    if (focus && ids.length === 1 && mode !== "graph") {
      this.showMessage(`${this.title(focus)} has no relationships${this.filtersActive() ? " with these filters" : " yet"}.`, { clear: this.filtersActive() });
      return;
    }
    if (!ids.length && !tray.length) {
      this.showMessage("Nothing matches these filters.", { clear: true });
      return;
    }
    this.message.hidden = true;

    if (mode === "outline") {
      this.canvas.hidden = true;
      this.zoomTools.hidden = true;
      this.outline.hidden = false;
      this.renderOutline(shownEdges);
      this.drawn = { state: structuredClone(this.state), approved: 0 };  // a list: never asks
      return;
    }
    this.outline.hidden = true;
    this.canvas.hidden = false;
    this.zoomTools.hidden = false;

    // A big drawing (the mentions layer, the tray, a deep tree, or simply a big
    // world) can keep the browser busy styling and painting for seconds. Over the
    // limit it asks first, and "Show anyway" approves that size only: anything
    // bigger asks again, whatever made it grow (a filter, a layer, the tray, a
    // group, another window's change, a saved tree opening). Back under the limit,
    // the approval is forgotten. Over the limit with a group chosen, only that
    // group is drawn.
    let drawTray = tray;
    if (mode === "graph") {
      const group = this.state.group && this.drawSize([...ids, ...tray], shownEdges).items > this.drawLimit
        && this.stats.groups.find((g) => g.key === this.state.group);
      if (group) {
        const members = new Set(group.ids);
        ids = ids.filter((id) => members.has(id));
        shownEdges = shownEdges.filter((e) => members.has(e.source) && members.has(e.target));
        drawTray = [];
        this.onlyGroup = group;
        this.trayIds = new Set();
        this.renderSummary(ids, shownEdges);
      }
    }
    this.size = this.drawSize(mode === "graph" ? [...ids, ...drawTray] : ids, shownEdges);
    if (this.size.items <= this.drawLimit) this.approved = 0;
    else if (this.size.items > this.approved) {
      this.showLimit(this.size);
      return;
    }
    this.limitShown = null;

    const layoutKey = JSON.stringify([mode, mode === "graph" ? "" : focus, depth, this.state.hiddenRelations, this.state.hiddenTypes, this.state.fields,
      ...(this.state.tags.length || this.state.scopeFilter || this.state.mentions || this.state.sizeByDegree || this.onlyGroup
        ? [this.state.tags, this.state.scopeFilter, this.state.mentions, this.state.sizeByDegree, ...(this.onlyGroup ? [this.onlyGroup.key] : [])] : [])]);
    if (mode === "graph") {
      // The layout depends only on the cards, the lines and the cards' widths. When
      // those are as last time (selecting a card, the tray, a group, a save that
      // changed no relation) the cards stay exactly where they are.
      const scale = (id) => (this.state.sizeByDegree ? scaleFor(this.stats.degree.get(id)?.links || 0) : 1);
      const widthOf = (id) => (46 + Math.min(this.title(id).length, 26) * 7.4) * scale(id);
      ids.sort();
      const positionsKey = JSON.stringify([ids, shownEdges.map((e) => [e.source, e.target]), ids.map(widthOf)]);
      if (positionsKey !== this.positionsKey) {
        if (ids.length > SLICE_FROM) {
          this.layOutInSlices(ids, shownEdges, widthOf, positionsKey);
          return;
        }
        this.positions = forceLayout(ids, shownEdges, this.positions, widthOf);
        this.positionsKey = positionsKey;
      }
      this.layout = new Map(this.positions);
      this.placeTray(drawTray);
    }
    if (layoutKey !== this.layoutKey) this.moved.clear();
    for (const [id, at] of this.moved) if (this.layout.has(id)) this.layout.set(id, { ...this.layout.get(id), ...at });

    this.drawNodes(mode === "graph" ? [...ids, ...drawTray] : ids);
    this.shownEdges = shownEdges;
    this.drawEdges();
    this.applyLit();
    this.applyGroup();
    this.drawn = { state: structuredClone(this.state), approved: this.approved };

    if (layoutKey !== this.layoutKey) {
      const first = this.layoutKey === undefined;
      this.layoutKey = layoutKey;
      if (first && this.view) this.applyView();
      else this.fit();
    } else {
      this.applyView();
    }
  }

  showMessage(text, { retry = false, clear = false } = {}) {
    this.canvas.hidden = true;
    this.outline.hidden = true;
    this.zoomTools.hidden = true;
    const actions = [];
    if (retry) {
      const button = h("button", { type: "button", class: "button ghost small" }, icon("retry", "icon small"), "Retry");
      button.addEventListener("click", () => this.load());
      actions.push(button);
    }
    if (clear) {
      const button = h("button", { type: "button", class: "button ghost small" }, "Clear filters");
      button.addEventListener("click", () => this.clearFilters());
      actions.push(button);
    }
    if (this.state.focus && this.state.mode !== "graph") {
      const button = h("button", { type: "button", class: "button ghost small" }, icon("globe", "icon small"), "Show the whole world");
      button.addEventListener("click", () => this.centreOn(""));
      actions.push(button);
    }
    // (replaceChildren would write a null as the text "null"; h() skips it.)
    this.message.replaceChildren(...[h("p", {}, text), actions.length ? h("p", { class: "rel-message-actions" }, actions) : null].filter(Boolean));
    this.message.hidden = false;
  }

  // How big a drawing is: the elements drawNodes and drawEdges make for these
  // cards and lines (a card 5, or 7 hidden from readers; a line 3, or 4 with an
  // arrowhead), the measure the browser's time follows; and the cards and lines,
  // to say it in words.
  drawSize(ids, edges) {
    const drawn = new Set(ids);
    let items = 0;
    for (const id of ids) items += this.doc(id)?.visible === false ? 7 : 5;
    let lines = 0;
    for (const edge of edges) {
      if (!drawn.has(edge.source) || !drawn.has(edge.target)) continue;
      lines += 1;
      items += edge.kind === "mention" || !this.typeOf(edge).symmetric ? 4 : 3;
    }
    return { items, cards: ids.length, lines };
  }

  // Over the limit: say what drawing it means, plainly, and offer to narrow it,
  // to go ahead (approving this size only), or not to draw it.
  showLimit(size) {
    const hadFocus = this.canvas.contains(document.activeElement) || this.message.contains(document.activeElement);
    this.canvas.hidden = true;
    this.outline.hidden = true;
    this.zoomTools.hidden = true;
    const button = (label, run, attrs = {}) => {
      const b = h("button", { type: "button", class: "button ghost small", ...attrs }, label);
      b.addEventListener("click", () => run(b));
      return b;
    };
    // The menus are the toolbar's own (they stay put while this message is redrawn).
    const actions = [
      button("Filter…", () => this.filterButton.click(), { "aria-haspopup": "menu" }),
      this.stats.groups.length ? button("Group…", () => this.groupsButton.click(), { "aria-haspopup": "menu" }) : null,
      button("Show anyway", () => {
        this.approved = size.items;
        this.render();
      }),
      button("Cancel", () => this.cancelDraw("Not drawn.")),
    ].filter(Boolean);
    const count = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
    const what = `${count(size.cards, "card")} and ${count(size.lines, "line")}`;
    const text = `This graph has ${what} to draw. Drawing that many may freeze this tab for several seconds, `
      + "and moving around the graph afterwards will be slow. Narrow it with a filter or a group, or Show anyway.";
    this.message.replaceChildren(h("p", {}, text), h("p", { class: "rel-message-actions" }, actions));
    this.message.hidden = false;
    if (hadFocus) actions[0].focus({ preventScroll: true });
    if (this.limitShown !== size.items) announce(text);
    this.limitShown = size.items;
  }

  // Not drawing it after all: back to the settings last drawn (with the approval
  // they had), or, when there are none to go back to (a view that hasn't drawn
  // yet, or one that grew by another window's change), the Outline, a list that
  // never asks.
  cancelDraw(said) {
    this.stopJob();
    const hadFocus = this.root.contains(document.activeElement);
    const back = this.drawn && JSON.stringify(this.drawn.state) !== JSON.stringify(this.state) ? this.drawn : null;
    if (back) {
      const reload = back.state.mentions !== this.state.mentions || back.state.scopeFilter !== this.state.scopeFilter;
      this.state = structuredClone(back.state);
      this.approved = back.approved;
      this.save();
      if (reload) this.load();  // the mentions and a saved filter's cards come with the data
      else this.render();
      announce(`${said} Back to the graph as it was.`);
    } else {
      this.approved = 0;
      this.state.mode = "outline";
      this.save();
      this.render();
      announce(`${said} Showing the Outline instead.`);
    }
    if (hadFocus) this.focus();
  }

  // Lay a big graph out a slice at a time, so the tab never freezes: the same
  // steps as forceLayout, so the same result. Each slice works about SLICE_MS and
  // is its own task, so the browser can draw a frame and take input between
  // slices. (Waiting for animation frames instead starves the work when nothing
  // on screen changes: browsers then run them rarely.) Progress shows in place
  // of the graph, with Cancel.
  layOutInSlices(ids, edges, widthOf, key) {
    this.canvas.hidden = true;
    this.outline.hidden = true;
    this.zoomTools.hidden = true;
    this.limitShown = null;
    // The widths as they are now: a card renamed meanwhile can't change them halfway.
    const widths = new Map(ids.map((id) => [id, widthOf(id)]));
    const steps = forceSteps(ids, edges, this.positions, (id) => widths.get(id));
    const bar = h("div", { class: "rel-progress-bar" });
    const meter = h("div", { class: "rel-progress", role: "progressbar", "aria-label": "Laying out the graph",
      "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": "0" }, bar);
    const percent = h("span", {}, "0%");
    const cancel = h("button", { type: "button", class: "button ghost small" }, "Cancel");
    cancel.addEventListener("click", () => {
      this.stopJob();
      if (this.approved) {
        // A drawing that asked first: forget the approval, and ask again.
        this.approved = 0;
        this.render();
        this.message.querySelector("button")?.focus();
        announce("Stopped laying out the graph.");
      } else {
        this.cancelDraw("Stopped laying out the graph.");
      }
    });
    const hadFocus = this.root.contains(document.activeElement);
    this.message.replaceChildren(h("p", {}, `Laying out ${ids.length.toLocaleString()} cards… `, percent), meter,
      h("p", { class: "rel-message-actions" }, cancel));
    this.message.hidden = false;
    if (hadFocus) cancel.focus({ preventScroll: true });
    announce(`Laying out ${ids.length.toLocaleString()} cards. Cancel stops it.`);
    const job = { channel: new MessageChannel() };
    const tick = () => {
      if (this.job !== job || !this.alive) return;
      const until = performance.now() + SLICE_MS;
      let step;
      do step = steps.next(); while (!step.done && performance.now() < until);
      if (step.done) {
        this.job = null;
        this.positions = step.value;
        this.positionsKey = key;
        const focusHere = this.message.contains(document.activeElement);
        this.render();
        if (focusHere) this.focus();
        announce(`Laid out ${ids.length.toLocaleString()} cards.`);
        return;
      }
      const done = Math.floor(step.value * 100);
      bar.style.width = `${done}%`;
      meter.setAttribute("aria-valuenow", String(done));
      percent.textContent = `${done}%`;
      job.channel.port2.postMessage(null);
    };
    job.channel.port1.onmessage = tick;
    this.job = job;
    job.channel.port2.postMessage(null);
  }

  stopJob() {
    if (!this.job) return;
    this.job.channel.port1.onmessage = null;
    this.job.channel.port1.close();
    this.job = null;
  }

  // "N with no relations", "N groups", "Most connected": Graph and Outline.
  renderExtras() {
    this.extras.hidden = !this.whole;
    if (!this.whole) return;
    const { isolated, groups } = this.stats;
    this.isolatedButton.textContent = `${isolated.length} with no relations`;
    this.isolatedButton.setAttribute("aria-pressed", String(this.state.showIsolated));
    this.isolatedButton.classList.toggle("is-on", this.state.showIsolated);
    this.isolatedButton.title = this.state.showIsolated ? "Hide the cards with no relations" : "Show the cards with no relations";
    this.groupsButton.textContent = plural(groups.length, "group");
    this.groupsButton.classList.toggle("is-on", Boolean(this.state.group));
    this.groupsButton.disabled = !groups.length;
    this.hubsButton.disabled = !this.stats.degree.size;
  }

  renderToolbar() {
    const { mode, focus, depth } = this.state;
    for (const button of this.modeButtons) {
      const on = button.dataset.mode === mode;
      button.setAttribute("aria-pressed", String(on));
      button.classList.toggle("is-on", on);
    }
    const tree = this.modeButtons[0];
    tree.disabled = !focus;
    tree.title = focus ? "" : "Select a card first, then switch to Tree";

    if (focus) {
      const doc = this.doc(focus);
      const type = this.ctx.store.cardType(doc?.type);
      const open = h("button", { type: "button", class: "ref", style: toneStyle(type), title: "Open the card" },
        typeIcon(type, "icon small"), this.title(focus));
      open.addEventListener("click", (event) => this.openCard(focus, event));
      const clear = iconButton("x", mode === "graph" ? "Clear selection" : "Show the whole world", { class: "icon-button small rel-centre-clear" });
      clear.addEventListener("click", () => this.centreOn(""));
      // How connected the selected card is (relations and, with the layer on,
      // mentions with those by tag counted apart).
      const degree = mode === "graph" && this.stats?.degree.has(focus) ? this.degreeText(focus) : "";
      this.centre.replaceChildren(...[h("span", { class: "rel-centre-label" }, mode === "graph" ? "Selected" : "Centred on"), open,
        degree ? h("span", { class: "rel-degree" }, degree) : null, clear].filter(Boolean));
    } else {
      this.centre.replaceChildren(h("span", { class: "rel-centre-label" }, "Whole world"));
    }
    this.depth.value = String(depth);
    this.depth.hidden = !focus || mode === "graph";
    this.filterButton.classList.toggle("has-filter", this.filtersActive());
    this.filterButton.setAttribute("aria-label", this.filtersActive() ? "Filter relations (filters on)" : "Filter relations");
  }

  renderSummary(ids, edges) {
    const { mode, focus, depth } = this.state;
    const parts = [];
    const mentions = edges.filter((e) => e.kind === "mention").length;
    if (focus && mode !== "graph") parts.push(`${plural(ids.length - 1, "card")} within ${plural(depth, "step")}`);
    else parts.push(plural(ids.length, "card"));
    parts.push(plural(edges.length - mentions, "relation"));
    if (mentions) parts.push(plural(mentions, "mention link"));
    if (!focus || mode === "graph") {
      const isolated = this.stats.isolated.length;
      const plain = !this.state.showIsolated && !this.state.mentions && !this.state.tags.length && !this.state.scopeFilter;
      if (plain) {
        // As before F6, so trees saved before it read the same.
        const unrelated = [...this.ctx.store.documents.values()].filter((d) => d.kind === "card" && !ids.includes(d.id)).length;
        if (unrelated) parts.push(`${plural(unrelated, "card")} without relations not shown`);
      } else if (isolated) {
        parts.push(this.state.showIsolated
          ? `${plural(isolated, "card")} without relations ${mode === "graph" ? "in the tray" : "listed below"}`
          : `${plural(isolated, "card")} without relations not shown`);
      }
      if (this.onlyGroup) parts.push(`only a group of ${this.onlyGroup.ids.length} is drawn: the whole graph is too big to draw at once`);
      else if (this.state.group) {
        const group = this.stats.groups.find((g) => g.key === this.state.group);
        if (group) parts.push(`showing a group of ${group.ids.length}`);
      }
    }
    if (this.scopeMissing) parts.push("the saved filter chosen here no longer exists, so it's ignored");
    const children = [parts.join(" · ")];
    if (this.filtersActive()) {
      const clear = h("button", { type: "button", class: "link-button" }, "Clear");
      clear.addEventListener("click", () => this.clearFilters());
      children.push(" · Filtered · ", clear);
    }
    this.summary.replaceChildren(...children);
  }

  drawNodes(ids) {
    const { store } = this.ctx;
    const hadFocus = this.nodeLayer.contains(document.activeElement) ? document.activeElement.dataset.id : "";
    const counts = new Map();
    for (const edge of this.visibleEdges()) {
      counts.set(edge.source, (counts.get(edge.source) || 0) + 1);
      counts.set(edge.target, (counts.get(edge.target) || 0) + 1);
    }
    this.relationCounts = counts;
    if (!ids.includes(this.current)) this.current = ids.includes(this.state.focus) ? this.state.focus : ids[0];

    this.nodeEls = new Map();
    this.nodeLayer.replaceChildren(...ids.map((id) => {
      const doc = this.doc(id);
      const type = store.cardType(doc?.type);
      const at = this.layout.get(id);
      const isFocus = id === this.state.focus;
      const isolated = this.trayIds.has(id);
      const d = this.stats?.degree.get(id);
      const scale = this.state.sizeByDegree && !isolated && d ? scaleFor(d.links) : 1;
      const node = h("button", {
        type: "button",
        class: `rel-node${isFocus ? " is-focus" : ""}${doc?.visible === false ? " is-hidden-card" : ""}${isolated ? " is-isolated" : ""}${scale !== 1 ? " is-sized" : ""}`,
        tabindex: id === this.current ? "0" : "-1",
        dataset: { id },
        style: { ...toneStyle(type), left: `${at.x}px`, top: `${at.y}px`, ...(scale !== 1 ? { "--node-scale": scale.toFixed(3) } : {}) },
        "aria-label": this.nodeLabel(id),
      },
        h("span", { class: "rel-node-icon" }, typeIcon(type, "icon small")),
        h("span", { class: "rel-node-title" }, doc?.title || "Missing card"),
        doc?.visible === false ? icon("eye-off", "icon small rel-node-flag") : null);
      this.nodeEls.set(id, node);
      return node;
    }));
    if (hadFocus && this.nodeEls.has(hadFocus)) this.nodeEls.get(hadFocus).focus({ preventScroll: true });
    else if (hadFocus) this.nodeEls.get(this.current)?.focus({ preventScroll: true });
  }

  // A card's spoken name in the graph: title, type, "centre", its relations (and
  // mentions), or that it has none (the tray).
  nodeLabel(id) {
    const doc = this.doc(id);
    const type = this.ctx.store.cardType(doc?.type);
    const d = this.stats?.degree.get(id);
    const name = `${doc?.title || "Missing card"}, ${type?.name || "card"}${id === this.state.focus ? ", centre" : ""}.`;
    if (this.trayIds.has(id)) return `${name} No relations${this.state.mentions ? " or mentions" : ""}.`;
    const mentions = this.state.mentions && d ? ` ${mentionText(d.text, d.tag)}.` : "";
    return `${name} ${plural(this.relationCounts?.get(id) || 0, "relation")}.${mentions}`;
  }

  // Lines between cards, with an arrowhead for one-way relations and a label
  // reading from source to target. Field relations are dashed.
  drawEdges() {
    // A card drawn bigger for its connections (--node-scale) has a bigger box.
    const scaleOf = (el) => Number(el.style.getPropertyValue("--node-scale")) || 1;
    const half = new Map([...this.nodeEls].map(([id, el]) => [id, { w: (el.offsetWidth / 2) * scaleOf(el) + 4, h: (el.offsetHeight / 2) * scaleOf(el) + 4 }]));
    this.edgesStale = [...this.nodeEls.values()].some((el) => !el.offsetWidth);
    const paths = [];
    const labels = [];
    this.edgeEls = [];
    // Several relations between the same two cards fan out instead of overlapping.
    const pairKey = (e) => [e.source, e.target].sort().join("|");
    const pairs = new Map();
    for (const edge of this.shownEdges) pairs.set(pairKey(edge), [...(pairs.get(pairKey(edge)) || []), edge]);
    for (const edge of this.shownEdges) {
      const a = this.layout.get(edge.source);
      const b = this.layout.get(edge.target);
      if (!a || !b) continue;
      // A mention link reads "7 mentions (2 by tag)" and always points one way.
      const mention = edge.kind === "mention";
      const type = mention ? { label: mentionText(edge.text, edge.tag), symmetric: false } : this.typeOf(edge);
      let start, end, c1, c2;
      if (this.state.mode === "tree" && a.col !== b.col) {
        const dir = Math.sign(b.x - a.x);
        start = { x: a.x + dir * half.get(edge.source).w, y: a.y };
        end = { x: b.x - dir * half.get(edge.target).w, y: b.y };
        const mid = (start.x + end.x) / 2;
        c1 = { x: mid, y: start.y };
        c2 = { x: mid, y: end.y };
      } else if (this.state.mode === "tree") {
        // Same column: bow out to the side, away from the centre.
        const out = (a.col >= 0 ? 1 : -1);
        start = { x: a.x + out * half.get(edge.source).w, y: a.y };
        end = { x: b.x + out * half.get(edge.target).w, y: b.y };
        const bow = out * (50 + Math.abs(b.y - a.y) * 0.25);
        c1 = { x: start.x + bow, y: start.y };
        c2 = { x: end.x + bow, y: end.y };
      } else {
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        start = boxExit(a, half.get(edge.source), dx, dy);
        end = boxExit(b, half.get(edge.target), -dx, -dy);
        c1 = { x: start.x + (end.x - start.x) / 3, y: start.y + (end.y - start.y) / 3 };
        c2 = { x: start.x + ((end.x - start.x) * 2) / 3, y: start.y + ((end.y - start.y) * 2) / 3 };
      }
      const siblings = pairs.get(pairKey(edge));
      if (siblings.length > 1) {
        // Offset both control points sideways; the sign follows a fixed pair order so
        // edges pointing either way between the two cards still spread apart.
        const offset = (siblings.indexOf(edge) - (siblings.length - 1) / 2) * FAN * (4 / 3);
        const [first] = [edge.source, edge.target].sort();
        const flip = first === edge.source ? 1 : -1;
        const dx = end.x - start.x;
        const dy = end.y - start.y;
        const length = Math.hypot(dx, dy) || 1;
        const nx = (-dy / length) * offset * flip;
        const ny = (dx / length) * offset * flip;
        c1 = { x: c1.x + nx, y: c1.y + ny };
        c2 = { x: c2.x + nx, y: c2.y + ny };
      }
      const classes = `rel-edge${edge.origin === "field" ? " is-field" : ""}${mention ? " is-mention" : ""}`;
      const group = svg("g", { class: classes });
      group.append(svg("path", { d: `M${start.x},${start.y} C${c1.x},${c1.y} ${c2.x},${c2.y} ${end.x},${end.y}`, class: "rel-line" }));
      if (!type.symmetric) {
        const angle = Math.atan2(end.y - c2.y, end.x - c2.x);
        const size = 8;
        const p1 = { x: end.x - size * Math.cos(angle - 0.45), y: end.y - size * Math.sin(angle - 0.45) };
        const p2 = { x: end.x - size * Math.cos(angle + 0.45), y: end.y - size * Math.sin(angle + 0.45) };
        group.append(svg("path", { d: `M${end.x},${end.y} L${p1.x},${p1.y} L${p2.x},${p2.y} Z`, class: "rel-arrow" }));
      }
      paths.push(group);
      // Labels sit on the curve. In a tree, lines bunch up where they leave a card
      // with many relations, so each label moves toward its outer card, where the
      // rows are spread apart; elsewhere it sits at the middle.
      let t = 0.5;
      if (this.state.mode === "tree" && a.col !== b.col) t = Math.abs(b.col) > Math.abs(a.col) ? 0.72 : 0.28;
      const u = 1 - t;
      const mid = {
        x: u * u * u * start.x + 3 * u * u * t * c1.x + 3 * u * t * t * c2.x + t * t * t * end.x,
        y: u * u * u * start.y + 3 * u * u * t * c1.y + 3 * u * t * t * c2.y + t * t * t * end.y,
      };
      const label = h("span", { class: `rel-edge-label${edge.origin === "field" ? " is-field" : ""}${mention ? " is-mention" : ""}`,
        style: { left: `${mid.x}px`, top: `${mid.y}px` } }, type.label);
      labels.push(label);
      this.edgeEls.push({ edge, group, label });
    }
    this.edgeLayer.replaceChildren(...paths);
    this.labelLayer.replaceChildren(...labels, this.trayLabel || []);
  }

  // The cards with no relations, in a tidy grid under the graph: not part of the
  // force layout, and drawn dimmed. The label is visual; each card says it too.
  placeTray(tray) {
    this.trayLabel = null;
    if (!tray.length) return;
    let minX = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const at of this.positions.values()) {
      minX = Math.min(minX, at.x);
      maxX = Math.max(maxX, at.x);
      maxY = Math.max(maxY, at.y);
    }
    if (!this.positions.size) {
      minX = 0;
      maxX = 0;
      maxY = -TRAY_GAP;
    }
    const cols = Math.max(1, Math.floor(Math.max(maxX - minX, TRAY_CELL.w * 6) / TRAY_CELL.w));
    const top = maxY + TRAY_GAP;
    tray.forEach((id, i) => {
      this.layout.set(id, { x: minX + (i % cols) * TRAY_CELL.w + TRAY_CELL.w / 2, y: top + Math.floor(i / cols) * TRAY_CELL.h });
    });
    this.trayLabel = h("span", { class: "rel-tray-label", style: { left: `${minX}px`, top: `${top - 46}px` } },
      `No relations (${tray.length})`);
  }

  // A chosen group: the rest is dimmed.
  applyGroup() {
    const group = this.state.group && this.stats.groups.find((g) => g.key === this.state.group);
    const members = group ? new Set(group.ids) : null;
    for (const [id, el] of this.nodeEls) el.classList.toggle("is-dimmed", Boolean(members) && !members.has(id));
    for (const { edge, group: g, label } of this.edgeEls || []) {
      const out = Boolean(members) && !(members.has(edge.source) && members.has(edge.target));
      g.classList.toggle("is-dimmed", out);
      label.classList.toggle("is-dimmed", out);
    }
  }

  // Selecting a card in the graph only changes what's lit: no new layout, nothing
  // drawn again. Not when the old selection is drawn only because it was selected
  // (a filter hides it once it isn't): then the caller draws everything.
  relight(id) {
    const old = this.state.focus;
    if (this.state.mode !== "graph" || this.canvas.hidden || (id && !this.nodeEls.has(id))) return false;
    if (old && !this.inScope(old, { asFocus: false })) return false;
    this.state.focus = id;
    for (const key of [old, id]) {
      const el = this.nodeEls.get(key);
      if (!el) continue;
      el.classList.toggle("is-focus", key === id);
      el.setAttribute("aria-label", this.nodeLabel(key));
    }
    if (id) this.setCurrent(id);
    this.renderToolbar();
    this.applyLit();
    return true;
  }

  // Graph: the selected card (and the one under the pointer or keyboard) light up
  // their relations and show their labels.
  applyLit() {
    const lit = new Set([this.state.mode === "graph" ? this.state.focus : "", this.hover].filter(Boolean));
    const near = new Set();
    for (const { edge, group, label } of this.edgeEls || []) {
      const on = lit.has(edge.source) || lit.has(edge.target);
      group.classList.toggle("is-lit", on);
      label.classList.toggle("is-lit", on);
      if (on) near.add(edge.source).add(edge.target);
    }
    for (const [id, el] of this.nodeEls) el.classList.toggle("is-near", near.has(id) && !lit.has(id));
    this.stage.classList.toggle("has-lit", lit.size > 0);
  }

  renderOutline(edges) {
    const { store } = this.ctx;
    const ref = (id) => {
      const doc = this.doc(id);
      const type = store.cardType(doc?.type);
      const button = h("button", { type: "button", class: "ref", style: toneStyle(type), title: "Open (Ctrl-click to open beside)" },
        typeIcon(type, "icon small"), this.title(id));
      button.addEventListener("click", (event) => this.openCard(id, event));
      return button;
    };
    const order = [...this.types.keys()];
    const groups = new Map();
    for (const edge of edges.filter((e) => e.kind !== "mention")) {
      if (!groups.has(edge.type)) groups.set(edge.type, []);
      groups.get(edge.type).push(edge);
    }
    const sorted = [...groups].sort(([a], [b]) => {
      const ia = order.indexOf(a);
      const ib = order.indexOf(b);
      return (ia < 0 ? 999 : ia) - (ib < 0 ? 999 : ib) || a.localeCompare(b);
    });
    const byTitle = (a, b) => this.title(a.source).localeCompare(this.title(b.source)) || this.title(a.target).localeCompare(this.title(b.target));
    this.outline.replaceChildren(...sorted.map(([typeId, list]) => {
      const type = this.typeOf({ type: typeId });
      const note = type.symmetric ? "two-way" : type.inverse ? `reverse: ${type.inverse}` : "";
      return h("section", { class: "rel-outline-group" },
        h("h3", {}, type.label, note ? h("span", { class: "rel-outline-note" }, note) : null),
        h("ul", { class: "link-list" }, list.sort(byTitle).map((edge) =>
          h("li", {}, ref(edge.source), h("span", { class: "relation" }, type.label), ref(edge.target),
            edge.origin === "field" ? h("span", { class: "rel-outline-note" }, "from a property") : null))));
    }), ...(this.whole ? this.outlineExtras(ref) : [this.outlineWorldNote()]));
  }

  // Centred on one card, the Outline lists its neighbourhood; the world's
  // connections (Most connected, Groups, …) are one step away.
  outlineWorldNote() {
    const button = h("button", { type: "button", class: "button ghost small" }, icon("globe", "icon small"), "Show the whole world");
    button.addEventListener("click", () => this.centreOn(""));
    return h("section", { class: "rel-outline-extra" }, h("h3", {}, "Connections"),
      h("p", {}, `Centred on ${this.title(this.state.focus)}. Most connected cards, groups, cards with no relations and mentions are listed for the whole world. `, button));
  }

  // The Outline's view of everything the graph adds (F6), after the relations:
  // the most connected cards, the groups, the cards with no relations and the
  // mentions. Every one can be reached and acted on from here.
  outlineExtras(ref) {
    const { degree, groups, isolated, mentionEdges } = this.stats;
    const section = (title, ...body) => h("section", { class: "rel-outline-extra" }, h("h3", {}, title), ...body);
    const inGraph = (label, run) => {
      const button = h("button", { type: "button", class: "button ghost small" }, label);
      button.addEventListener("click", run);
      return button;
    };
    const long = (key, items, row) => {
      this.outlineAll ??= new Set();
      const shown = this.outlineAll.has(key) ? items : items.slice(0, OUTLINE_FIRST);
      const out = [h("ul", { class: "link-list" }, shown.map((item) => h("li", {}, row(item))))];
      if (shown.length < items.length) {
        const more = h("button", { type: "button", class: "link-button" }, `Show all ${items.length}`);
        more.addEventListener("click", () => {
          this.outlineAll.add(key);
          this.render();
        });
        out.push(more);
      }
      return out;
    };
    const out = [];
    const hubs = this.hubs();
    if (hubs.length) {
      out.push(section("Most connected", h("ol", { class: "link-list" }, hubs.map((id) => h("li", {}, ref(id),
        h("span", { class: "relation" }, this.degreeText(id)),
        inGraph("Select in graph", () => this.selectHub(id)))))));
    }
    if (groups.length) {
      out.push(section(`Groups (${groups.length})`, h("ul", { class: "rel-outline-groups" }, groups.map((group) => {
        const members = [...group.ids].sort((a, b) => (degree.get(b)?.links || 0) - (degree.get(a)?.links || 0) || this.title(a).localeCompare(this.title(b)));
        return h("li", {},
          h("details", {},
            h("summary", {}, `Group of ${group.ids.length}: ${members.slice(0, 3).map((id) => this.title(id)).join(", ")}${members.length > 3 ? ", …" : ""}`),
            ...long(`group:${group.key}`, members, (id) => [ref(id), h("span", { class: "relation" }, this.degreeText(id))])),
          inGraph("Show in graph", () => this.showGroup(group.key)));
      }))));
    }
    if (this.state.showIsolated) {
      out.push(section(`Isolated (${isolated.length})`,
        isolated.length ? long("isolated", isolated, (id) => ref(id)) : h("p", { class: "rel-outline-note" }, "Every card here has a relation."),
        inGraph("Hide them", () => this.toggleIsolated())));
    } else if (isolated.length) {
      out.push(section("Isolated", h("p", {}, `${plural(isolated.length, "card")} with no relations aren't listed. `,
        inGraph("List them", () => this.toggleIsolated()))));
    }
    if (this.state.mentions) {
      const rows = [...mentionEdges].sort((a, b) => b.text + b.tag - (a.text + a.tag) || this.title(a.source).localeCompare(this.title(b.source)));
      out.push(section(`Mentions (${plural(rows.length, "link")})`, rows.length
        ? long("mentions", rows, (m) => [ref(m.source), h("span", { class: "relation" }, `names (${mentionText(m.text, m.tag)})`), ref(m.target)])
        : h("p", { class: "rel-outline-note" }, "No card names another here.")));
    }
    return out;
  }

  // The most connected cards (relations, plus mention links when that layer is on).
  hubs() {
    const degree = this.stats?.degree || new Map();
    return [...degree.entries()]
      .filter(([id, d]) => d.links > 0 && !this.trayIds?.has(id))
      .sort((a, b) => b[1].links - a[1].links || this.title(a[0]).localeCompare(this.title(b[0])))
      .slice(0, MOST_CONNECTED)
      .map(([id]) => id);
  }

  // --- pan and zoom ---

  applyView() {
    if (!this.view) return;
    const { x, y, k } = this.view;
    this.stage.style.transform = `translate(${x}px, ${y}px) scale(${k})`;
    this.canvas.style.setProperty("--grid", `${24 * k}px`);
    this.canvas.style.backgroundPosition = `${x}px ${y}px`;
    this.zoomLabel.textContent = `${Math.round(k * 100)}%`;
  }

  setView(view, { persist = true } = {}) {
    this.view = { x: view.x, y: view.y, k: Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, view.k)) };
    this.applyView();
    if (persist) {
      clearTimeout(this.viewTimer);
      this.viewTimer = setTimeout(() => this.save(), 300);
    }
  }

  // Zoom keeping the stage point under (cx, cy) (canvas pixels) where it is.
  zoomBy(factor, cx = this.canvas.clientWidth / 2, cy = this.canvas.clientHeight / 2) {
    const view = this.view || { x: 0, y: 0, k: 1 };
    const k = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, view.k * factor));
    const ratio = k / view.k;
    this.setView({ x: cx - (cx - view.x) * ratio, y: cy - (cy - view.y) * ratio, k });
  }

  // Fit everything (or only these cards: a group) in view.
  fit(only = null) {
    const width = this.canvas.clientWidth;
    const height = this.canvas.clientHeight;
    if (!width || !height || !this.nodeEls.size) {
      this.pendingFit = true;  // not laid out yet (hidden pane): fit once it has a size
      return;
    }
    this.pendingFit = false;
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const [id, el] of this.nodeEls) {
      if (only && !only.has(id)) continue;
      const at = this.layout.get(id);
      const s = Number(el.style.getPropertyValue("--node-scale")) || 1;
      minX = Math.min(minX, at.x - (el.offsetWidth * s) / 2);
      maxX = Math.max(maxX, at.x + (el.offsetWidth * s) / 2);
      minY = Math.min(minY, at.y - (el.offsetHeight * s) / 2);
      maxY = Math.max(maxY, at.y + (el.offsetHeight * s) / 2);
    }
    const pad = 48;
    const k = Math.min(1.2, (width - pad * 2) / Math.max(maxX - minX, 1), (height - pad * 2) / Math.max(maxY - minY, 1));
    const tree = this.state.mode === "tree";
    const zoom = Math.min(MAX_ZOOM, Math.max(tree ? TREE_MIN_FIT : MIN_ZOOM, k));
    // A tree too big to fit at a readable size shows as much as it can, but never
    // pushes its centre card out of view.
    const centre = { x: (minX + maxX) / 2, y: (minY + maxY) / 2 };
    const focus = tree && zoom > k ? this.layout.get(this.state.focus) : null;
    if (focus) {
      const reachX = Math.max(0, width / 2 - 140) / zoom;
      const reachY = Math.max(0, height / 2 - 60) / zoom;
      centre.x = Math.min(Math.max(centre.x, focus.x - reachX), focus.x + reachX);
      centre.y = Math.min(Math.max(centre.y, focus.y - reachY), focus.y + reachY);
    }
    this.setView({ x: width / 2 - centre.x * zoom, y: height / 2 - centre.y * zoom, k: zoom });
  }

  // --- pointer and keyboard ---

  bindCanvas() {
    const canvas = this.canvas;
    canvas.addEventListener("wheel", (event) => {
      event.preventDefault();
      const rect = canvas.getBoundingClientRect();
      if (event.ctrlKey || event.metaKey) {
        this.zoomBy(Math.exp(-event.deltaY * 0.0025), event.clientX - rect.left, event.clientY - rect.top);
      } else {
        const view = this.view || { x: 0, y: 0, k: 1 };
        this.setView({ ...view, x: view.x - event.deltaX, y: view.y - event.deltaY });
      }
    }, { passive: false });

    canvas.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      const node = event.target.closest(".rel-node");
      const startX = event.clientX;
      const startY = event.clientY;
      const view = this.view || { x: 0, y: 0, k: 1 };
      const origin = node ? { ...this.layout.get(node.dataset.id) } : null;
      let dragging = false;

      const move = (moveEvent) => {
        const dx = moveEvent.clientX - startX;
        const dy = moveEvent.clientY - startY;
        if (!dragging && Math.hypot(dx, dy) < DRAG_SLOP) return;
        if (!dragging) {
          dragging = true;
          canvas.classList.add(node ? "is-dragging-node" : "is-panning");
        }
        if (node) {
          // Move the card by hand; lasts until the layout is redrawn.
          const id = node.dataset.id;
          const at = { x: origin.x + dx / view.k, y: origin.y + dy / view.k };
          this.moved.set(id, at);
          this.layout.set(id, { ...this.layout.get(id), ...at });
          if (this.state.mode === "graph") this.positions.set(id, at);
          node.style.left = `${at.x}px`;
          node.style.top = `${at.y}px`;
          this.drawEdges();
          this.applyLit();
        } else {
          this.setView({ ...view, x: view.x + dx, y: view.y + dy });
        }
      };
      const end = () => {
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", end);
        window.removeEventListener("pointercancel", end);
        canvas.classList.remove("is-dragging-node", "is-panning");
        if (dragging && node) this.suppressClick = true;
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", end);
      window.addEventListener("pointercancel", end);
    });

    this.nodeLayer.addEventListener("click", (event) => {
      const node = event.target.closest(".rel-node");
      if (!node) return;
      if (this.suppressClick) {
        this.suppressClick = false;
        return;
      }
      if (event.ctrlKey || event.metaKey) this.openCard(node.dataset.id, event);
      else this.centreOn(node.dataset.id, { keepFocus: true });
    });
    this.nodeLayer.addEventListener("dblclick", (event) => {
      const node = event.target.closest(".rel-node");
      if (node) this.openCard(node.dataset.id);
    });
    this.nodeLayer.addEventListener("pointerover", (event) => this.setHover(event.target.closest(".rel-node")?.dataset.id || ""));
    this.nodeLayer.addEventListener("pointerleave", () => this.setHover(""));
    this.nodeLayer.addEventListener("focusin", (event) => {
      const id = event.target.closest(".rel-node")?.dataset.id;
      if (!id) return;
      this.setCurrent(id);
      this.setHover(id);
      if (event.target.matches(":focus-visible")) this.scrollIntoView(id);
    });
    this.nodeLayer.addEventListener("focusout", () => this.setHover(""));

    canvas.addEventListener("keydown", (event) => {
      if (event.altKey) return;
      const id = event.target.closest?.(".rel-node")?.dataset.id;
      const arrows = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1] };
      if (id && arrows[event.key] && !event.ctrlKey) {
        event.preventDefault();
        this.step(id, ...arrows[event.key]);
      } else if (id && event.key === "Enter") {
        event.preventDefault();
        this.openCard(id, event);
      } else if (id && event.key === " ") {
        event.preventDefault();
        this.centreOn(id, { keepFocus: true });
      } else if (event.key === "+" || event.key === "=") {
        event.preventDefault();
        this.zoomBy(1.25);
      } else if (event.key === "-") {
        event.preventDefault();
        this.zoomBy(1 / 1.25);
      } else if (event.key === "0") {
        event.preventDefault();
        this.fit();
      } else if (event.key === "Home" && this.state.focus && this.nodeEls.has(this.state.focus)) {
        event.preventDefault();
        this.nodeEls.get(this.state.focus).focus();
      } else if (event.key === "Escape" && this.state.mode === "graph" && this.state.focus) {
        event.preventDefault();
        event.stopPropagation();
        this.centreOn("", { keepFocus: true });
      }
    });
  }

  setHover(id) {
    if (this.hover === id) return;
    this.hover = id;
    this.applyLit();
  }

  setCurrent(id) {
    if (this.current === id) return;
    this.nodeEls.get(this.current)?.setAttribute("tabindex", "-1");
    this.current = id;
    this.nodeEls.get(id)?.setAttribute("tabindex", "0");
  }

  // Keep a keyboard-focused card on screen.
  scrollIntoView(id) {
    const at = this.layout.get(id);
    if (!at || !this.view) return;
    const { x, y, k } = this.view;
    const sx = at.x * k + x;
    const sy = at.y * k + y;
    const margin = 60;
    const width = this.canvas.clientWidth;
    const height = this.canvas.clientHeight;
    if (sx > margin && sx < width - margin && sy > margin && sy < height - margin) return;
    this.setView({ x: x + (width / 2 - sx), y: y + (height / 2 - sy), k });
  }

  // Arrow keys: to the related card that lies most nearly in that direction;
  // failing that, to the nearest card in that direction at all.
  step(fromId, dx, dy) {
    const from = this.layout.get(fromId);
    const related = new Set();
    for (const edge of this.shownEdges || []) {
      if (edge.source === fromId) related.add(edge.target);
      if (edge.target === fromId) related.add(edge.source);
    }
    const score = (id) => {
      const at = this.layout.get(id);
      const vx = at.x - from.x;
      const vy = at.y - from.y;
      const along = vx * dx + vy * dy;
      if (along <= 1) return Infinity;
      const across = Math.abs(vx * dy - vy * dx);
      return along + across * 2;
    };
    const best = (ids) => ids.map((id) => [id, score(id)]).filter(([, s]) => s < Infinity).sort((a, b) => a[1] - b[1])[0]?.[0];
    const target = best([...related]) || best([...this.nodeEls.keys()].filter((id) => id !== fromId));
    if (target) this.nodeEls.get(target).focus();
  }

  // --- actions ---

  setMode(mode) {
    if (mode === this.state.mode || (mode === "tree" && !this.state.focus)) return;
    this.state.mode = mode;
    this.save();
    this.render();
    announce(`${mode[0].toUpperCase()}${mode.slice(1)} layout.`);
  }

  // Centre the tree on a card, or select it in the graph. "" = the whole world.
  centreOn(id, { keepFocus = false } = {}) {
    if (id === this.state.focus) return;
    const relit = this.relight(id);
    if (!relit) {
      this.state.focus = id;
      if (!id && this.state.mode === "tree") this.state.mode = "graph";
      if (id) this.current = id;
    }
    this.save();
    if (!relit) this.render();
    if (keepFocus && id) this.nodeEls.get(id)?.focus({ preventScroll: true });
    announce(id ? `${this.state.mode === "graph" ? "Selected" : "Centred on"} ${this.title(id)}.` : "Showing the whole world.");
  }

  // --- the graph's F6 options ---

  toggleIsolated() {
    this.state.showIsolated = !this.state.showIsolated;
    this.save();
    this.render();
    const n = this.stats.isolated.length;
    announce(this.state.showIsolated
      ? `Showing ${plural(n, "card")} with no relations${this.state.mode === "graph" ? ", in a tray under the graph" : ""}.`
      : `Hiding the ${plural(n, "card")} with no relations.`);
  }

  async toggleMentions() {
    this.state.mentions = !this.state.mentions;
    this.save();
    await this.load();
    announce(this.state.mentions
      ? `Mentions shown: ${plural(this.stats.mentionEdges.length, "mention link")}, as dashed arrows.`
      : "Mentions hidden.");
  }

  toggleSize() {
    this.state.sizeByDegree = !this.state.sizeByDegree;
    this.save();
    this.render();
    announce(this.state.sizeByDegree ? "Cards are sized by their connections." : "Cards are all one size.");
  }

  // Choose a group (its key, "" for all): fit the view to it and dim the rest.
  showGroup(key) {
    if (this.state.mode !== "graph") this.state.mode = "graph";
    this.state.group = key;
    this.save();
    this.render();
    const group = this.stats.groups.find((g) => g.key === key);
    if (group) this.fit(new Set(group.ids));
    else this.fit();
    announce(group ? `Showing a group of ${plural(group.ids.length, "card")}; the rest is dimmed.` : "Showing every group.");
    if (group) {
      const first = [...group.ids].sort((a, b) => (this.stats.degree.get(b)?.links || 0) - (this.stats.degree.get(a)?.links || 0))[0];
      this.current = first;
      this.nodeEls.get(first)?.focus({ preventScroll: true });
    }
  }

  // "Most connected": select the card in the graph.
  selectHub(id) {
    const relit = this.state.mode === "graph" && (id === this.state.focus ? Boolean(this.nodeEls.get(id)) && !this.canvas.hidden : this.relight(id));
    if (!relit) {
      this.state.mode = "graph";
      this.state.focus = id;
      this.current = id;
    }
    this.save();
    if (!relit) this.render();
    this.scrollIntoView(id);
    this.nodeEls.get(id)?.focus({ preventScroll: true });
    announce(`Selected ${this.title(id)}: ${this.degreeText(id)}.`);
  }

  groupItems() {
    const { groups, degree } = this.stats;
    const name = (group) => [...group.ids].sort((a, b) => (degree.get(b)?.links || 0) - (degree.get(a)?.links || 0))
      .slice(0, 3).map((id) => this.title(id)).join(", ");
    const listed = groups.slice(0, 30);
    return [
      { heading: "Groups of related cards" },
      { label: "All groups", checked: !this.state.group, onSelect: () => this.showGroup("") },
      ...listed.map((group) => ({
        label: `${group.ids.length} cards: ${name(group)}`, checked: this.state.group === group.key, onSelect: () => this.showGroup(group.key),
      })),
      ...(groups.length > listed.length ? [{ label: `and ${groups.length - listed.length} smaller groups (in the Outline)`, disabled: true }] : []),
    ];
  }

  hubItems() {
    const { store } = this.ctx;
    const hubs = this.hubs();
    if (!hubs.length) return [{ label: "No connections yet", disabled: true }];
    return [
      { heading: "Most connected" },
      ...hubs.map((id) => {
        const type = store.cardType(this.doc(id)?.type);
        const links = this.stats.degree.get(id).links;
        return { label: this.title(id), icon: h("span", { class: "tone-icon", style: toneStyle(type) }, typeIcon(type)),
          hint: String(links), hintLabel: this.degreeText(id), onSelect: () => this.selectHub(id) };
      }),
    ];
  }

  openCard(id, event = null) {
    // Ctrl-click keeps the usual meaning; otherwise open beside this view.
    this.ctx.open("card", id, { beside: true, focus: Boolean(event && event.type === "keydown") });
  }

  filterItems() {
    const { hiddenRelations, hiddenTypes, fields } = this.state;
    const toggle = (list, value) => (list.includes(value) ? list.filter((v) => v !== value) : [...list, value]);
    const used = new Set((this.data?.edges || []).map((e) => e.type));
    const relationItems = [...this.types.values()].filter((t) => used.has(t.id)).map((type) => ({
      label: type.label,
      checkbox: true,
      keepOpen: true,
      checked: !hiddenRelations.includes(type.id),
      onSelect: () => this.applyFilter("hiddenRelations", toggle(hiddenRelations, type.id), `${hiddenRelations.includes(type.id) ? "Showing" : "Hiding"} “${type.label}”.`),
    }));
    const typeItems = (this.ctx.store.world?.card_types || []).map((type) => ({
      label: type.name,
      icon: h("span", { class: "tone-icon", style: toneStyle(type) }, typeIcon(type)),
      checkbox: true,
      keepOpen: true,
      checked: !hiddenTypes.includes(type.id),
      onSelect: () => this.applyFilter("hiddenTypes", toggle(hiddenTypes, type.id), `${hiddenTypes.includes(type.id) ? "Showing" : "Hiding"} ${type.name} cards.`),
    }));
    return [
      { heading: "Relations" },
      ...(relationItems.length ? relationItems : [{ label: "None yet", disabled: true }]),
      { label: "Card-link properties", checkbox: true, checked: fields, hint: "dashed", keepOpen: true,
        onSelect: () => this.applyFilter("fields", !fields, fields ? "Hiding relations from card-link properties." : "Showing relations from card-link properties.") },
      { label: "Mentions", checkbox: true, checked: this.state.mentions, hint: "dashed arrows", keepOpen: true,
        onSelect: () => this.toggleMentions() },
      { separator: true },
      { heading: "Card types" },
      ...typeItems,
      ...this.scopeItems(),
      { separator: true },
      { heading: "View" },
      { label: "Size by connections", checkbox: true, checked: this.state.sizeByDegree, keepOpen: true, onSelect: () => this.toggleSize() },
      ...(this.filtersActive() ? [{ separator: true }, { label: "Show everything", icon: "x", onSelect: () => this.clearFilters() }] : []),
    ];
  }

  // "Cards from" (the whole world or a saved filter) and "Tags".
  scopeItems() {
    const { store } = this.ctx;
    const filters = [...store.documents.values()].filter((d) => d.kind === "filter")
      .sort((a, b) => a.title.localeCompare(b.title, undefined, { sensitivity: "base" }));
    const scope = this.state.scopeFilter;
    const setScope = (id, title) => () => this.applyFilter("scopeFilter", id, id ? `Showing the cards “${title}” matches.` : "Showing the whole world.");
    const tags = tagGroups(store).slice(0, 30);
    const chosen = new Set(this.state.tags.map(tagKey));
    const toggleTag = (tag) => () => {
      const key = tagKey(tag);
      const next = chosen.has(key) ? this.state.tags.filter((t) => tagKey(t) !== key) : [...this.state.tags, tag];
      this.applyFilter("tags", next, next.length ? `Showing cards tagged ${next.map((t) => `#${t}`).join(" or ")}.` : "Showing cards with any tags.");
    };
    return [
      { separator: true },
      { heading: "Cards from" },
      { label: "The whole world", checked: !scope, keepOpen: true, onSelect: setScope("", "") },
      ...filters.map((f) => ({ label: f.title, icon: "filter", checked: scope === f.id, keepOpen: true, onSelect: setScope(f.id, f.title) })),
      ...(scope && !filters.some((f) => f.id === scope) ? [{ label: "A saved filter that no longer exists", checked: true, keepOpen: true, onSelect: setScope("", "") }] : []),
      ...(tags.length ? [{ separator: true }, { heading: "Tags (any of)" }] : []),
      ...tags.map((g) => ({ label: `#${g.tag}`, checkbox: true, checked: chosen.has(g.key), keepOpen: true, hint: String(g.count),
        hintLabel: plural(g.count, "card"), onSelect: toggleTag(g.tag) })),
    ];
  }

  applyFilter(key, value, message) {
    this.state[key] = value;
    this.save();
    if (key === "scopeFilter") {
      this.load();  // the saved filter's cards come from the server
      announce(message);
      return;
    }
    this.render();
    announce(`${message} ${this.summary.textContent.split(" · Filtered")[0]}.`);
  }

  clearFilters() {
    const reload = Boolean(this.state.scopeFilter);
    this.state.hiddenRelations = [];
    this.state.hiddenTypes = [];
    this.state.fields = true;
    this.state.tags = [];
    this.state.scopeFilter = "";
    this.scopeIds = null;
    this.scopeMissing = false;
    this.save();
    if (reload) this.load();
    else this.render();
    announce("Filters cleared.");
  }

  // --- pane hooks ---

  focus() {
    // Asked before the first draw (a freshly opened pane): focus once there's something to focus.
    if (!this.data) {
      this.focusWhenReady = true;
      return;
    }
    const node = this.nodeEls.get(this.current);
    if (node && !this.canvas.hidden) node.focus();
    else this.modeButtons.find((b) => b.classList.contains("is-on"))?.focus();
  }

  destroy() {
    this.alive = false;
    this.stopJob();
    clearTimeout(this.loadTimer);
    clearTimeout(this.viewTimer);
    this.resizeObserver.disconnect();
    const { store } = this.ctx;
    store.removeEventListener("card", this.onData);
    store.removeEventListener("documents", this.onData);
    store.removeEventListener("world", this.onData);
    this.root.remove();
  }
}

// "Show relations" for a card: open its relations view beside it, or bring an
// already open one forward and centre it on the card.
export function showRelations(ctx, cardId) {
  const pane = ctx.open("relations", cardId, { beside: true, focus: true });
  pane?.view?.centreOn?.(cardId);
}

export const openWorldRelations = (ctx) => {
  const active = ctx.workspace.activeKey();
  ctx.open("relations", WORLD, { beside: Boolean(active) && !active.startsWith("newtab:"), focus: true });
};

// The live view. Not listed itself: the "Relation trees" quick-create menu
// (kinds/tree.js) offers it next to "New relation tree…".
registerKind("relations", {
  label: "Relations",
  singular: "Relations",
  icon: "tree",
  listed: false,
  documents: false,
  fullBleed: true,
  exists: (id, store) => id === WORLD || Boolean(store.getDoc("card", id)),
  title: (id, store, state) => {
    const focus = state ? state.focus : id === WORLD ? "" : id;
    const title = focus && store.getDoc("card", focus)?.title;
    return title ? `Relations · ${title}` : "Relations";
  },
  mount: (container, id, ctx) => new RelationsView(container, id, ctx),
});
