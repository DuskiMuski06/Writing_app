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
//   Family   (§24) centred on one card: its ancestors in rows above, its siblings
//            and partners beside it, its descendants in rows below, from the
//            relations picked as parent and as partner (familylayout.js). Only
//            those lines show, and sibling brackets. The Outline then lists the
//            same generations as nested lists (`outlineOf`).
//   Hierarchy (§24) an org chart from one one-way relation ("member of": a group
//            above its members): the centre card's chain of containers upward,
//            and everything inside it below, top down (hierarchylayout.js).
//            Branches fold, with a count of what they hold; a Faction's Leader
//            shows on its card. The Outline lists the same tree.
//
// Graph and Outline also show (F6): how connected each card is (node size grows
// with its connections, "Most connected"), the cards with no relations (a tray at
// the edge of the graph), the separate groups of related cards, and a layer of
// mentions (cards naming each other in their text or tags, app/mentions.py), drawn
// as dashed arrows. What's shown can be narrowed to card types, tags or the cards
// a saved filter matches. Everything the graph shows can be reached in the Outline.
// A drawing that could freeze the tab (more than DRAW_ITEMS elements: cards and
// lines) asks first, and "Show anyway" approves only the size it showed. A big
// layout runs in a worker (workers/graphlayout.js; in slices on the page where
// there's no worker), so it never freezes the tab; selecting a card only
// re-lights it.
//
// What's in the page: the cards are buttons, as they always were, but in a big
// drawing only the ones in view (and a margin) exist; the rest are put in as the
// view reaches them (mountNodes). The lines are painted on one canvas the size of
// the view (paintEdges), from a list that holds each line's path exactly as its
// SVG element used to (edgeItems); a label is an element only while it shows.
//
// Two ways in. The live view ("Show relations") keeps its settings (layout, centre
// card, depth, filters, zoom) in its tab's `tab.state`, saved with the workspace.
// A saved relation tree (kinds/tree.js) is the same view whose settings live in a
// named document on the server. The view doesn't care which: it gets a `source`
// with the starting settings and a `save(snapshot)` to call when they change.
// Dragging cards around only lasts until the layout is redrawn; keeping
// positions is the canvas's job.
import { api, readsWith, urls } from "../api.js";
import { familyLayout, familyLineIds, familyPath } from "../familylayout.js";
import { hierarchyLayout } from "../hierarchylayout.js";
import { forceLayout, forceSteps } from "../graphlayout.js";
import { SpatialGrid } from "../spatialgrid.js";
import { WorkerPool } from "../workerpool.js";
import { announce, h, icon, iconButton, svg, toneStyle, typeIcon, uid } from "../dom.js";
import { closeMenu, isMenuOpenFor, openMenu } from "../menu.js";
import { tagGroups, tagKey } from "../tags.js";
import { getKind, registerKind } from "./index.js";

const WORLD = "world";       // tab id of the whole-world view
const COL_W = 250;           // tree: distance between columns
const ROW_H = 64;            // tree: distance between rows
const MIN_ZOOM = 0.2;
const MAX_ZOOM = 2.5;
const TREE_MIN_FIT = 0.75;   // a tree is never fitted smaller than this: labels stay readable
const FAN = 32;              // px between relations that join the same two cards
const DRAG_SLOP = 4;         // px a press may move and still count as a click
const MOST_CONNECTED = 10;   // cards in the "Most connected" list
const TRAY_CELL = { w: 230, h: 52 };  // the isolated-cards tray's grid
const TRAY_GAP = 120;        // between the graph and the tray
const OUTLINE_FIRST = 50;    // rows of a long Outline list before "Show all"
const SLICE_MS = 12;         // a sliced layout works this long, then lets the browser draw
const CULL_FROM = 200;       // a drawing of more cards than this keeps only those in view in the page
const MOUNT_MARGIN = 300;    // px around the view where cards are still in the page
const DENSE_FROM = 200;      // more cards than this in view: no blur behind each (the glass styles)
const NODE_CELL = 256;       // grid cells (stage px) for finding the cards in view
const EDGE_CELL = 1024;      // and the lines: they're long, so their cells are bigger
// A drawing of more elements than this asks first (see render and drawSize). The
// browser's time to build, style and paint a drawing grows with its elements:
// each card is 5 (7 when hidden from readers), each line 3, or 4 with an
// arrowhead. On the synthetic world (headless Edge, the slower runs) it took
// 0.055–0.067 ms an element, from 8,000 elements (0.5 s) to 140,000 (7.3 s);
// 32,000–38,000 took 1.1–2.0 s. At the worst rate, 25,000 elements is about
// 1.7 s, leaving room for a small layout in the same frame.
const DRAW_ITEMS = 25000;
// A force layout of more cards than this runs off the page's thread (layOut), so
// the layout itself never freezes the tab; a smaller one runs at once. At once,
// on the synthetic world's densest lines: 100 cards 0.12 s, 200 0.5 s, 350 1.25 s.
const SLICE_FROM = 100;
const MODES = ["tree", "graph", "outline", "family", "hierarchy"];
const CENTRED = ["tree", "family", "hierarchy"];   // layouts drawn around a centre card: they need one
const PLANNED = ["family", "hierarchy"];  // layouts with their own shape of lines (no labels, one size of card)
const GENERATIONS = [1, 2, 3, 4, 5, 6];
const PARTNER_TYPE = { id: "partner-of", label: "partner of", inverse: "", symmetric: true };
// The canvas's keys, as its description says them.
const HELP = {
  default: "Arrow keys move between related cards. Enter opens the card, Space centres on it. Plus and minus zoom, 0 fits everything in view.",
  family: "Up moves to a parent, Down to a child, Left and Right along the row. Enter opens the card, Space centres on it. Plus and minus zoom, 0 fits everything in view.",
  hierarchy: "Up moves to the card above, Down to one below, Left and Right along the row. Space folds or unfolds a branch; Right unfolds a folded one, Left folds an open one. "
    + "Shift and Space centres on the card, Enter opens it. Plus and minus zoom, 0 fits everything in view.",
};
const offerKey = (worldId) => `worldbuilder:partner-offer-dismissed:${worldId}`;

// One pool for every relations view: a layout at a time per view, two at most.
let layoutPool = null;
const layoutWorkers = () => (layoutPool ??= new WorkerPool(new URL("../workers/graphlayout.js", import.meta.url), { size: 2, name: "graph-layout" }));

export { svg };  // the canvas imports it from here
export { forceLayout, forceSteps };  // the layout itself lives in graphlayout.js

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
    mode: MODES.includes(saved.mode) ? saved.mode : focus ? "tree" : "graph",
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
    // The family layout (§24): which relations read as parent and partner ("" =
    // parent-of and partner-of, or the types named so), and how many generations.
    familyParent: typeof saved.familyParent === "string" ? saved.familyParent : "",
    familyPartner: typeof saved.familyPartner === "string" ? saved.familyPartner : "",
    familyUp: GENERATIONS.includes(saved.familyUp) ? saved.familyUp : 2,
    familyDown: GENERATIONS.includes(saved.familyDown) ? saved.familyDown : 2,
    outlineOf: ["family", "hierarchy"].includes(saved.outlineOf) ? saved.outlineOf : "",
    // The hierarchy layout (§24): the relation read as "inside" ("" = member-of,
    // or the type named so), read the other way round, and the folded branches.
    hierarchyRelation: typeof saved.hierarchyRelation === "string" ? saved.hierarchyRelation : "",
    hierarchyFlip: saved.hierarchyFlip === true,
    hierarchyCollapsed: Array.isArray(saved.hierarchyCollapsed) ? saved.hierarchyCollapsed.filter((id) => typeof id === "string") : [],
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
      familyParent: data.family_parent, familyPartner: data.family_partner, familyUp: data.family_up, familyDown: data.family_down,
      outlineOf: data.outline_of,
      hierarchyRelation: data.hierarchy_relation, hierarchyFlip: data.hierarchy_flip, hierarchyCollapsed: data.hierarchy_collapsed,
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
    family_parent: snapshot.familyParent,
    family_partner: snapshot.familyPartner,
    family_up: snapshot.familyUp,
    family_down: snapshot.familyDown,
    outline_of: snapshot.outlineOf,
    hierarchy_relation: snapshot.hierarchyRelation,
    hierarchy_flip: snapshot.hierarchyFlip,
    hierarchy_collapsed: snapshot.hierarchyCollapsed,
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

// Where a line from a box's centre towards (dx, dy) leaves the box.
export function boxExit(center, half, dx, dy) {
  const scale = Math.min(dx ? half.w / Math.abs(dx) : Infinity, dy ? half.h / Math.abs(dy) : Infinity);
  return { x: center.x + dx * scale, y: center.y + dy * scale };
}

// The lines' dashes (plain, a card-link property, a mention) and how long each
// pattern is before it repeats.
const DASHES = [[], [5, 4], [12, 6]];
const DASH_PERIOD = [0, 9, 18];

// The part of a segment [x1, y1, x2, y2] inside a box, or null when none is
// (Liang–Barsky). With `period`, the cut near the start is moved back to a whole
// number of periods from the segment's start, so a dash pattern begun at the cut
// lines up with one begun at the start.
export function clipSegment([x1, y1, x2, y2], left, top, right, bottom, period = 0) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  let t0 = 0;
  let t1 = 1;
  for (const [p, q] of [[-dx, x1 - left], [dx, right - x1], [-dy, y1 - top], [dy, bottom - y1]]) {
    if (p === 0) {
      if (q < 0) return null;
    } else {
      const r = q / p;
      if (p < 0) {
        if (r > t1) return null;
        if (r > t0) t0 = r;
      } else {
        if (r < t0) return null;
        if (r < t1) t1 = r;
      }
    }
  }
  if (period && t0 > 0) {
    const length = Math.hypot(dx, dy);
    t0 = (Math.floor((t0 * length) / period) * period) / length;
  }
  return [x1 + dx * t0, y1 + dy * t0, x1 + dx * t1, y1 + dy * t1];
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
    this.nodeEls = new Map();     // the cards in the page now: id -> its button
    this.drawnIds = [];           // every card of the drawing, in the page or not
    this.drawnSet = new Set();
    this.boxes = new Map();       // id -> { w, h }: a card's measured size (unscaled), once it's been in the page
    this.nodeScale = new Map();   // id -> how much bigger it's drawn for its connections (absent: 1)
    this.edgeItems = null;        // the lines: [{ edge, d, arrow, mid, lit, dimmed, … }]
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
    // A saved tree shown in a card's block (spec 13): only looked at; a press on a
    // card pans instead of moving it, and `source.save` keeps only where it was left.
    this.embed = Boolean(source.embed);
    this.api = source.signal ? readsWith(source.signal) : api;  // an embed's reads stop when it's taken down
    this.state = settings(source.state);
    this.view = viewOf(source.state);

    this.build(container);
    this.onData = () => this.scheduleLoad();
    ctx.store.addEventListener("card", this.onData);
    ctx.store.addEventListener("documents", this.onData);
    ctx.store.addEventListener("world", this.onData);
    this.resizeObserver = new ResizeObserver(() => {
      if (!this.canvas.hidden) {
        if (this.edgesStale) {
          this.drawEdges();
          this.applyLit();
          this.applyGroup();
        }
        this.mountNodes();  // a bigger view shows more cards
        this.paintSoon();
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
    this.modeButtons = [modeButton("tree", "Tree", "tree"), modeButton("graph", "Graph", "globe"), modeButton("family", "Family", "users"),
      modeButton("hierarchy", "Hierarchy", "crown"), modeButton("outline", "Outline", "file")];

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
    this.buildFamilyTools();
    this.buildHierarchyTools();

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
      this.centre, this.depth, this.familyTools, this.hierarchyTools, this.filterButton, saveAs, this.extras,
      h("span", { class: "rel-spacer" }),
      this.zoomTools);
    this.summary = h("p", { class: "rel-summary" });

    // The lines: one canvas the size of the view, under the stage (which pans and zooms).
    this.lines = h("canvas", { class: "rel-lines", "aria-hidden": "true" });
    this.inkProbe = h("span", { hidden: true });  // resolves the lines' colours from the theme
    this.labelLayer = h("div", { class: "rel-labels", "aria-hidden": "true" });
    this.nodeLayer = h("div", { class: "rel-nodes" });
    this.stage = h("div", { class: "rel-stage" }, this.labelLayer, this.nodeLayer);
    const helpId = `${this.uid}-help`;
    this.canvas = h("div", { class: "rel-canvas", role: "group", "aria-label": "Relations", "aria-describedby": helpId },
      this.lines, this.inkProbe, this.stage,
      this.help = h("p", { class: "visually-hidden", id: helpId }, HELP.default));
    this.message = h("div", { class: "rel-message", hidden: true });
    this.outline = h("div", { class: "rel-outline", hidden: true });

    this.root = h("div", { class: `rel-view${this.embed ? " is-embed" : ""}` }, this.toolbar, this.summary, this.canvas, this.outline, this.message);
    container.append(this.root);
    this.bindCanvas();
  }

  // The family layout's own controls: which relations read as parent and as
  // partner, generations up and down, and (in a world with no "partner of" type)
  // an offer to add one.
  buildFamilyTools() {
    const picker = (label, key, title) => {
      const select = h("select", { class: "link-input rel-pick-select", "aria-label": title });
      select.addEventListener("change", () => this.setFamily(key, select.value));
      return [h("label", { class: "rel-pick" }, h("span", { class: "rel-pick-label", "aria-hidden": "true" }, label), select), select];
    };
    const [parentPick, parentSelect] = picker("Parent", "familyParent", "Relation read as parent");
    const [partnerPick, partnerSelect] = picker("Partner", "familyPartner", "Relation read as partner");
    this.parentSelect = parentSelect;
    this.partnerSelect = partnerSelect;
    const count = (key, word, title) => {
      const select = h("select", { class: "link-input rel-depth", "aria-label": title },
        GENERATIONS.map((n) => h("option", { value: String(n) }, `${n} ${word}`)));
      select.addEventListener("change", () => this.setFamily(key, Number(select.value)));
      return select;
    };
    this.upSelect = count("familyUp", "up", "Generations up");
    this.downSelect = count("familyDown", "down", "Generations down");
    this.offerButton = h("button", { type: "button", class: "button ghost small rel-offer" }, icon("plus", "icon small"), "Add a “partner of” relation type");
    this.offerButton.addEventListener("click", () => this.addPartnerType());
    const dismiss = iconButton("x", "Don't offer the “partner of” relation type again", { class: "icon-button small rel-offer-dismiss" });
    dismiss.addEventListener("click", () => {
      localStorage.setItem(offerKey(this.ctx.store.worldId), "1");
      const hadFocus = this.offer.contains(document.activeElement);
      this.renderToolbar();
      if (hadFocus) this.partnerSelect.focus();
      announce("The offer is gone. Relation types can still be added on the Relation types page.");
    });
    this.offer = h("span", { class: "rel-offer-group", role: "group", "aria-label": "Partner relation type" }, this.offerButton, dismiss);
    this.familyTools = h("div", { class: "rel-family-tools", role: "group", "aria-label": "Family layout" },
      parentPick, partnerPick, this.upSelect, this.downSelect, this.offer);
  }

  // The relations the family layout reads, as type ids: the ones picked, or else
  // parent-of and partner-of (or a type named "parent of" / "partner of").
  familyTypes() {
    const types = [...this.types.values()];
    const resolve = (picked, id, label) => picked
      || (types.find((t) => t.id === id) || types.find((t) => t.label.toLowerCase() === label))?.id || id;
    return {
      parent: resolve(this.state.familyParent, "parent-of", "parent of"),
      partner: resolve(this.state.familyPartner, "partner-of", "partner of"),
    };
  }

  setFamily(key, value) {
    this.state[key] = value;
    this.save();
    this.render();
    const said = {
      familyParent: () => `Parents read from “${this.typeOf({ type: value }).label}”.`,
      familyPartner: () => `Partners read from “${this.typeOf({ type: value }).label}”.`,
      familyUp: () => `${plural(value, "generation")} up.`,
      familyDown: () => `${plural(value, "generation")} down.`,
    }[key]();
    announce(`${said} ${this.summary.textContent}`);
  }

  // The family layout's offer: add "partner of" to this world's relation types.
  // One click, with Undo (which puts the list back as it was).
  async addPartnerType() {
    const { store } = this.ctx;
    const url = `${urls.world(store.worldId)}/relation-types`;
    const before = (store.world?.relation_types || []).map((t) => ({ ...t }));
    try {
      await this.api.put(url, [...before, { label: PARTNER_TYPE.label, inverse: "", symmetric: true }]);
      await store.refreshWorld();
    } catch (error) {
      this.ctx.notify(`Couldn't add the relation type. ${error.message}`);
      return;
    }
    const hadFocus = this.offer.contains(document.activeElement);
    this.load();
    if (hadFocus) this.partnerSelect.focus();
    this.ctx.notify("Added the “partner of” relation type.", {
      action: "Undo",
      run: async () => {
        try {
          await this.api.put(url, before);
          await store.refreshWorld();
          this.load();
        } catch (error) {
          this.ctx.notify(`Couldn't undo. ${error.message}`);
        }
      },
    });
  }

  // The hierarchy layout's controls: the relation it's built from, which way it
  // reads, and folding every branch or none.
  buildHierarchyTools() {
    this.hierarchySelect = h("select", { class: "link-input rel-pick-select", "aria-label": "Relation the hierarchy is built from" });
    this.hierarchySelect.addEventListener("change", () => this.setHierarchy("hierarchyRelation", this.hierarchySelect.value));
    const pick = h("label", { class: "rel-pick" }, h("span", { class: "rel-pick-label", "aria-hidden": "true" }, "Built from"), this.hierarchySelect);
    this.flipButton = h("button", { type: "button", class: "button ghost small rel-flip", "aria-pressed": "false" }, icon("sort", "icon small"), "Flip");
    this.flipButton.addEventListener("click", () => this.setHierarchy("hierarchyFlip", !this.state.hierarchyFlip));
    this.foldAllButton = h("button", { type: "button", class: "button ghost small rel-fold-all" }, "Fold all");
    this.foldAllButton.addEventListener("click", () => this.foldAll(true));
    this.unfoldAllButton = h("button", { type: "button", class: "button ghost small rel-fold-all" }, "Unfold all");
    this.unfoldAllButton.addEventListener("click", () => this.foldAll(false));
    this.hierarchyTools = h("div", { class: "rel-hierarchy-tools", role: "group", "aria-label": "Hierarchy layout" },
      pick, this.flipButton, this.foldAllButton, this.unfoldAllButton);
  }

  // The relation the hierarchy reads, as a type id: the one picked, or else
  // member-of (or a type named "member of").
  hierarchyType() {
    const picked = this.state.hierarchyRelation;
    if (picked) return picked;
    const types = [...this.types.values()];
    return (types.find((t) => t.id === "member-of") || types.find((t) => t.label.toLowerCase() === "member of"))?.id || "member-of";
  }

  // How the hierarchy reads, in words: "groups above their members".
  hierarchyReading() {
    const type = this.typeOf({ type: this.hierarchyType() });
    const down = type.inverse || `${type.label} (reversed)`;
    return this.state.hierarchyFlip ? `“${type.label}” points down` : `“${down}” points down`;
  }

  setHierarchy(key, value) {
    this.state[key] = value;
    if (key !== "hierarchyCollapsed") this.state.hierarchyCollapsed = [];  // folds belong to the tree they were made in
    this.save();
    this.render();
    announce(`${key === "hierarchyFlip" ? (value ? "Flipped" : "Turned back") : "Built"}: ${this.hierarchyReading()}. ${this.summary.textContent}`);
  }

  // Fold or unfold a branch, keeping the card where it is on screen.
  toggleFold(id, fold = !this.state.hierarchyCollapsed.includes(id)) {
    if (!this.hierarchy || !this.hierarchy.countBelow(id)) return false;
    const folded = this.state.hierarchyCollapsed.includes(id);
    if (fold === folded) return false;
    const before = this.layout.get(id);
    this.state.hierarchyCollapsed = fold ? [...this.state.hierarchyCollapsed, id] : this.state.hierarchyCollapsed.filter((other) => other !== id);
    this.save();
    this.render();
    const after = this.layout.get(id);
    if (before && after && this.view) this.setView({ ...this.view, x: this.view.x - (after.x - before.x) * this.view.k, y: this.view.y - (after.y - before.y) * this.view.k });
    if (this.drawnSet.has(id)) this.nodeFor(id)?.focus({ preventScroll: true });
    const n = this.hierarchy.countBelow(id);
    announce(`${this.title(id)} ${fold ? "folded" : "unfolded"}: ${plural(n, "card")} below${fold ? " hidden" : ""}.`);
    return true;
  }

  // Fold every branch under the centre card that holds anything, or none.
  foldAll(fold) {
    if (!this.hierarchy) return;
    const below = [];
    const walk = (node) => {
      for (const kid of node.children) {
        if (kid.count) below.push(kid.id);
        walk(kid);
      }
    };
    // The whole tree, folds aside: lay it out once open.
    const open = hierarchyLayout({ ...this.hierarchyArgs(this.state.focus, this.visibleEdges()), collapsed: new Set() });
    walk(open.outline.tree);
    this.state.hierarchyCollapsed = fold ? below : [];
    this.save();
    this.render();
    announce(fold ? `Folded ${below.length} ${below.length === 1 ? "branch" : "branches"}.` : "Every branch unfolded.");
  }

  suggestedName() {
    const focus = this.state.focus && this.doc(this.state.focus)?.title;
    if (focus && this.state.mode === "family") return `${focus} family`;
    if (focus && this.state.mode === "hierarchy") return `${focus} hierarchy`;
    return focus ? `${focus} relations` : `${this.ctx.store.world?.name || "World"} relations`;
  }

  // --- data ---

  async load() {
    clearTimeout(this.loadTimer);
    const world = urls.world(this.ctx.store.worldId);
    const { mentions, scopeFilter } = this.state;
    // The family layout orders siblings by their World dates, which come along.
    const query = [mentions ? "mentions=1" : "", this.wantsDates() ? "dates=1" : ""].filter(Boolean).join("&");
    try {
      // The mentions layer and a saved filter's cards come with the relations.
      const [data, scope] = await Promise.all([
        this.api.get(`${world}/relations${query ? `?${query}` : ""}`),
        // A saved filter the store no longer lists is gone: not asked for, flagged.
        scopeFilter && this.ctx.store.getDoc("filter", scopeFilter)
          ? this.api.get(`${world}/documents/${encodeURIComponent(scopeFilter)}/results`).catch((error) => {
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
    if (this.wantsDates() && this.data && !this.data.dates) this.load();
    else this.render();
  }

  // The family layout (or its Outline) needs the cards' World dates.
  wantsDates() {
    return this.state.mode === "family" || (this.state.mode === "outline" && this.state.outlineOf === "family");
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
    if (!this.state.focus && CENTRED.includes(this.state.mode)) this.state.mode = "graph";

    const edges = this.visibleEdges();
    const { mode, focus, depth } = this.state;
    this.root.classList.toggle("is-graph", mode === "graph");
    this.root.classList.toggle("is-tree", mode === "tree");
    this.root.classList.toggle("is-family", mode === "family");
    this.root.classList.toggle("is-hierarchy", mode === "hierarchy");

    let ids;
    let shownEdges = edges;
    let mentionEdges = [];
    this.whole = !(focus && mode !== "graph");  // the whole world (graph, or outline with no centre)
    // The family layout, drawn or listed in the Outline.
    this.family = focus && (mode === "family" || (mode === "outline" && this.state.outlineOf === "family")) ? this.familyOf(focus, edges) : null;
    if (mode === "family") {
      ids = this.family.ids;
      const drawn = new Set(ids);
      const { parent, partner } = this.familyTypes();
      const kinds = new Set([parent, partner, "sibling-of"]);
      shownEdges = edges.filter((e) => kinds.has(e.type) && drawn.has(e.source) && drawn.has(e.target));
      this.layout = this.family.positions;
    }
    // The hierarchy layout, drawn or listed in the Outline.
    this.hierarchy = focus && (mode === "hierarchy" || (mode === "outline" && this.state.outlineOf === "hierarchy")) ? this.hierarchyOf(focus, edges) : null;
    if (mode === "hierarchy") {
      ids = this.hierarchy.ids;
      const drawn = new Set(ids);
      const type = this.hierarchyType();
      shownEdges = edges.filter((e) => e.type === type && drawn.has(e.source) && drawn.has(e.target));
      this.layout = this.hierarchy.positions;
    } else if (mode === "family") {
      // (laid out above)
    } else if (!this.whole) {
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
    if (focus && ids.length === 1 && mode === "family") {
      const { parent, partner } = this.familyTypes();
      this.showMessage(`${this.title(focus)} has no “${this.typeOf({ type: parent }).label}”, “${this.typeOf({ type: partner }).label}” or sibling relations`
        + `${this.filtersActive() ? " with these filters" : " yet"}. The relations read as parent and partner can be changed in the toolbar.`, { clear: this.filtersActive() });
      return;
    }
    if (focus && ids.length === 1 && mode === "hierarchy") {
      this.showMessage(`${this.title(focus)} has no “${this.typeOf({ type: this.hierarchyType() }).label}” relations`
        + `${this.filtersActive() ? " with these filters" : " yet"}. The relation the hierarchy is built from can be changed in the toolbar.`, { clear: this.filtersActive() });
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

    const layoutKey = JSON.stringify([mode, mode === "graph" ? "" : focus, ...(mode === "family" ? [this.familyTypes(), this.state.familyUp, this.state.familyDown] : []),
      ...(mode === "hierarchy" ? [this.hierarchyType(), this.state.hierarchyFlip] : []),  // (not the folds: folding keeps the view)
      depth, this.state.hiddenRelations, this.state.hiddenTypes, this.state.fields,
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
          this.layOut(ids, shownEdges, widthOf, positionsKey);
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

  // The family layout around a card, from the relations in view. Cards' widths
  // are the estimate (never the measured size), so the same cards always land in
  // the same places.
  familyOf(focus, edges) {
    const { parent, partner } = this.familyTypes();
    const dates = this.data?.dates || {};
    return familyLayout({
      focus, edges, parentType: parent, partnerType: partner, siblingType: "sibling-of",
      up: this.state.familyUp, down: this.state.familyDown,
      titleOf: (id) => this.title(id), dateOf: (id) => dates[id],
      widthOf: (id) => Math.min(210, 46 + Math.min(this.title(id).length, 26) * 7.4),
    });
  }

  // The family or hierarchy layout being drawn, if one is: its lines have their
  // own shape (familyPath) and no labels.
  planned() {
    if (this.state.mode === "family") return this.family;
    if (this.state.mode === "hierarchy") return this.hierarchy;
    return null;
  }

  // The hierarchy layout around a card, from the relations in view (widths are
  // the estimate, as in the family layout).
  hierarchyArgs(focus, edges) {
    const type = this.hierarchyType();
    const reverse = this.state.hierarchyFlip;
    // A card that holds others has a badge too.
    const holders = new Set(edges.filter((e) => e.type === type).map((e) => (reverse ? e.source : e.target)));
    const text = (id) => Math.max(Math.min(this.title(id).length, 26) * 7.4, this.leaderOf(id) ? Math.min(this.leaderOf(id).length + 8, 30) * 6.4 : 0);
    return {
      focus, edges, type, reverse,
      collapsed: new Set(this.state.hierarchyCollapsed),
      titleOf: (id) => this.title(id),
      widthOf: (id) => Math.min(210, 46 + text(id)) + (holders.has(id) ? 44 : 0),
    };
  }

  hierarchyOf(focus, edges) {
    this.leaders = this.leadersFrom(this.data?.edges || []);
    return hierarchyLayout(this.hierarchyArgs(focus, edges));
  }

  // Each card's Leader (a card-reference property keyed "leader", as a
  // Faction's is): its title, shown on the card in the hierarchy.
  leadersFrom(edges) {
    const leaders = new Map();
    for (const edge of edges) {
      if (edge.origin !== "field" || edge.field !== "leader") continue;
      const other = edge.owner === edge.source ? edge.target : edge.source;
      if (!leaders.has(edge.owner) && this.doc(other)) leaders.set(edge.owner, other);
    }
    return leaders;
  }

  leaderOf(id) {
    const leader = this.leaders?.get(id);
    return leader ? this.title(leader) : "";
  }

  // How big a drawing is: the elements drawNodes and drawEdges make for these
  // cards and lines (a card 5, or 7 hidden from readers; a line 3, or 4 with an
  // arrowhead), the measure the browser's time follows; and the cards and lines,
  // to say it in words.
  drawSize(ids, edges) {
    const drawn = new Set(ids);
    let items = 0;
    for (const id of ids) items += this.doc(id)?.visible === false ? 7 : 5;
    const plan = this.planned();
    if (plan) return { items: items + plan.lines.length * 3, cards: ids.length, lines: plan.lines.length };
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

  // Lay a big graph out without freezing the tab: in a worker, which runs the
  // same steps as forceLayout, so the same result. Progress shows in place of
  // the graph, with Cancel (the worker is stopped). Where a worker can't be
  // started, the layout runs on the page a slice at a time instead (layOutInSlices).
  layOut(ids, edges, widthOf, key) {
    this.canvas.hidden = true;
    this.outline.hidden = true;
    this.zoomTools.hidden = true;
    this.limitShown = null;
    // The widths as they are now: a card renamed meanwhile can't change them halfway.
    const widths = ids.map((id) => widthOf(id));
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

    const job = { stop: null };
    const progress = (value) => {
      if (this.job !== job) return;
      const done = Math.floor(value * 100);
      bar.style.width = `${done}%`;
      meter.setAttribute("aria-valuenow", String(done));
      percent.textContent = `${done}%`;
    };
    const finish = (positions) => {
      if (this.job !== job || !this.alive) return;
      this.job = null;
      this.positions = positions;
      this.positionsKey = key;
      const focusHere = this.message.contains(document.activeElement);
      this.render();
      if (focusHere) this.focus();
      announce(`Laid out ${ids.length.toLocaleString()} cards.`);
    };
    this.job = job;
    const onPage = () => this.layOutInSlices(job, ids, edges, widths, progress, finish);
    let pool = null;
    try {
      pool = typeof Worker === "function" ? layoutWorkers() : null;
    } catch {
      pool = null;
    }
    if (!pool) {
      onPage();
      return;
    }
    const abort = new AbortController();
    job.stop = () => abort.abort();
    pool.run({
      ids, widths,
      pairs: edges.map((edge) => [edge.source, edge.target]),
      previous: ids.filter((id) => this.positions.has(id)).map((id) => [id, this.positions.get(id).x, this.positions.get(id).y]),
    }, { onProgress: progress, signal: abort.signal })
      .then((placed) => finish(new Map(ids.map((id, index) => [id, { x: placed[index][0], y: placed[index][1] }]))))
      .catch((error) => {
        // Stopped on purpose, or the worker couldn't run (its script didn't load):
        // then the page does the work itself.
        if (this.job !== job || error.name === "AbortError" || !this.alive) return;
        onPage();
      });
  }

  // The same layout on the page, a slice at a time. Each slice works about
  // SLICE_MS and is its own task, so the browser can draw a frame and take input
  // between slices. (Waiting for animation frames instead starves the work when
  // nothing on screen changes: browsers then run them rarely.)
  layOutInSlices(job, ids, edges, widths, progress, finish) {
    const width = new Map(ids.map((id, index) => [id, widths[index]]));
    const steps = forceSteps(ids, edges, this.positions, (id) => width.get(id));
    const channel = new MessageChannel();
    const tick = () => {
      if (this.job !== job || !this.alive) return;
      const until = performance.now() + SLICE_MS;
      let step;
      do step = steps.next(); while (!step.done && performance.now() < until);
      if (step.done) {
        job.stop();
        finish(step.value);
        return;
      }
      progress(step.value);
      channel.port2.postMessage(null);
    };
    job.stop = () => {
      channel.port1.onmessage = null;
      channel.port1.close();
    };
    channel.port1.onmessage = tick;
    channel.port2.postMessage(null);
  }

  stopJob() {
    if (!this.job) return;
    const job = this.job;
    this.job = null;
    job.stop?.();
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
    for (const button of this.modeButtons.filter((b) => CENTRED.includes(b.dataset.mode))) {
      button.disabled = !focus;
      button.title = focus ? "" : `Select a card first, then switch to ${button.textContent}`;
    }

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
    this.depth.hidden = !focus || mode === "graph" || PLANNED.includes(mode);
    this.renderFamilyTools();
    this.renderHierarchyTools();
    const help = HELP[mode] || HELP.default;
    if (this.help.textContent !== help) this.help.textContent = help;
    this.filterButton.classList.toggle("has-filter", this.filtersActive());
    this.filterButton.setAttribute("aria-label", this.filtersActive() ? "Filter relations (filters on)" : "Filter relations");
  }

  renderFamilyTools() {
    const on = this.state.mode === "family" && Boolean(this.state.focus);
    this.familyTools.hidden = !on;
    if (!on) return;
    const types = [...this.types.values()];
    const { parent, partner } = this.familyTypes();
    const fill = (select, list, value) => {
      const options = list.map((t) => h("option", { value: t.id }, t.label));
      if (!list.some((t) => t.id === value)) options.unshift(h("option", { value }, `${this.typeOf({ type: value }).label} (not in this world)`));
      select.replaceChildren(...options);
      select.value = value;
    };
    // Parents read one way; partners both ways.
    fill(this.parentSelect, types.filter((t) => !t.symmetric), parent);
    fill(this.partnerSelect, types.filter((t) => t.symmetric), partner);
    this.upSelect.value = String(this.state.familyUp);
    this.downSelect.value = String(this.state.familyDown);
    // Offered when the partner relation isn't one of the world's types (it may
    // still be in use as a one-off relation, left from a type that was removed).
    const missing = !types.some((t) => t.id === partner && t.registered !== false) && !this.state.familyPartner;
    this.offer.hidden = !missing || this.embed || localStorage.getItem(offerKey(this.ctx.store.worldId)) === "1";
  }

  renderHierarchyTools() {
    const on = this.state.mode === "hierarchy" && Boolean(this.state.focus);
    this.hierarchyTools.hidden = !on;
    if (!on) return;
    // Built from a one-way relation: a two-way one has no up or down.
    const types = [...this.types.values()].filter((t) => !t.symmetric);
    const value = this.hierarchyType();
    const options = types.map((t) => h("option", { value: t.id }, t.label));
    if (!types.some((t) => t.id === value)) options.unshift(h("option", { value }, `${this.typeOf({ type: value }).label} (not in this world)`));
    this.hierarchySelect.replaceChildren(...options);
    this.hierarchySelect.value = value;
    this.flipButton.setAttribute("aria-pressed", String(this.state.hierarchyFlip));
    this.flipButton.classList.toggle("is-on", this.state.hierarchyFlip);
    this.flipButton.title = `Read the other way round. Now: ${this.hierarchyReading()}.`;
    this.unfoldAllButton.disabled = !this.state.hierarchyCollapsed.length;
  }

  renderSummary(ids, edges) {
    const { mode, focus, depth } = this.state;
    const parts = [];
    if (mode === "family" && this.family) {
      const { up, down, lines } = this.family;
      const extra = lines.filter((l) => l.kind === "extra").length;
      parts.push(`${plural(ids.length - 1, "card")} around the centre card, ${plural(up, "generation")} up and ${down} down`);
      parts.push(plural(edges.length, "family relation"));
      if (extra) parts.push(`${extra} dashed: ${extra === 1 ? "a card" : "cards"} reached more than one way`);
      const children = [parts.join(" · ")];
      if (this.filtersActive()) {
        const clear = h("button", { type: "button", class: "link-button" }, "Clear");
        clear.addEventListener("click", () => this.clearFilters());
        children.push(" · Filtered · ", clear);
      }
      this.summary.replaceChildren(...children);
      return;
    }
    if (mode === "hierarchy" && this.hierarchy) {
      const { levels, lines, cycles } = this.hierarchy;  // (cycles: the cards at a loop's ends)
      const extra = lines.filter((l) => l.kind === "extra" && !l.loop).length;
      const folded = this.state.hierarchyCollapsed.filter((id) => this.hierarchy.positions.has(id) && this.hierarchy.countBelow(id) > 0).length;
      parts.push(`${plural(ids.length - 1, "card")} around the centre card, ${plural(levels.up, "level")} up and ${levels.down} down`);
      parts.push(this.hierarchyReading());
      if (folded) parts.push(`${folded} folded`);
      if (extra) parts.push(`${extra} dashed: ${extra === 1 ? "a card" : "cards"} in more than one group`);
      const loops = lines.filter((l) => l.kind === "extra" && l.loop).length || (cycles.size ? 1 : 0);
      if (loops) parts.push(`${loops === 1 ? "a loop" : `${loops} loops`}: a card inside one it holds (dashed, marked)`);
      const children = [parts.join(" · ")];
      if (this.filtersActive()) {
        const clear = h("button", { type: "button", class: "link-button" }, "Clear");
        clear.addEventListener("click", () => this.clearFilters());
        children.push(" · Filtered · ", clear);
      }
      this.summary.replaceChildren(...children);
      return;
    }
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

  // The cards of a drawing. Up to CULL_FROM they're all put in the page, as they
  // always were. Past that only the ones in view are (mountNodes, again whenever
  // the view moves); every card still has its place (layout), its size (boxOf)
  // and its turn in the keyboard's order.
  drawNodes(ids) {
    const hadFocus = this.nodeLayer.contains(document.activeElement) ? document.activeElement.dataset.id : "";
    const counts = new Map();
    for (const edge of this.visibleEdges()) {
      counts.set(edge.source, (counts.get(edge.source) || 0) + 1);
      counts.set(edge.target, (counts.get(edge.target) || 0) + 1);
    }
    this.relationCounts = counts;
    if (!ids.includes(this.current)) this.current = ids.includes(this.state.focus) ? this.state.focus : ids[0];

    this.drawnIds = ids;
    this.drawnSet = new Set(ids);
    this.nodeOrder = new Map(ids.map((id, index) => [id, index]));
    this.nodeScale = new Map();
    for (const id of ids) {
      const d = this.stats?.degree.get(id);
      // (Not in the family or hierarchy layout: their rows line cards up by level, all one size.)
      const scale = this.state.sizeByDegree && !this.trayIds.has(id) && d && !PLANNED.includes(this.state.mode) ? scaleFor(d.links) : 1;
      // As the page gets it (--node-scale, three decimals): line ends and fitting use the same number.
      if (scale !== 1) this.nodeScale.set(id, Number(scale.toFixed(3)));
    }
    this.cull = ids.length > CULL_FROM;
    this.edgeItems = null;  // drawn next (drawEdges), from these cards' sizes
    this.boxes = new Map();
    this.nodeEls = new Map();
    this.nodeLayer.replaceChildren();
    this.grid = new SpatialGrid(NODE_CELL);
    for (const id of ids) this.placeInGrid(id);
    this.mountNodes(hadFocus);
    if (hadFocus && this.drawnSet.has(hadFocus)) this.nodeFor(hadFocus)?.focus({ preventScroll: true });
    else if (hadFocus) this.nodeFor(this.current)?.focus({ preventScroll: true });
  }

  // A card's button, with everything it shows now (selected, near, dimmed, the tab stop).
  buildNode(id) {
    const doc = this.doc(id);
    const type = this.ctx.store.cardType(doc?.type);
    const at = this.layout.get(id);
    const isFocus = id === this.state.focus;
    const isolated = this.trayIds.has(id);
    const scale = this.nodeScale.get(id) || 1;
    const near = this.near?.has(id) && !this.litIds?.has(id);
    // In the hierarchy: the card's Leader under its title, and what it holds (a
    // badge that folds and unfolds it), and whether it's part of a loop.
    const hierarchy = this.state.mode === "hierarchy" && this.hierarchy;
    const leader = hierarchy ? this.leaderOf(id) : "";
    const below = hierarchy ? this.hierarchy.countBelow(id) : 0;
    const folded = below > 0 && this.state.hierarchyCollapsed.includes(id);
    const loop = hierarchy && this.hierarchy.cycles.has(id);
    const title = h("span", { class: "rel-node-title" }, doc?.title || "Missing card");
    return h("button", {
      type: "button",
      class: `rel-node${isFocus ? " is-focus" : ""}${leader ? " has-leader" : ""}${folded ? " is-folded" : ""}${loop ? " is-loop" : ""}${doc?.visible === false ? " is-hidden-card" : ""}${isolated ? " is-isolated" : ""}${scale !== 1 ? " is-sized" : ""}${near ? " is-near" : ""}${this.dimmedIds?.has(id) ? " is-dimmed" : ""}`,
      tabindex: id === this.current ? "0" : "-1",
      dataset: { id },
      style: { ...toneStyle(type), left: `${at.x}px`, top: `${at.y}px`, ...(scale !== 1 ? { "--node-scale": scale.toFixed(3) } : {}) },
      "aria-label": this.nodeLabel(id),
    },
      h("span", { class: "rel-node-icon" }, typeIcon(type, "icon small")),
      leader ? h("span", { class: "rel-node-text" }, title, h("span", { class: "rel-node-leader" }, `Leader: ${leader}`)) : title,
      doc?.visible === false ? icon("eye-off", "icon small rel-node-flag") : null,
      below ? h("span", { class: "rel-node-fold", title: folded ? `Unfold: ${plural(below, "card")} below` : `Fold: ${plural(below, "card")} below` },
        icon(folded ? "chevron-right" : "chevron-down", "icon small"), folded ? `+${below}` : String(below)) : null);
  }

  // A card's size on the stage before scaling: measured once it has been in the
  // page; until then, the estimate the layout itself uses for its width.
  boxOf(id) {
    return this.boxes.get(id) || { w: Math.min(210, 46 + Math.min(this.title(id).length, 26) * 7.4), h: this.nodeHeight || 32 };
  }

  placeInGrid(id) {
    const at = this.layout.get(id);
    const box = this.boxOf(id);
    const scale = this.nodeScale.get(id) || 1;
    this.grid.insert(id, at.x - (box.w * scale) / 2, at.y - (box.h * scale) / 2, box.w * scale, box.h * scale);
  }

  // Put the cards in view in the page and take out those that have left it. The
  // tab stop, the card with the focus and a card being dragged always stay.
  // Cards go in in the drawing's order, so what overlaps what never depends on
  // how the view got here.
  mountNodes(keep = "") {
    if (!this.grid) return;
    let wanted = this.drawnIds;
    if (!this.cull && this.dense) {
      this.dense = false;
      this.nodeLayer.classList.remove("is-dense");
    }
    if (this.cull) {
      const found = [];
      const width = this.canvas.clientWidth;
      const height = this.canvas.clientHeight;
      if (this.view && width && height) {
        const { x, y, k } = this.view;
        found.push(...this.grid.queryRect((-MOUNT_MARGIN - x) / k, (-MOUNT_MARGIN - y) / k, (width + MOUNT_MARGIN * 2) / k, (height + MOUNT_MARGIN * 2) / k));
      }
      // More than DENSE_FROM cards in the view itself: they are small then, and the
      // glass styles' blur behind each one is most of a frame's cost (effects.css
      // drops it; the cards keep their tint). It comes back a little lower, so a
      // pan along the line doesn't switch it on and off.
      const inView = this.view && width && height
        ? this.grid.queryRect(-this.view.x / this.view.k, -this.view.y / this.view.k, width / this.view.k, height / this.view.k).length : 0;
      this.dense = inView > (this.dense ? DENSE_FROM * 0.8 : DENSE_FROM);
      this.nodeLayer.classList.toggle("is-dense", this.dense);
      const set = new Set(found);
      const focused = this.nodeLayer.contains(document.activeElement) ? document.activeElement.dataset.id : "";
      for (const id of [this.current, this.dragId, focused, keep]) if (id && this.drawnSet.has(id)) set.add(id);
      wanted = [...set];
      for (const [id, el] of this.nodeEls) {
        if (set.has(id)) continue;
        el.remove();
        this.nodeEls.delete(id);
      }
    }
    const fresh = wanted.filter((id) => !this.nodeEls.has(id));
    if (!fresh.length) return;
    fresh.sort((a, b) => this.nodeOrder.get(a) - this.nodeOrder.get(b));
    let next = this.nodeLayer.firstChild;
    for (const id of fresh) {
      const order = this.nodeOrder.get(id);
      while (next && this.nodeOrder.get(next.dataset.id) < order) next = next.nextSibling;
      const el = this.buildNode(id);
      this.nodeLayer.insertBefore(el, next);
      this.nodeEls.set(id, el);
    }
    this.measure(fresh, { redraw: true });
  }

  // The sizes of cards in the page. A card whose size turns out different from
  // what its lines were drawn with (the estimate, before it was ever in the
  // page) has its lines put right.
  measure(ids, { redraw = false } = {}) {
    const changed = [];
    for (const id of ids) {
      const el = this.nodeEls.get(id);
      const box = { w: el.offsetWidth, h: el.offsetHeight };
      if (!box.w) {
        this.edgesStale = true;  // not laid out (a hidden pane): measured when it shows
        continue;
      }
      const old = this.boxOf(id);
      this.boxes.set(id, box);
      this.nodeHeight = box.h;
      if (old.w !== box.w || old.h !== box.h) changed.push(id);
    }
    for (const id of changed) this.placeInGrid(id);
    if (redraw && changed.length && this.edgeItems) this.refreshEdges(changed);
  }

  // A card's button, putting it in the page first when it's out of view: it
  // becomes the tab stop, which always is.
  nodeFor(id) {
    if (!id || !this.drawnSet.has(id)) return null;
    if (!this.nodeEls.has(id)) {
      this.setCurrent(id);
      this.mountNodes(id);
    }
    return this.nodeEls.get(id) || null;
  }

  // A card's spoken name in the graph: title, type, "centre", its relations (and
  // mentions), or that it has none (the tray).
  nodeLabel(id) {
    const doc = this.doc(id);
    const type = this.ctx.store.cardType(doc?.type);
    const d = this.stats?.degree.get(id);
    const where = this.state.mode === "family" && id !== this.state.focus ? this.generationText(id)
      : this.state.mode === "hierarchy" && this.hierarchy ? this.levelText(id) : "";
    const name = `${doc?.title || "Missing card"}, ${type?.name || "card"}${id === this.state.focus ? ", centre" : ""}${where ? `, ${where}` : ""}.`;
    if (this.trayIds.has(id)) return `${name} No relations${this.state.mentions ? " or mentions" : ""}.`;
    const mentions = this.state.mentions && d ? ` ${mentionText(d.text, d.tag)}.` : "";
    return `${name} ${plural(this.relationCounts?.get(id) || 0, "relation")}.${mentions}`;
  }

  // Where a card stands in the hierarchy, in words: its level, its Leader, what
  // it holds (and whether that's folded), and a loop it's part of.
  levelText(id) {
    const g = this.layout.get(id)?.gen ?? 0;
    const below = this.hierarchy.countBelow(id);
    return [
      id === this.state.focus ? "" : g ? `${plural(Math.abs(g), "level")} ${g < 0 ? "up" : "down"}` : "",
      this.leaderOf(id) ? `leader ${this.leaderOf(id)}` : "",
      below ? `${plural(below, "card")} below${this.state.hierarchyCollapsed.includes(id) ? ", folded" : ""}` : "",
      this.hierarchy.cycles.has(id) ? "part of a loop" : "",
    ].filter(Boolean).join(", ");
  }

  // Where a card stands in the family layout, in words.
  generationText(id) {
    const g = this.layout.get(id)?.gen ?? 0;
    const names = { "-1": "parents' generation", "-2": "grandparents' generation", 1: "children's generation", 2: "grandchildren's generation" };
    if (names[g]) return names[g];
    return g ? `${plural(Math.abs(g), "generation")} ${g < 0 ? "up" : "down"}` : "centre row";
  }

  // Lines between cards, with an arrowhead for one-way relations and a label
  // reading from source to target. Field relations are dashed. Each line is an
  // item holding what its SVG element used to: the path, the arrowhead's path,
  // and where its label sits. paintEdges draws the ones in view.
  drawEdges() {
    this.edgesStale = false;
    this.measure([...this.nodeEls.keys()]);
    // Several relations between the same two cards fan out instead of overlapping.
    const pairKey = (e) => [e.source, e.target].sort().join("|");
    const pairs = new Map();
    for (const edge of this.shownEdges) pairs.set(pairKey(edge), [...(pairs.get(pairKey(edge)) || []), edge]);
    this.edgeItems = [];
    this.edgesOf = new Map();  // card id -> the lines that end at it
    this.edgeGrid = new SpatialGrid(EDGE_CELL);
    if (this.planned()) {
      this.drawFamilyLines();
      return;
    }
    const labels = [];
    const tree = this.state.mode === "tree";
    for (const edge of this.shownEdges) {
      if (!this.layout.get(edge.source) || !this.layout.get(edge.target)) continue;
      // A mention link reads "7 mentions (2 by tag)" and always points one way.
      const mention = edge.kind === "mention";
      const type = mention ? { label: mentionText(edge.text, edge.tag), symmetric: false } : this.typeOf(edge);
      const siblings = pairs.get(pairKey(edge));
      const item = {
        edge, index: this.edgeItems.length, mention, field: edge.origin === "field", arrowed: !type.symmetric, text: type.label,
        fan: siblings.length > 1 ? siblings.indexOf(edge) - (siblings.length - 1) / 2 : 0,
        lit: false, dimmed: false, label: null,
      };
      this.shapeEdge(item);
      this.edgeItems.push(item);
      for (const id of new Set([edge.source, edge.target])) {
        if (!this.edgesOf.has(id)) this.edgesOf.set(id, []);
        this.edgesOf.get(id).push(item);
      }
      // A tree labels every relation; the graph only those of the card in hand
      // (applyLit makes and removes those).
      if (tree) labels.push(this.labelFor(item));
    }
    this.labelLayer.replaceChildren(...labels, this.trayLabel || []);
    this.readInk();
    this.paintSoon();
  }

  // The family layout's lines (familylayout.js): partners joined side by side,
  // children's lines from their couple, sibling brackets, and dashed lines for
  // relations the shape doesn't show. No labels: the shape says what each is.
  // The hierarchy's lines are the same shapes: a card's line down from its place
  // above, and dashed ones to its other containers (and for loops).
  drawFamilyLines() {
    const hierarchy = this.state.mode === "hierarchy";
    const { parent, partner } = hierarchy ? {} : this.familyTypes();
    const typeOf = (line) => hierarchy ? this.hierarchyType()
      : line.kind === "descent" ? parent : line.kind === "bracket" ? "sibling-of" : line.kind === "extra" ? line.type : partner;
    for (const line of this.planned().lines) {
      const ids = familyLineIds(line);
      const type = typeOf(line);
      const item = {
        edge: { source: ids[0], target: ids.at(-1), type }, ids, family: line, index: this.edgeItems.length,
        mention: false, field: false, extra: line.kind === "extra", loop: Boolean(line.loop), arrowed: false, text: this.typeOf({ type }).label,
        fan: 0, lit: false, dimmed: false, label: null,
      };
      this.shapeEdge(item);
      this.edgeItems.push(item);
      for (const id of new Set(ids)) {
        if (!this.edgesOf.has(id)) this.edgesOf.set(id, []);
        this.edgesOf.get(id).push(item);
      }
    }
    this.labelLayer.replaceChildren();
    this.readInk();
    this.paintSoon();
  }

  // A family line's shape, from where its cards are and how big.
  shapeFamily(item) {
    const half = (id) => {
      const box = this.boxOf(id);
      return { w: box.w / 2 + 4, h: box.h / 2 + 4 };
    };
    const { d, points } = familyPath(item.family, (id) => this.layout.get(id), half);
    item.d = d;
    item.straight = null;
    item.arrow = "";
    item.tip = null;
    item.path = null;
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const [x, y] of points) {
      minX = Math.min(minX, x);
      maxX = Math.max(maxX, x);
      minY = Math.min(minY, y);
      maxY = Math.max(maxY, y);
    }
    item.mid = { x: (minX + maxX) / 2, y: (minY + maxY) / 2 };
    this.edgeGrid.insert(item.index, minX - 2, minY - 2, maxX - minX + 4, maxY - minY + 4);
  }

  // One line's shape, from where its two cards are and how big: the path (as its
  // SVG element had it), the arrowhead, where the label sits, and the box that
  // holds it all (for finding the lines in view).
  shapeEdge(item) {
    if (item.family) {
      this.shapeFamily(item);
      return;
    }
    const { edge } = item;
    const a = this.layout.get(edge.source);
    const b = this.layout.get(edge.target);
    // A card drawn bigger for its connections (--node-scale) has a bigger box.
    const half = (id) => {
      const box = this.boxOf(id);
      const scale = this.nodeScale.get(id) || 1;
      return { w: (box.w / 2) * scale + 4, h: (box.h / 2) * scale + 4 };
    };
    const tree = this.state.mode === "tree";
    let start, end, c1, c2;
    if (tree && a.col !== b.col) {
      const dir = Math.sign(b.x - a.x);
      start = { x: a.x + dir * half(edge.source).w, y: a.y };
      end = { x: b.x - dir * half(edge.target).w, y: b.y };
      const mid = (start.x + end.x) / 2;
      c1 = { x: mid, y: start.y };
      c2 = { x: mid, y: end.y };
    } else if (tree) {
      // Same column: bow out to the side, away from the centre.
      const out = (a.col >= 0 ? 1 : -1);
      start = { x: a.x + out * half(edge.source).w, y: a.y };
      end = { x: b.x + out * half(edge.target).w, y: b.y };
      const bow = out * (50 + Math.abs(b.y - a.y) * 0.25);
      c1 = { x: start.x + bow, y: start.y };
      c2 = { x: end.x + bow, y: end.y };
    } else {
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      start = boxExit(a, half(edge.source), dx, dy);
      end = boxExit(b, half(edge.target), -dx, -dy);
      c1 = { x: start.x + (end.x - start.x) / 3, y: start.y + (end.y - start.y) / 3 };
      c2 = { x: start.x + ((end.x - start.x) * 2) / 3, y: start.y + ((end.y - start.y) * 2) / 3 };
    }
    if (item.fan) {
      // Offset both control points sideways; the sign follows a fixed pair order so
      // edges pointing either way between the two cards still spread apart.
      const offset = item.fan * FAN * (4 / 3);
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
    item.d = `M${start.x},${start.y} C${c1.x},${c1.y} ${c2.x},${c2.y} ${end.x},${end.y}`;
    // A graph's line that doesn't fan out is straight (its control points lie on
    // it): painted as a segment, which costs far less than a curve.
    item.straight = !tree && !item.fan ? [start.x, start.y, end.x, end.y] : null;
    const corners = [start, c1, c2, end];
    item.arrow = "";
    item.tip = null;
    if (item.arrowed) {
      const angle = Math.atan2(end.y - c2.y, end.x - c2.x);
      const size = 8;
      const p1 = { x: end.x - size * Math.cos(angle - 0.45), y: end.y - size * Math.sin(angle - 0.45) };
      const p2 = { x: end.x - size * Math.cos(angle + 0.45), y: end.y - size * Math.sin(angle + 0.45) };
      item.arrow = `M${end.x},${end.y} L${p1.x},${p1.y} L${p2.x},${p2.y} Z`;
      item.tip = [end.x, end.y, p1.x, p1.y, p2.x, p2.y];
      corners.push(p1, p2);
    }
    // Labels sit on the curve. In a tree, lines bunch up where they leave a card
    // with many relations, so each label moves toward its outer card, where the
    // rows are spread apart; elsewhere it sits at the middle.
    let t = 0.5;
    if (tree && a.col !== b.col) t = Math.abs(b.col) > Math.abs(a.col) ? 0.72 : 0.28;
    const u = 1 - t;
    item.mid = {
      x: u * u * u * start.x + 3 * u * u * t * c1.x + 3 * u * t * t * c2.x + t * t * t * end.x,
      y: u * u * u * start.y + 3 * u * u * t * c1.y + 3 * u * t * t * c2.y + t * t * t * end.y,
    };
    item.path = null;  // a curve's Path2D, made when first painted
    if (item.label) Object.assign(item.label.style, { left: `${item.mid.x}px`, top: `${item.mid.y}px` });
    // A curve stays inside the box of its four points.
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const point of corners) {
      minX = Math.min(minX, point.x);
      maxX = Math.max(maxX, point.x);
      minY = Math.min(minY, point.y);
      maxY = Math.max(maxY, point.y);
    }
    this.edgeGrid.insert(item.index, minX - 2, minY - 2, maxX - minX + 4, maxY - minY + 4);
  }

  // A line's label, as an element (made once; shown by its classes).
  labelFor(item) {
    item.label ??= h("span", { class: `rel-edge-label${item.field ? " is-field" : ""}${item.mention ? " is-mention" : ""}`,
      style: { left: `${item.mid.x}px`, top: `${item.mid.y}px` } }, item.text);
    item.label.classList.toggle("is-lit", item.lit);
    item.label.classList.toggle("is-dimmed", item.dimmed);
    return item.label;
  }

  // The lines of these cards again (one was moved by hand, or measured for the
  // first time), and nothing else.
  refreshEdges(ids) {
    const done = new Set();
    for (const id of ids) {
      for (const item of this.edgesOf?.get(id) || []) {
        if (done.has(item)) continue;
        done.add(item);
        this.shapeEdge(item);
      }
    }
    if (done.size) this.paintSoon();
  }

  // The lines' colours, from the theme (they were CSS on the SVG lines).
  readInk() {
    const read = (name) => {
      this.inkProbe.style.color = `var(${name})`;
      return getComputedStyle(this.inkProbe).color;
    };
    this.ink = { edge: read("--edge"), dim: read("--edge-dim"), lit: read("--accent-2") };
  }

  paintSoon() {
    if (this.paintFrame) return;
    this.paintFrame = requestAnimationFrame(() => {
      this.paintFrame = 0;
      this.paintEdges();
    });
  }

  // Paint the lines in view, as the stylesheet drew the SVG ones: 1.5 px in the
  // edge colour; dimmed when another card's lines are lit, or outside a chosen
  // group; lit lines 2 px in the second accent; card-link properties dashed 5 4,
  // mentions 12 6. Dimmed lines go first and lit ones last, so a lit line is
  // never crossed out by a dim one.
  //
  // Two things keep this fast (measured on 1,500 lines at 100%: 70 ms a frame
  // without them, under 14 with). Each line is stroked on its own: the browser
  // draws a single segment on the graphics card, but works through one path of
  // many lines on the processor. And a straight line is cut to the view first;
  // a dashed one is cut a whole number of dashes from its start, so its dashes
  // stay where they are as the view moves.
  paintEdges() {
    const width = this.canvas.clientWidth;
    const height = this.canvas.clientHeight;
    if (this.canvas.hidden || !width || !height || !this.view) return;
    const ratio = window.devicePixelRatio || 1;
    const [pw, ph] = [Math.round(width * ratio), Math.round(height * ratio)];
    if (this.lines.width !== pw || this.lines.height !== ph) {
      this.lines.width = pw;
      this.lines.height = ph;
    }
    const ctx = this.lines.getContext("2d");
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, pw, ph);
    if (!this.edgeItems?.length || !this.ink) return;
    const { x, y, k } = this.view;
    ctx.setTransform(ratio * k, 0, 0, ratio * k, ratio * x, ratio * y);
    // The view in stage pixels, and a little more (a line's own thickness).
    const pad = 4 / k;
    const [left, top, right, bottom] = [-x / k - pad, -y / k - pad, (width - x) / k + pad, (height - y) / k + pad];
    // The lines in view, sorted into looks (colour, thickness, dashes).
    const looks = new Map();
    for (const index of this.edgeGrid.queryRect(left, top, right - left, bottom - top)) {
      const item = this.edgeItems[index];
      const tone = item.dimmed || (this.hasLit && !item.lit) ? 0 : item.lit ? 2 : 1;
      const dash = item.mention ? 2 : item.field || item.extra ? 1 : 0;
      const key = tone * 8 + (item.lit ? 4 : 0) + dash;
      let look = looks.get(key);
      if (!look) {
        look = { key, colour: [this.ink.dim, this.ink.edge, this.ink.lit][tone], width: item.lit ? 2 : 1.5, dash, items: [] };
        looks.set(key, look);
      }
      look.items.push(item);
    }
    for (const look of [...looks.values()].sort((a, b) => a.key - b.key)) {
      ctx.setLineDash(DASHES[look.dash]);
      ctx.lineWidth = look.width;
      ctx.strokeStyle = look.colour;
      ctx.fillStyle = look.colour;
      for (const item of look.items) {
        if (item.straight) {
          const cut = clipSegment(item.straight, left, top, right, bottom, DASH_PERIOD[look.dash]);
          if (cut) {
            ctx.beginPath();
            ctx.moveTo(cut[0], cut[1]);
            ctx.lineTo(cut[2], cut[3]);
            ctx.stroke();
          }
        } else {
          ctx.stroke(item.path ??= new Path2D(item.d));
        }
        const tip = item.tip;
        if (tip && tip[0] >= left - 8 && tip[0] <= right + 8 && tip[1] >= top - 8 && tip[1] <= bottom + 8) {
          ctx.beginPath();
          ctx.moveTo(tip[0], tip[1]);
          ctx.lineTo(tip[2], tip[3]);
          ctx.lineTo(tip[4], tip[5]);
          ctx.closePath();
          ctx.fill();
        }
      }
    }
  }

  // The lines as the checks read them (they were elements once): each line's
  // classes as its element carried them, its path with its arrowhead's, and its
  // label with where it sits.
  edgeSummary() {
    return (this.edgeItems || []).map((item) => ({
      classes: `rel-edge${item.field ? " is-field" : ""}${item.mention ? " is-mention" : ""}${item.extra ? " is-extra" : ""}${item.loop ? " is-loop" : ""}${item.lit ? " is-lit" : ""}${item.dimmed ? " is-dimmed" : ""}`,
      ...(item.family ? { kind: item.family.kind } : {}),
      d: item.arrow ? `${item.d} ${item.arrow}` : item.d,
      arrow: Boolean(item.arrow), label: item.text, left: `${item.mid.x}px`, top: `${item.mid.y}px`,
    }));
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
    this.dimmedIds = members ? new Set(this.drawnIds.filter((id) => !members.has(id))) : null;
    for (const [id, el] of this.nodeEls) el.classList.toggle("is-dimmed", Boolean(members) && !members.has(id));
    for (const item of this.edgeItems || []) {
      item.dimmed = Boolean(members) && !(members.has(item.edge.source) && members.has(item.edge.target));
      item.label?.classList.toggle("is-dimmed", item.dimmed);
    }
    this.paintSoon();
  }

  // Selecting a card in the graph only changes what's lit: no new layout, nothing
  // drawn again. Not when the old selection is drawn only because it was selected
  // (a filter hides it once it isn't): then the caller draws everything.
  relight(id) {
    const old = this.state.focus;
    if (this.state.mode !== "graph" || this.canvas.hidden || (id && !this.drawnSet.has(id))) return false;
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
  // their relations and show their labels. (In the graph a label is an element
  // only while its line is lit.)
  applyLit() {
    const graph = this.state.mode === "graph";
    const lit = new Set([graph ? this.state.focus : "", this.hover].filter(Boolean));
    const near = new Set();
    const family = PLANNED.includes(this.state.mode);
    for (const item of this.edgeItems || []) {
      // A family line belongs to every card it joins (a couple and their child).
      const on = item.ids ? item.ids.some((id) => lit.has(id)) : lit.has(item.edge.source) || lit.has(item.edge.target);
      if (on) {
        if (item.ids) for (const id of item.ids) near.add(id);
        else near.add(item.edge.source).add(item.edge.target);
      }
      if (on === item.lit && (item.label || !on || !graph)) continue;
      item.lit = on;
      if (family) continue;  // no labels: the shape says what each line is
      if (!graph || on) {
        const label = this.labelFor(item);
        if (!label.isConnected) this.labelLayer.insertBefore(label, this.trayLabel?.isConnected ? this.trayLabel : null);
      } else if (item.label) {
        item.label.remove();
        item.label = null;
      }
    }
    this.litIds = lit;
    this.near = near;
    this.hasLit = lit.size > 0;
    for (const [id, el] of this.nodeEls) el.classList.toggle("is-near", near.has(id) && !lit.has(id));
    this.stage.classList.toggle("has-lit", lit.size > 0);
    this.paintSoon();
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
    const familyList = this.family ? [this.familyOutline(ref)] : this.hierarchy ? [this.hierarchyOutline(ref)] : [];
    this.outline.replaceChildren(...familyList, ...sorted.map(([typeId, list]) => {
      const type = this.typeOf({ type: typeId });
      const note = type.symmetric ? "two-way" : type.inverse ? `reverse: ${type.inverse}` : "";
      return h("section", { class: "rel-outline-group" },
        h("h3", {}, type.label, note ? h("span", { class: "rel-outline-note" }, note) : null),
        h("ul", { class: "link-list" }, list.sort(byTitle).map((edge) =>
          h("li", {}, ref(edge.source), h("span", { class: "relation" }, type.label), ref(edge.target),
            edge.origin === "field" ? h("span", { class: "rel-outline-note" }, "from a property") : null))));
    }), ...(this.whole ? this.outlineExtras(ref) : [this.outlineWorldNote()]));
  }

  // The family layout as text: ancestors (each card's parents nested under it),
  // the centre row with partners, and descendants (each card's children nested
  // under it), so the generations can be read in order with a screen reader.
  familyOutline(ref) {
    const { outline, up, down } = this.family;
    const withPartners = (id, partners) => [ref(id), ...(partners.length
      ? [h("span", { class: "relation" }, partners.length === 1 ? "with" : "with partners"), ...partners.map(ref)] : [])];
    const ancestors = (list, of) => h("ul", { class: "rel-family-list", "aria-label": `Parents of ${this.title(of)}` },
      list.map((a) => h("li", {}, h("div", { class: "rel-family-row" }, ref(a.id)), a.parents.length ? ancestors(a.parents, a.id) : null)));
    const descendants = (list, of) => h("ul", { class: "rel-family-list", "aria-label": `Children of ${this.title(of)}` },
      list.map((d) => h("li", {}, h("div", { class: "rel-family-row" }, withPartners(d.id, d.partners)), d.children.length ? descendants(d.children, d.id) : null)));
    const part = (title, body) => [h("h4", {}, title), body];
    const focus = this.state.focus;
    return h("section", { class: "rel-outline-family" },
      h("h3", {}, `Family of ${this.title(focus)}`, h("span", { class: "rel-outline-note" }, `${plural(up, "generation")} up, ${down} down`)),
      ...part("Ancestors", outline.ancestors.length ? ancestors(outline.ancestors, focus) : h("p", { class: "rel-outline-note" }, "No parents recorded.")),
      ...(outline.coParents.length ? [h("ul", { class: "rel-family-list", "aria-label": "Half-siblings' other parents" }, outline.coParents.map((id) =>
        h("li", {}, h("div", { class: "rel-family-row" }, ref(id), h("span", { class: "rel-outline-note" }, "parent of a half-sibling")))))] : []),
      ...part("Centre row", h("ul", { class: "rel-family-list", "aria-label": "Centre row" }, outline.row.map((r) => h("li", {},
        h("div", { class: "rel-family-row" }, withPartners(r.id, r.partners),
          r.id === focus ? h("span", { class: "rel-outline-note" }, "centre") : r.bracket ? h("span", { class: "rel-outline-note" }, "sibling, no parent recorded in common") : null))))),
      ...part("Descendants", outline.descendants.length ? descendants(outline.descendants, focus) : h("p", { class: "rel-outline-note" }, "No children recorded.")));
  }

  // The hierarchy as text: the chain above the centre card, then the tree below
  // it (each card's members nested under it, folded branches with their count).
  hierarchyOutline(ref) {
    const { outline, levels } = this.hierarchy;
    const focus = this.state.focus;
    const row = (id, note) => h("div", { class: "rel-family-row" }, ref(id),
      ...[this.leaderOf(id) ? h("span", { class: "rel-outline-note" }, `leader ${this.leaderOf(id)}`) : null,
        this.hierarchy.cycles.has(id) ? h("span", { class: "rel-outline-note" }, "part of a loop") : null, note].filter(Boolean));
    const below = (node) => h("ul", { class: "rel-family-list", "aria-label": `Inside ${this.title(node.id)}` },
      node.children.map((kid) => h("li", {}, row(kid.id, kid.collapsed ? h("span", { class: "rel-outline-note" }, `${plural(kid.count, "card")} below, folded`) : null),
        kid.children.length ? below(kid) : null)));
    const chain = outline.chain.length
      ? h("ol", { class: "rel-family-list", "aria-label": "Above the centre card, from the top" }, outline.chain.map((id) => h("li", {}, row(id))))
      : h("p", { class: "rel-outline-note" }, "Not inside anything.");
    return h("section", { class: "rel-outline-family rel-outline-hierarchy" },
      h("h3", {}, `Hierarchy of ${this.title(focus)}`, h("span", { class: "rel-outline-note" }, `${this.hierarchyReading()}, ${plural(levels.up, "level")} up, ${levels.down} down`)),
      h("h4", {}, "Above"), chain,
      h("h4", {}, "Centre and below"),
      h("ul", { class: "rel-family-list", "aria-label": "Centre card" }, h("li", {},
        row(focus, h("span", { class: "rel-outline-note" }, outline.tree.collapsed ? `centre, ${plural(outline.tree.count, "card")} below, folded` : "centre")),
        outline.tree.children.length ? below(outline.tree) : null)));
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
    this.mountNodes();  // the cards the view has reached
    this.paintSoon();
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
    if (!width || !height || !this.drawnIds.length || this.edgesStale) {
      this.pendingFit = true;  // not laid out yet (hidden pane): fit once it has a size
      return;
    }
    this.pendingFit = false;
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const id of this.drawnIds) {
      if (only && !only.has(id)) continue;
      const at = this.layout.get(id);
      const box = this.boxOf(id);
      const s = this.nodeScale.get(id) || 1;
      minX = Math.min(minX, at.x - (box.w * s) / 2);
      maxX = Math.max(maxX, at.x + (box.w * s) / 2);
      minY = Math.min(minY, at.y - (box.h * s) / 2);
      maxY = Math.max(maxY, at.y + (box.h * s) / 2);
    }
    const pad = 48;
    const k = Math.min(1.2, (width - pad * 2) / Math.max(maxX - minX, 1), (height - pad * 2) / Math.max(maxY - minY, 1));
    const tree = CENTRED.includes(this.state.mode);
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
      const node = this.embed ? null : event.target.closest(".rel-node");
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
          this.dragId = id;  // stays in the page while it's dragged
          this.moved.set(id, at);
          this.layout.set(id, { ...this.layout.get(id), ...at });
          if (this.state.mode === "graph") this.positions.set(id, at);
          node.style.left = `${at.x}px`;
          node.style.top = `${at.y}px`;
          this.placeInGrid(id);
          this.refreshEdges([id]);  // only its own lines change
        } else {
          this.setView({ ...view, x: view.x + dx, y: view.y + dy });
        }
      };
      const end = () => {
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", end);
        window.removeEventListener("pointercancel", end);
        canvas.classList.remove("is-dragging-node", "is-panning");
        this.dragId = "";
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
      if (event.target.closest(".rel-node-fold") && this.state.mode === "hierarchy") {
        this.toggleFold(node.dataset.id);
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
      const hierarchy = id && this.state.mode === "hierarchy" && this.hierarchy;
      // The hierarchy's folds: Space folds or unfolds; Right unfolds a folded
      // branch and Left folds an open one (otherwise they move along the row).
      if (hierarchy && !event.ctrlKey && ((event.key === " " && !event.shiftKey && this.toggleFold(id))
        || (event.key === "ArrowRight" && this.toggleFold(id, false))
        || (event.key === "ArrowLeft" && this.toggleFold(id, true)))) {
        event.preventDefault();
      } else if (hierarchy && event.key === " ") {
        event.preventDefault();
        this.centreOn(id, { keepFocus: true });
      } else if (id && arrows[event.key] && !event.ctrlKey) {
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
      } else if (event.key === "Home" && this.state.focus && this.drawnSet.has(this.state.focus)) {
        event.preventDefault();
        this.nodeFor(this.state.focus).focus();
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
    if (this.state.mode === "family" && this.family) {
      const target = this.familyStep(fromId, dx, dy);
      if (target) this.nodeFor(target).focus();
      return;
    }
    if (this.state.mode === "hierarchy" && this.hierarchy) {
      const target = this.hierarchyStep(fromId, dx, dy);
      if (target) this.nodeFor(target).focus();
      return;
    }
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
    const target = best([...related].filter((id) => this.drawnSet.has(id))) || best(this.drawnIds.filter((id) => id !== fromId));
    if (target) this.nodeFor(target).focus();
  }

  // The family layout's keys: Up to a parent, Down to a child (the nearest one
  // across), Left and Right along the row (a sibling or a partner).
  familyStep(id, dx, dy) {
    const at = this.layout.get(id);
    const nearest = (ids) => ids.filter((other) => this.drawnSet.has(other))
      .sort((a, b) => Math.abs(this.layout.get(a).x - at.x) - Math.abs(this.layout.get(b).x - at.x))[0];
    const row = (g) => this.family.generations.get(g) || [];
    if (dy) return nearest(dy < 0 ? this.family.parentsOf(id) : this.family.childrenOf(id)) || nearest(row(at.gen + dy));
    const here = row(at.gen);
    return here[here.indexOf(id) + dx];
  }

  // The hierarchy's keys: Up to the card above, Down to the nearest card below,
  // Left and Right along the level.
  hierarchyStep(id, dx, dy) {
    const at = this.layout.get(id);
    const row = (g) => this.hierarchy.rows.get(g) || [];
    if (dy < 0) return this.hierarchy.parentOf(id);
    if (dy > 0) {
      return this.hierarchy.childrenOf(id).filter((other) => this.drawnSet.has(other))
        .sort((a, b) => Math.abs(this.layout.get(a).x - at.x) - Math.abs(this.layout.get(b).x - at.x))[0];
    }
    const here = row(at.gen);
    return here[here.indexOf(id) + dx];
  }

  // --- actions ---

  setMode(mode) {
    if (mode === this.state.mode || (CENTRED.includes(mode) && !this.state.focus)) return;
    // The Outline lists the family's generations when it's opened from that layout.
    if (mode === "outline") this.state.outlineOf = PLANNED.includes(this.state.mode) ? this.state.mode : "";
    this.state.mode = mode;
    this.save();
    if (this.wantsDates() && !this.data?.dates) this.load();
    else this.render();
    announce(`${mode[0].toUpperCase()}${mode.slice(1)} layout.`);
  }

  // Centre the tree on a card, or select it in the graph. "" = the whole world.
  centreOn(id, { keepFocus = false } = {}) {
    if (id === this.state.focus) return;
    const relit = this.relight(id);
    if (!relit) {
      this.state.focus = id;
      if (!id && CENTRED.includes(this.state.mode)) this.state.mode = "graph";
      if (id) this.current = id;
    }
    this.save();
    if (!relit) this.render();
    if (keepFocus && id) this.nodeFor(id)?.focus({ preventScroll: true });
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
      this.nodeFor(first)?.focus({ preventScroll: true });
    }
  }

  // "Most connected": select the card in the graph.
  selectHub(id) {
    const relit = this.state.mode === "graph" && (id === this.state.focus ? this.drawnSet.has(id) && !this.canvas.hidden : this.relight(id));
    if (!relit) {
      this.state.mode = "graph";
      this.state.focus = id;
      this.current = id;
    }
    this.save();
    if (!relit) this.render();
    this.scrollIntoView(id);
    this.nodeFor(id)?.focus({ preventScroll: true });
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
    const node = this.canvas.hidden ? null : this.nodeFor(this.current);
    if (node) node.focus();
    else this.modeButtons.find((b) => b.classList.contains("is-on"))?.focus();
  }

  destroy() {
    this.alive = false;
    this.stopJob();
    clearTimeout(this.loadTimer);
    clearTimeout(this.viewTimer);
    cancelAnimationFrame(this.paintFrame);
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
