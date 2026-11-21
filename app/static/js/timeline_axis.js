// The horizontal timeline: one shared line across the view.
//
//   above the line   single-date entries (and cards' dates) as dots ON the line,
//                    each with a label pill floating above it on a short stem;
//                    labels that would collide lift to higher tiers
//   the line         ticks with date labels beneath; era starts are taller,
//                    named ticks
//   below the line   spans (entries with an end date) as pill-shaped bars,
//                    stacked by date so overlapping spans take separate rows
//   scene lanes      under the spans, a read-only lane per story plan the
//                    timeline shows: its dated scenes as outlined pills (a span
//                    as wide as its dates), packed into rows by screen position;
//                    a click opens the plan at the scene (onOpenScene)
//   overlays         under those, a block per card followed (S5): its name, its
//                    lifespan with age ticks, bands of where it is (known, or
//                    hatched and labelled "assumed"), and markers for its checks.
//                    Only what's in view is drawn. Worked out by overlays.js.
//   date cursor      a vertical line with a handle (a slider: arrow keys move it
//                    by the zoom's unit, Shift by ten); it lives in the overlay
//                    layer, so redraws never take its focus
//
// The stacking rules live in timeline_layout.js. Dates become x as
// `x = view.x + position(calendar, date) * view.k` (calendar.js): view.k is px per
// year (per step on an order-only timeline), view.x where the time line's 0 sits.
// Everything is laid out on each change (the stacking of every label and bar, so
// nothing ever shifts), but only what's in view is put in the page: entries
// whose boxes reach into the visible part of the stage, plus a margin
// (inWindow), and the entry that takes Tab. Scrolling the stacks up or down
// draws the entries that come into view. A pan that stays inside the margin
// draws no entry again: the entries and the line's caps slide as two layers
// (shiftStage), and only the ticks, the overlays and the names inside bars that
// cross an edge are brought up to date. Entries are kept sorted by date, so the
// counts and lookups by position are binary searches (firstFrom).
//
// Mouse: drag the background to pan (wheel or Shift+wheel too), Ctrl+wheel to
// zoom at the pointer, drag a dot or a bar to move it, drag a bar's ends to
// resize it. Over the line itself a faint marker shows the date under the
// pointer (snapped to the zoom's unit); a click there starts a new entry at that
// date (onLineClick). Double-click empty space off the line opens the full
// dialog. A press that moves more than DRAG_SLOP is a pan, never a click. Keyboard: entries
// are one Tab stop; arrows move through them in time order (above and below the
// line alike), Enter edits, + − 0 zoom and fit.
import { eraSpans, formatDate, monthStarts, position, positionToDate } from "./calendar.js";
import { h, uid } from "./dom.js";
import { stackLabels, stackSpans } from "./timeline_layout.js";

const TIER_H = 36;          // between label tiers above the line
const STEM = 20;            // stem from a dot up to its lowest-tier label
const PILL_H = 28;
const TICK_ROW = 68;        // tick labels under the line (two lines at era starts)
const BAR_H = 28;
const BAR_GAP = 8;
const LANE_HEAD = 30;       // a scene lane's name, above its rows
const SCENE_H = 26;
const SCENE_GAP = 6;
const OV_NAME = 24;         // a followed card's name, above its rows
const OV_LIFE = 20;         // its lifespan bar (with age ticks)
const OV_BAND = 24;         // a row of location bands
const OV_GAP = 10;
const AGE_STEPS = [1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000];
const MIN_AGE_PX = 46;      // age ticks at least this far apart
const MIN_TICK_PX = 84;     // ticks at least this far apart
const DRAG_SLOP = 4;
const LINE_HIT = 10;        // px above and below the line that count as "on the line"
const DOT_CLEAR = 12;       // px around an existing dot where the dot, not the line, takes the click
const FIT_PAD = 150;        // fit leaves this much each side: labels are centred on their dots
const REVEAL_MARGIN = 120;  // a focused entry closer than this to an edge scrolls into view
const WINDOW_X = 300;       // entries this far outside the view sideways are still drawn (or half the width)
const WINDOW_Y = 400;       // and at least this far above and below (or one stage height)
const NICE = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000, 20000, 50000, 100000];

// A label pill's width, estimated from its text (an icon adds 20px).
const pillWidth = (text, icon) => Math.min(280, 24 + (icon ? 20 : 0) + text.length * 7.2);

export class TimelineAxis {
  // readOnly (a timeline in a card's block): entries can't be dragged, added or
  // edited; a press anywhere pans, and an entry's card still opens.
  constructor({ onEdit, onOpenCard, onOpenScene, onAdd, onLineClick, onMove, onReorder, onViewChange, onCursor, onFlag, readOnly = false }) {
    Object.assign(this, { onEdit, onOpenCard, onOpenScene, onAdd, onLineClick, onMove, onReorder, onViewChange, onCursor, onFlag, readOnly });
    // The hover marker on the line, and the dot of an entry being started there
    // (with its popover, filled in by the timeline view). Both outlive redraws.
    this.ghostLabel = h("span", { class: "tla-ghost-label" });
    this.ghost = h("span", { class: "tla-ghost", hidden: true, "aria-hidden": "true" }, h("span", { class: "tla-ghost-dot" }), this.ghostLabel);
    this.popover = h("div", { class: "tla-pop" });
    this.draftEl = h("div", { class: "tla-draft", hidden: true }, h("span", { class: "tla-draft-dot", "aria-hidden": "true" }), this.popover);
    this.draft = null;  // { pos, date } while an entry is being started on the line
    this.uid = uid("axis-");
    this.items = [];
    this.byKey = new Map();  // key -> its place in items
    this.endsBy = [];
    this.view = null;
    this.current = "";

    this.canvas = h("div", { class: "tla-canvas" });
    // Above the redrawn canvas: the hover marker and the draft entry's popover,
    // which must survive redraws (a redraw mustn't take focus out of the popover).
    // The date cursor (S5): a line over everything and a handle that's a slider.
    this.cursorHandle = h("span", { class: "tla-cursor-handle", role: "slider", tabindex: "0", "aria-label": "Date cursor" });
    this.cursorLine = h("span", { class: "tla-cursor-line", "aria-hidden": "true" });
    this.cursorEl = h("div", { class: "tla-cursor", hidden: true }, this.cursorLine, this.cursorHandle);
    this.cursor = null;  // its position on the time line, or null when there's no cursor
    this.overlay = h("div", { class: "tla-overlay" }, this.ghost, this.draftEl, this.cursorEl);
    this.stage = h("div", { class: "tla-stage" }, this.canvas, this.overlay);
    const helpId = `${this.uid}-help`;
    this.body = h("div", { class: "tla-body", role: "group", "aria-label": "Timeline", "aria-describedby": helpId },
      this.stage,
      h("p", { class: "visually-hidden", id: helpId },
        "Arrow keys move between entries in time order. Enter edits the entry; on a scene from a story plan, Enter opens the plan at that scene. Plus and minus zoom, 0 shows the whole timeline."));
    // "← 2 earlier" / "5 later →": entries outside the view, one click away.
    this.earlier = h("button", { type: "button", class: "chip tla-edge is-left", hidden: true });
    this.later = h("button", { type: "button", class: "chip tla-edge is-right", hidden: true });
    this.earlier.addEventListener("click", () => this.jump(-1));
    this.later.addEventListener("click", () => this.jump(1));
    this.body.append(this.earlier, this.later);
    this.undated = h("div", { class: "tla-undated" });
    this.root = h("div", { class: "tla" }, this.body, this.undated);
    this.bind();
    this.bindCursor();
    this.resizeObserver = new ResizeObserver(() => {
      if (!this.calendar) return;  // no data yet
      if (!this.view) this.fit({ quiet: true });  // first sight (e.g. a pane that was hidden): not a change to save
      else if (this.sizeKey() !== this.drawnSize) this.draw();  // not when already drawn at this size
    });
    this.resizeObserver.observe(this.body);
    // Scrolling the stacks: draw what has come into view, once the scroll has used
    // up half the margin drawn around the last view. Not while an entry is dragged
    // (its preview lives in the element).
    this.stage.addEventListener("scroll", () => {
      if (!this.view || !this.window || this.body.classList.contains("is-dragging-item")) return;
      if (Math.abs(this.stage.scrollTop - this.window.scrollTop) < this.window.marginY / 2) return;
      this.drawStage();
    }, { passive: true });
  }

  get width() {
    return this.body.clientWidth;
  }

  // --- data in ---

  // entries: the timeline's entries (already filtered); cardDates: [{card_id, label,
  // date}]; mode: "dated" | "sequence"; view: saved {x, k} or null. look(cardId)
  // gives a card's { icon: () => Node, tone: toneStyle() } for its label, or null.
  // scenes: [{plan: {id, title}, scene, number}] from the story plans shown (dated
  // or not; only dated ones are drawn, and only on a timeline ordered by date).
  // overlays: { cards: [{ id, title, tone, icon, life, bands, flags }], ages,
  // locations } from the timeline view (overlays.js), or null.
  update({ entries, cardDates, mode, calendar, view, titleOf, look, scenes = [], overlays = null }) {
    this.overlays = mode === "sequence" ? null : overlays;
    // Positions mean dates in one mode and steps in the other: on a switch, refit
    // (and save that, so the old mode's saved view isn't applied again).
    const switched = Boolean(this.mode) && mode !== this.mode;
    if (switched) this.view = null;
    this.calendar = calendar;
    this.mode = mode;
    const items = [];
    const lookOf = (cardId) => (cardId && look?.(cardId)) || null;
    if (mode === "sequence") {
      entries.forEach((entry, index) => items.push({
        key: entry.id, entry, start: index, end: null, label: entry.title, look: lookOf(entry.card_id), when: `${index + 1}.`,
      }));
    } else {
      for (const entry of entries) {
        if (!entry.start) continue;
        const start = position(calendar, entry.start);
        const end = entry.end ? position(calendar, entry.end) : null;
        if (start == null) continue;
        items.push({
          key: entry.id, entry, start, end: end != null && end > start ? end : null, label: entry.title, look: lookOf(entry.card_id),
          when: entry.end ? `${formatDate(calendar, entry.start)} to ${formatDate(calendar, entry.end)}` : formatDate(calendar, entry.start),
          place: entry.place_id ? titleOf(entry.place_id) : "",
        });
      }
      for (const item of cardDates) {
        const start = position(calendar, item.date);
        if (start == null) continue;
        items.push({
          key: `card:${item.card_id}:${item.field}`, card: item, start, end: null, look: lookOf(item.card_id),
          label: `${titleOf(item.card_id)} · ${item.label}`, when: formatDate(calendar, item.date),
        });
      }
      for (const ref of scenes) {
        const { scene } = ref;
        const start = scene.start ? position(calendar, scene.start) : null;
        if (start == null) continue;
        const end = scene.end ? position(calendar, scene.end) : null;
        items.push({
          key: `scene:${ref.plan.id}:${scene.id}`, sceneRef: ref, start, end: end != null && end > start ? end : null,
          label: `${ref.number} ${scene.title || "Untitled scene"}`,
          when: scene.end ? `${formatDate(calendar, scene.start)} to ${formatDate(calendar, scene.end)}` : formatDate(calendar, scene.start),
        });
      }
    }
    this.items = items.sort((a, b) => a.start - b.start || a.label.localeCompare(b.label));
    this.byKey = new Map(this.items.map((item, index) => [item.key, index]));
    // The latest end of the entries up to each one: with it, "everything that
    // ended before here" is a prefix of the list.
    let latest = -Infinity;
    this.endsBy = this.items.map((item) => (latest = Math.max(latest, item.end ?? item.start)));
    this.undatedEntries = mode === "sequence" ? [] : entries.filter((e) => !e.start || position(calendar, e.start) == null);
    this.undatedScenes = mode === "sequence" ? [] : scenes.filter((r) => !r.scene.start || position(calendar, r.scene.start) == null);
    // The saved view is used once, when the axis first gets its data; after that
    // the axis keeps its own (changes go out through onViewChange).
    if (switched) this.fit();
    else if (view && !this.view) this.view = { ...view };
    if (!this.view) this.fit({ quiet: true });  // stays null until the axis has a width
    else this.draw();
  }

  // --- view ---

  extent() {
    if (!this.items.length) {
      const spans = eraSpans(this.calendar, 0);
      return this.mode === "sequence" || !spans.length ? [0, 10] : [spans[0].start, spans.at(-1).end];
    }
    const ends = this.items.map((i) => i.end ?? i.start);
    return [this.items[0].start, Math.max(...ends, this.items.at(-1).start)];
  }

  limits() {
    const months = this.calendar?.months?.length || 0;
    const [from, to] = this.extent();
    // Out far enough to see well beyond everything; in as far as days (or years).
    const min = Math.min(this.width / (Math.max(to - from, 10) * 20), 0.5);
    const max = this.mode === "sequence" ? 600 : months ? (this.calendar.months.reduce((s, m) => s + m.days, 0) * 40) : 600;
    return [Math.max(min, 1e-6), max];
  }

  setView(view, { quiet = false } = {}) {
    const [min, max] = this.limits();
    this.view = { x: view.x, k: Math.min(max, Math.max(min, view.k)) };
    this.draw({ pan: true });
    if (!quiet) this.onViewChange?.(this.view);
  }

  fit({ quiet = false } = {}) {
    if (!this.width || !this.calendar) return;
    const [from, to] = this.extent();
    const span = Math.max(to - from, 1);
    const k = Math.max((this.width - FIT_PAD * 2) / span, 1e-6);
    this.setView({ x: FIT_PAD - from * k, k }, { quiet });
  }

  // Zoom so that `years` fit across the width, keeping the middle where it is.
  zoomTo(years) {
    const mid = this.posAt(this.width / 2);
    const k = this.width / years;
    this.setView({ x: this.width / 2 - mid * k, k });
  }

  zoomEra() {
    const mid = this.posAt(this.width / 2);
    const [, to] = this.extent();
    const span = eraSpans(this.calendar, Math.max(to, mid) + 1).find((s) => mid >= s.start && mid < s.end);
    if (!span) return this.fit();
    const k = (this.width - 120) / (span.end - span.start);
    this.setView({ x: 60 - span.start * k, k });
  }

  zoomBy(factor, at = this.width / 2) {
    const { x, k } = this.view;
    const next = k * factor;
    this.setView({ x: at - ((at - x) / k) * next, k: next });
  }

  posAt(px) {
    return (px - this.view.x) / this.view.k;
  }

  pxOf(pos) {
    return this.view.x + pos * this.view.k;
  }

  // The first entry starting at or after a position (items are sorted by start).
  firstFrom(pos) {
    let low = 0;
    let high = this.items.length;
    while (low < high) {
      const mid = (low + high) >> 1;
      if (this.items[mid].start < pos) low = mid + 1;
      else high = mid;
    }
    return low;
  }

  resolution() {
    const months = this.calendar?.months?.length || 0;
    if (!months) return "year";
    const monthPx = this.view.k / months;
    return monthPx >= 120 ? "day" : monthPx >= 18 ? "month" : "year";
  }

  // --- drawing ---

  // The size a drawing depends on: the width, and the stage's height (the line
  // sits at 42% of it).
  sizeKey() {
    return `${this.body.clientWidth}x${this.stage.clientHeight}`;
  }

  // pan: the view may only have moved sideways (setView). When it has, at the
  // same zoom and size and by less than the margin drawn around the last full
  // drawing, that drawing is slid instead of made again.
  draw({ pan = false } = {}) {
    if (!this.view || !this.width || !this.calendar) return;
    const size = this.sizeKey();
    const d = this.drawn;
    if (pan && d && d.k === this.view.k && d.size === size && this.drawnSize === size && d.items === this.items
      && Math.abs(this.view.x - d.x) <= d.marginX && this.stage.scrollTop === d.scrollTop) {
      this.shiftStage();
      this.drawEdges();
      return;
    }
    this.drawnSize = size;
    this.drawStage();
    this.drawEdges();
    this.drawUndated();
  }

  // Ticks in view: [{ pos, label, era }]. `era` (an era's name) marks an era start.
  tickMarks() {
    const from = this.posAt(0);
    const to = this.posAt(this.width);
    const ticks = [];
    // Era starts win: an ordinary tick too close to one is left out, so labels
    // never print over each other.
    const majors = this.mode === "sequence" ? [] : eraSpans(this.calendar, to + 1).map((s) => this.pxOf(s.start));
    const add = (pos, label, era = "") => {
      const px = this.pxOf(pos);
      if (px < -60 || px > this.width + 60) return;
      if (!era && majors.some((m) => Math.abs(m - px) < MIN_TICK_PX * 0.8)) return;
      ticks.push({ pos, px, label, era });
    };
    const step = (unitPx) => NICE.find((n) => n * unitPx >= MIN_TICK_PX) || NICE.at(-1);
    if (this.mode === "sequence") {
      const n = step(this.view.k);
      for (let i = Math.max(0, Math.ceil(from / n) * n); i <= to && ticks.length < 300; i += n) add(i, String(i + 1));
      return ticks;
    }
    const months = this.calendar.months || [];
    const monthPx = this.view.k / Math.max(months.length, 1);
    const totalDays = months.reduce((sum, m) => sum + m.days, 0);
    const dayPx = totalDays ? this.view.k / totalDays : 0;
    const eraTicks = () => {
      for (const span of eraSpans(this.calendar, to + 1)) {
        if (span.end < from || span.start > to) continue;
        const { era } = span;
        add(span.start, formatDate(this.calendar, { era: era.id, year: era.counts === "down" && era.length ? era.length : 1 }), era.name);
      }
    };
    if (months.length && dayPx >= MIN_TICK_PX / 10) {
      // Day ticks: every n days within each month; month starts carry the year.
      const n = [1, 2, 5, 10, 15].find((d) => d * dayPx >= MIN_TICK_PX) || 15;
      const starts = monthStarts(this.calendar);
      for (let y = Math.floor(from); y <= to && ticks.length < 400; y++) {
        starts.forEach((at, m) => {
          const year = formatDate(this.calendar, positionToDate(this.calendar, y + 0.0001, "year"));
          for (let day = 1; day <= months[m].days; day += day === 1 ? n - 1 || 1 : n) {
            const pos = y + at + (day - 1) / totalDays;
            if (pos < from - 1 / totalDays || pos > to) continue;
            add(pos, day === 1 ? `1 ${months[m].name} ${year}` : String(day));
          }
        });
      }
      eraTicks();
    } else if (months.length && monthPx >= MIN_TICK_PX * 0.8) {
      const starts = monthStarts(this.calendar);
      for (let y = Math.floor(from); y <= to && ticks.length < 400; y++) {
        starts.forEach((at, m) => {
          const date = positionToDate(this.calendar, y + 0.0001, "year");
          add(y + at, m === 0 ? `${months[0].name} ${formatDate(this.calendar, date)}` : months[m].name);
        });
      }
      eraTicks();
    } else {
      const n = step(this.view.k);
      eraTicks();
      for (const span of eraSpans(this.calendar, to + 1)) {
        if (span.end < from || span.start > to) continue;
        const { era } = span;
        // Ticks at era-local years that are multiples of the step read naturally
        // ("300 SA"). Offsets count years from the era's start.
        const firstOffset = Math.max(0, Math.floor(from - span.start));
        const lastOffset = Math.min(span.end - span.start - 1, Math.ceil(to - span.start));
        const down = era.counts === "down" && era.length;
        const yearAt = (offset) => (down ? era.length - offset : offset + 1);
        const [low, high] = [yearAt(firstOffset), yearAt(lastOffset)].sort((a, b) => a - b);
        for (let year = Math.ceil(low / n) * n; year <= high && ticks.length < 300; year += n) {
          const offset = down ? era.length - year : year - 1;
          add(span.start + offset, formatDate(this.calendar, { era: era.id, year }));
        }
      }
    }
    return ticks;
  }

  drawStage() {
    const hadFocus = this.canvas.contains(document.activeElement) ? document.activeElement.dataset.key : null;
    if (!this.items.some((i) => i.key === this.current)) this.current = this.items[0]?.key || "";

    // Lay out: labels above (by screen width, so they reflow with zoom), spans
    // below (by date, so their rows hold steady).
    const own = this.items.filter((i) => !i.sceneRef);
    const points = stackLabels(own.filter((i) => i.end == null).map((item) => ({
      item, x: this.pxOf(item.start), width: pillWidth(item.label, item.look),
    })));
    const spans = stackSpans(own.filter((i) => i.end != null).map((item) => ({ item, start: item.start, end: item.end })));
    const tiers = points.reduce((most, p) => Math.max(most, p.tier + 1), 0);
    const rows = spans.reduce((most, s) => Math.max(most, s.row + 1), 0);
    const lanes = this.sceneLanes();
    const above = tiers ? STEM + PILL_H + (tiers - 1) * TIER_H + 16 : 40;
    const lanesHeight = lanes.reduce((sum, lane) => sum + LANE_HEAD + lane.rows * (SCENE_H + SCENE_GAP) + 10, 0);
    const blocks = this.overlayBlocks();
    const overlaysHeight = blocks.reduce((sum, block) => sum + block.height, 0);
    const below = TICK_ROW + (rows ? rows * (BAR_H + BAR_GAP) + 16 : 0) + lanesHeight + overlaysHeight;
    // The line sits a little above the middle unless the labels need more room.
    const height = this.stage.clientHeight;
    const axisY = Math.max(above, Math.round(height * 0.42));
    this.axisY = axisY;
    this.canvas.style.height = `${Math.max(axisY + below, height)}px`;
    // What's drawn: boxes that reach into the stage's visible part, plus a margin.
    // The entry with the Tab stop (or the focus) always is, wherever it sits.
    const scrollTop = this.stage.scrollTop;
    const marginY = Math.max(WINDOW_Y, height);
    const marginX = Math.max(WINDOW_X, Math.round(this.width / 2));
    this.window = { scrollTop, marginY };
    const inWindow = (item, left, width, top, boxHeight) => item.key === this.current || item.key === hadFocus
      || (left < this.width + marginX && left + width > -marginX && top < scrollTop + height + marginY && top + boxHeight > scrollTop - marginY);

    // The canvas, back to front: the line; its caps (a layer that slides with a
    // pan); the ticks; the scene lanes' names; the entries (the other sliding
    // layer); the overlays; and the note shown when there's nothing dated.
    const line = h("div", { class: "tla-line", style: { top: `${axisY}px` }, "aria-hidden": "true" });
    const caps = [];
    if (this.items.length) {
      const [from, to] = this.extent();
      for (const pos of new Set([from, to])) {
        caps.push(h("span", { class: "tla-cap", style: { left: `${this.pxOf(pos)}px`, top: `${axisY}px` }, "aria-hidden": "true" }));
      }
    }
    this.capLayer = h("div", { class: "tla-slide" }, caps);
    this.tickEls = this.tickNodes();

    this.itemEls = new Map();
    this.spanEls = [];  // the bars drawn: their names follow the view's edges
    const nodes = [];
    const heads = [];
    const button = (item, props, children) => {
      const el = h("button", {
        type: "button",
        tabindex: item.key === this.current ? "0" : "-1",
        dataset: { key: item.key },
        title: `${item.label} · ${item.when}${item.place ? ` · at ${item.place}` : ""}`,
        "aria-label": `${item.label}, ${item.when}${item.place ? `, at ${item.place}` : ""}${item.entry?.lane ? `, lane ${item.entry.lane}` : ""}${item.card ? ", from the card" : ""}${item.sceneRef ? `, a scene in ${item.sceneRef.plan.title}` : ""}`,
        ...props,
      }, children);
      this.itemEls.set(item.key, el);
      return el;
    };

    // Above: a pill on a stem down to a dot on the line, all one button. Higher
    // tiers go first, so lower pills sit on top of the stems rising past them.
    for (const { item, x, width, tier } of [...points].sort((a, b) => b.tier - a.tier)) {
      const lift = STEM + tier * TIER_H;
      const top = axisY - lift - PILL_H;
      if (!inWindow(item, x - width / 2, width, top, lift + PILL_H + 5)) continue;
      nodes.push(button(item, {
        class: `tla-item tla-point${item.card ? " is-card" : ""}${item.entry?.start?.approx ? " is-approx" : ""}`,
        style: { left: `${x - width / 2}px`, top: `${top}px`, width: `${width}px`, height: `${lift + PILL_H + 5}px`, ...item.look?.tone },
        dataset: { key: item.key, left: String(x - width / 2) },
      }, [
        h("span", { class: "tla-pill" }, item.look ? h("span", { class: "tla-pill-icon" }, item.look.icon()) : null, h("span", { class: "tla-pill-text" }, item.label)),
        h("span", { class: "tla-stem" }),
        h("span", { class: "tla-dot" }),
      ]));
    }

    // Below: span bars, row by row under the tick labels.
    for (const { item, row } of spans) {
      const left = this.pxOf(item.start);
      const width = Math.max(this.pxOf(item.end) - left, 8);
      if (!inWindow(item, left, width, axisY + TICK_ROW + row * (BAR_H + BAR_GAP), BAR_H)) continue;
      const fit = this.spanFit(left, width);
      const text = h("span", { class: "tla-span-text", style: { left: `${fit.hiddenLeft}px`, right: `${fit.hiddenRight}px` } }, item.label);
      const el = button(item, {
        // Too narrow for its name: the bar alone (the name is in its tooltip and label).
        class: `tla-item tla-span${item.entry?.start?.approx ? " is-approx" : ""}${fit.narrow ? " is-narrow" : ""}${item.look ? " has-tone" : ""}`,
        style: { left: `${left}px`, top: `${axisY + TICK_ROW + row * (BAR_H + BAR_GAP)}px`, width: `${width}px`, ...item.look?.tone },
        dataset: { key: item.key, left: String(left), width: String(width) },
      }, [
        h("span", { class: "tla-handle is-start", dataset: { handle: "start" } }),
        text,
        h("span", { class: "tla-handle is-end", dataset: { handle: "end" } }),
      ]);
      this.spanEls.push({ el, text, left, width });
      nodes.push(el);
    }

    // Scene lanes: each plan's name, then its scenes in rows.
    let laneTop = axisY + TICK_ROW + (rows ? rows * (BAR_H + BAR_GAP) + 16 : 0);
    for (const lane of lanes) {
      heads.push(h("div", { class: "tla-lane-head", style: { top: `${laneTop}px` }, "aria-hidden": "true" },
        h("span", { class: "tla-lane-name" }, `Scenes · ${lane.plan.title}`)));
      for (const { item, left, width, row } of lane.placed) {
        if (!inWindow(item, left, width, laneTop + LANE_HEAD + row * (SCENE_H + SCENE_GAP), SCENE_H)) continue;
        nodes.push(button(item, {
          class: `tla-item tla-scene${item.end != null ? " is-span" : ""}${item.sceneRef.scene.start?.approx ? " is-approx" : ""}`,
          style: { left: `${left}px`, top: `${laneTop + LANE_HEAD + row * (SCENE_H + SCENE_GAP)}px`, width: `${width}px` },
        }, [h("span", { class: "tla-scene-dot", "aria-hidden": "true" }), h("span", { class: "tla-scene-text" }, item.label)]));
      }
      laneTop += LANE_HEAD + lane.rows * (SCENE_H + SCENE_GAP) + 10;
    }
    this.itemLayer = h("div", { class: "tla-slide" }, nodes);
    this.overlayBlocksDrawn = { blocks, top: laneTop };
    this.overlayEls = [];
    this.drawOverlays(this.overlayEls, blocks, laneTop);

    const empty = own.length ? null : h("p", { class: "tla-empty", style: { top: `${axisY + TICK_ROW}px` } },
      this.mode === "sequence" ? "No entries yet." : "Nothing dated to show yet. Click the line to add an entry at that date.");
    this.canvas.replaceChildren(...[line, this.capLayer, ...this.tickEls, ...heads, this.itemLayer, ...this.overlayEls, empty].filter(Boolean));
    // What this drawing was made for: a pan within marginX of it only slides it.
    this.drawn = { x: this.view.x, k: this.view.k, size: this.sizeKey(), items: this.items, marginX, scrollTop };
    this.ghost.hidden = true;  // stale after a pan or zoom; the next pointer move shows it again
    this.placeDraft();
    this.placeCursor();
    // Focus goes back to the same entry; that isn't the user moving to it, so the
    // view stays where it is (see reveal).
    if (hadFocus) this.restoreFocus(hadFocus);
  }

  tickNodes() {
    return this.tickMarks().map((tick) => h("div", { class: `tla-tick${tick.era ? " is-era" : ""}`, style: { left: `${tick.px}px`, top: `${this.axisY}px` }, "aria-hidden": "true" },
      tick.px >= 0 ? h("span", { class: "tla-tick-label" }, tick.era ? [h("strong", {}, tick.era), h("br"), tick.label] : tick.label) : null));
  }

  // How much of a bar is on screen: its name stays within that part, and a part
  // too narrow for a name shows the bar alone.
  spanFit(left, width) {
    const hiddenLeft = Math.max(0, -left);
    const hiddenRight = Math.max(0, left + width - this.width);
    return { hiddenLeft, hiddenRight, narrow: width - hiddenLeft - hiddenRight < 56 };
  }

  // The view moved sideways within the margin of the last full drawing: slide the
  // entries and caps to where a full drawing would put them, and draw again only
  // what depends on the view's edges (the ticks, the overlays, bars' names).
  shiftStage() {
    const shift = this.view.x - this.drawn.x;
    const transform = shift ? `translateX(${shift}px)` : "";
    this.capLayer.style.transform = transform;
    this.itemLayer.style.transform = transform;
    for (const { el, text, left, width } of this.spanEls) {
      const fit = this.spanFit(left + shift, width);
      text.style.left = `${fit.hiddenLeft}px`;
      text.style.right = `${fit.hiddenRight}px`;
      el.classList.toggle("is-narrow", fit.narrow);
    }
    // Ticks sit just after the caps' layer; overlays just after the entries'.
    const swap = (old, fresh, layer) => {
      for (const el of old) el.remove();
      const before = layer.nextSibling;
      for (const el of fresh) this.canvas.insertBefore(el, before);
      return fresh;
    };
    this.tickEls = swap(this.tickEls, this.tickNodes(), this.capLayer);
    const fresh = [];
    this.drawOverlays(fresh, this.overlayBlocksDrawn.blocks, this.overlayBlocksDrawn.top);
    this.overlayEls = swap(this.overlayEls, fresh, this.itemLayer);
    this.ghost.hidden = true;
    this.placeDraft();
    this.placeCursor();
  }

  // --- overlays (S5) ---

  // Each followed card's block: its location bands packed into rows (overlapping
  // bands, two places at once, take separate rows), and the block's height.
  overlayBlocks() {
    const o = this.overlays;
    if (!o?.cards?.length || (!o.ages && !o.locations && !o.checks)) return [];
    return o.cards.map((card) => {
      const rowsEnd = [];
      const placed = (o.locations ? card.bands : []).map((band) => {
        let row = rowsEnd.findIndex((end) => end <= band.from);
        if (row < 0) row = rowsEnd.push(-Infinity) - 1;
        rowsEnd[row] = band.to;
        return { band, row };
      });
      const bandRows = o.locations ? Math.max(1, rowsEnd.length) : 0;
      return { card, placed, bandRows, height: OV_NAME + (o.ages ? OV_LIFE + 4 : 0) + bandRows * OV_BAND + OV_GAP };
    });
  }

  drawOverlays(nodes, blocks, top) {
    if (!blocks.length) return;
    const o = this.overlays;
    const from = this.posAt(-40);
    const to = this.posAt(this.width + 40);
    const clip = (a, b) => [Math.max(this.pxOf(Math.max(a, from)), -40), Math.min(this.pxOf(Math.min(b, to)), this.width + 40)];
    let y = top;
    for (const { card, placed, bandRows, height } of blocks) {
      nodes.push(h("div", { class: "tla-ov-row", style: { top: `${y}px`, height: `${height - OV_GAP}px`, ...card.tone }, dataset: { card: card.id } },
        h("span", { class: "tla-ov-name" }, card.icon?.(), card.title)));
      let rowTop = y + OV_NAME;
      if (o.ages) {
        const life = card.life;
        if (life.from == null) {
          nodes.push(h("span", { class: "tla-ov-note", style: { top: `${rowTop}px` } }, "age unknown"));
        } else if (life.from < to && life.to > from) {
          const [left, right] = clip(life.from, life.to);
          nodes.push(h("span", { class: `tla-life${life.approx ? " is-approx" : ""}${life.to === Infinity ? " is-open" : ""}`,
            style: { left: `${left}px`, top: `${rowTop + 6}px`, width: `${Math.max(right - left, 2)}px`, ...card.tone }, "aria-hidden": "true" }));
          // Age ticks: every n years from the birth, n chosen so they sit well apart.
          const step = AGE_STEPS.find((n) => n * this.view.k >= MIN_AGE_PX) || AGE_STEPS.at(-1);
          const first = Math.max(step, Math.ceil((from - life.from) / step) * step);
          for (let age = first; life.from + age <= Math.min(to, life.to); age += step) {
            nodes.push(h("span", { class: "tla-age-tick", style: { left: `${this.pxOf(life.from + age)}px`, top: `${rowTop}px` }, "aria-hidden": "true" },
              h("span", { class: "tla-age-label" }, `${life.approx ? "c. " : ""}${age}`)));
            if (age > 100000) break;
          }
        }
        rowTop += OV_LIFE + 4;
      }
      if (o.locations) {
        if (!placed.length) nodes.push(h("span", { class: "tla-ov-note", style: { top: `${rowTop + 4}px` } }, "no place known"));
        for (const { band, row } of placed) {
          if (band.to <= from || band.from >= to) continue;
          const [left, right] = clip(band.from, band.to);
          const place = band.place || {};
          nodes.push(h("span", {
            class: `tla-band${band.assumed ? " is-assumed" : ""} is-tint-${band.tint}`,
            style: { left: `${left}px`, top: `${rowTop + row * OV_BAND}px`, width: `${Math.max(right - left, 3)}px`, ...place.tone },
            title: `${card.title}: ${band.assumed ? "assumed in" : "in"} ${place.title}`, "aria-hidden": "true",
          }, h("span", { class: "tla-band-text" }, place.icon?.(), band.assumed ? `assumed: ${place.title}` : place.title)));
        }
        rowTop += bandRows * OV_BAND;
      }
      // Checks: a marker where each flag starts (filled: definite; outlined: possible).
      for (const flag of o.checks ? card.flags : []) {
        if (flag.at < from || flag.at > to) continue;
        const marker = h("button", { type: "button", class: `tla-flag is-${flag.certainty}`, tabindex: "-1",
          style: { left: `${this.pxOf(flag.at)}px`, top: `${y + 4}px` }, title: flag.text, "aria-label": flag.text, dataset: { flag: flag.key } });
        marker.addEventListener("click", () => this.onFlag?.(flag.key));
        nodes.push(marker);
      }
      y += height;
    }
  }

  // --- the date cursor ---

  // Show the cursor at a position on the time line (null hides it), and say
  // what it reads (valuetext: its date; the view announces the readout).
  setCursor(pos, valueText = "") {
    this.cursor = pos;
    this.cursorEl.hidden = pos == null || this.mode === "sequence";
    if (valueText) this.cursorHandle.setAttribute("aria-valuetext", valueText);
    this.placeCursor();
  }

  placeCursor() {
    if (this.cursor == null || !this.view || this.cursorEl.hidden) return;
    const px = this.pxOf(this.cursor);
    this.cursorEl.style.left = `${px}px`;
    this.cursorLine.style.height = `${this.canvas.offsetHeight}px`;
    this.cursorEl.classList.toggle("is-offscreen", px < 0 || px > this.width);
  }

  // Move the cursor by `steps` of the zoom's unit (year, month or day), from where
  // it is; a new date goes out through onCursor.
  stepCursor(steps) {
    const unit = this.resolution();
    const date = positionToDate(this.calendar, this.cursor + 1e-6, unit);
    if (!date) return;
    const next = { ...date };
    if (unit === "year") {
      const pos = position(this.calendar, date) + steps;
      Object.assign(next, positionToDate(this.calendar, pos + 1e-6, "year"));
    } else {
      const total = (this.calendar.months || []).reduce((s, m) => s + m.days, 0);
      const size = unit === "day" ? 1 / total : null;
      if (size) {
        Object.assign(next, positionToDate(this.calendar, position(this.calendar, date) + steps * size + 1e-6, "day"));
      } else {
        // A month at a time, across years.
        let { month } = date;
        let pos = position(this.calendar, { era: date.era, year: date.year });
        month += steps;
        const count = this.calendar.months.length;
        pos += Math.floor((month - 1) / count);
        month = ((month - 1) % count + count) % count + 1;
        Object.assign(next, positionToDate(this.calendar, pos + 1e-6, "year"), { month });
      }
    }
    this.moveCursorTo(next);
  }

  moveCursorTo(date) {
    const pos = position(this.calendar, date);
    if (pos == null) return;
    this.cursor = pos;
    this.placeCursor();
    if (pos < this.posAt(REVEAL_MARGIN / 2) || pos > this.posAt(this.width - REVEAL_MARGIN / 2)) {
      this.setView({ ...this.view, x: this.width / 2 - pos * this.view.k });
    }
    this.onCursor?.(date);
  }

  bindCursor() {
    this.cursorHandle.addEventListener("keydown", (event) => {
      const steps = { ArrowRight: 1, ArrowLeft: -1, ArrowUp: 1, ArrowDown: -1, PageUp: 10, PageDown: -10 }[event.key];
      if (steps !== undefined) {
        event.preventDefault();
        event.stopPropagation();
        this.stepCursor(event.shiftKey ? steps * 10 : steps);
      } else if (event.key === "Home" || event.key === "End") {
        event.preventDefault();
        event.stopPropagation();
        const [from, to] = this.extent();
        this.moveCursorTo(positionToDate(this.calendar, (event.key === "Home" ? from : to) + 1e-6, this.resolution()));
      }
    });
    this.cursorHandle.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      event.stopPropagation();
      this.cursorHandle.focus({ preventScroll: true });
      const rect = this.body.getBoundingClientRect();
      const move = (e) => {
        const date = positionToDate(this.calendar, this.posAt(e.clientX - rect.left), this.resolution());
        if (date) this.moveCursorTo(date);
      };
      const up = () => {
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", up);
        this.cursorEl.classList.remove("is-dragging");
      };
      this.cursorEl.classList.add("is-dragging");
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
    });
  }

  // The scene lanes in view: per plan, its dated scenes packed into rows by
  // screen position (a pill as wide as its label, or as its span when wider).
  sceneLanes() {
    const byPlan = new Map();
    for (const item of this.items) {
      if (!item.sceneRef) continue;
      const { plan } = item.sceneRef;
      if (!byPlan.has(plan.id)) byPlan.set(plan.id, { plan, items: [] });
      byPlan.get(plan.id).items.push(item);
    }
    return [...byPlan.values()].map((lane) => {
      const rowsEnd = [];
      const placed = lane.items.map((item) => {
        const left = this.pxOf(item.start);
        const span = item.end != null ? this.pxOf(item.end) - left : 0;
        return { item, left, width: Math.max(span, pillWidth(item.label, false) - 4) };
      }).sort((a, b) => a.left - b.left);
      for (const entry of placed) {
        let row = rowsEnd.findIndex((end) => end + 6 <= entry.left);
        if (row < 0) row = rowsEnd.push(-Infinity) - 1;
        rowsEnd[row] = entry.left + entry.width;
        entry.row = row;
      }
      return { plan: lane.plan, placed, rows: rowsEnd.length };
    });
  }

  restoreFocus(key) {
    this.restoring = true;
    try {
      this.itemEls.get(key)?.focus({ preventScroll: true });
    } finally {
      this.restoring = false;
    }
  }

  // The entries wholly before the view and those starting after it. Both come
  // from the sorted list: those after are its tail; those before are among the
  // entries that start before the view (a span among them may still reach in).
  offscreen() {
    const from = this.posAt(0);
    const to = this.posAt(this.width);
    let after = this.firstFrom(to);
    while (after < this.items.length && this.items[after].start <= to) after += 1;
    const startsBefore = this.firstFrom(from);
    // Up to here every entry has ended before the view (endsBy never goes down).
    let low = 0;
    let high = startsBefore;
    while (low < high) {
      const mid = (low + high) >> 1;
      if (this.endsBy[mid] < from) low = mid + 1;
      else high = mid;
    }
    const before = this.items.slice(0, low);
    for (let i = low; i < startsBefore; i += 1) {
      const item = this.items[i];
      if ((item.end ?? item.start) < from) before.push(item);
    }
    return { before, after: this.items.slice(after) };
  }

  drawEdges() {
    const { before, after } = this.offscreen();
    this.earlier.hidden = !before.length;
    this.later.hidden = !after.length;
    this.earlier.textContent = `← ${before.length} earlier`;
    this.later.textContent = `${after.length} later →`;
    this.earlier.setAttribute("aria-label", `Go to the nearest earlier entry (${before.length} earlier)`);
    this.later.setAttribute("aria-label", `Go to the nearest later entry (${after.length} later)`);
  }

  // Bring the nearest off-screen entry in that direction into view, at a third in.
  jump(direction) {
    const { before, after } = this.offscreen();
    const target = direction < 0 ? before.at(-1) : after[0];
    if (!target) return;
    this.setView({ ...this.view, x: this.width / 3 - target.start * this.view.k });
    this.elFor(target.key)?.focus();  // (scrolls the stacks to it when it's above or below)
  }

  // An entry's element, drawing it first when it's out of view: it becomes the
  // Tab stop, which is always drawn.
  elFor(key) {
    if (!this.itemEls?.has(key) && this.byKey?.has(key) && this.view) {
      this.current = key;
      this.drawStage();
    }
    return this.itemEls?.get(key) || null;
  }

  drawUndated() {
    const list = this.undatedEntries || [];
    const scenes = this.undatedScenes || [];
    this.undated.hidden = !list.length && !scenes.length;
    // "Undated" heads the entries without a date (and, as before S4, stays in the
    // tray while it's hidden); a timeline showing only undated scenes doesn't need it.
    const parts = list.length || !scenes.length ? [h("span", { class: "tla-undated-title" }, "Undated"), ...list.map((entry) => {
      const button = h("button", { type: "button", class: "chip tla-undated-item", dataset: { entry: entry.id } }, entry.title);
      button.addEventListener("click", () => this.onEdit(entry));
      return button;
    })] : [];
    if (scenes.length) {
      // Kept folded: a plan can hold many scenes without dates.
      const open = this.undated.querySelector("details.tla-undated-scenes")?.open || false;
      const details = h("details", { class: "tla-undated-scenes" },
        h("summary", {}, `Undated scenes (${scenes.length})`),
        h("span", { class: "tla-undated-list" }, scenes.map((ref) => {
          const button = h("button", { type: "button", class: "chip tla-undated-item", title: `A scene in ${ref.plan.title}`, dataset: { scene: ref.scene.id } },
            `${ref.number} ${ref.scene.title || "Untitled scene"}`);
          button.addEventListener("click", (event) => this.onOpenScene?.(ref, event));
          return button;
        })));
      details.open = open;
      parts.push(details);
    }
    this.undated.replaceChildren(...parts);
  }

  // --- clicking the line ---

  // The date a click at screen x would create, snapped to the zoom's unit (the
  // same unit dragging uses). Built only from the existing conversions, run in
  // reverse: px -> position (posAt) -> date (positionToDate), and date ->
  // position (position) -> px (pxOf) to draw it. Of the unit under the pointer
  // and the next one, the one whose dot would be nearer wins. Null outside the
  // calendar (before the first era, or past the end of a last era with a length).
  snapAt(px) {
    const cursor = this.posAt(px);
    const spans = eraSpans(this.calendar, cursor + 1);
    const last = spans.at(-1);
    if (!spans.length || cursor < 0 || (last.era.length && cursor >= last.end)) return null;
    const resolution = this.resolution();
    const here = positionToDate(this.calendar, cursor, resolution);
    const start = position(this.calendar, here);
    const months = this.calendar.months || [];
    const days = months.reduce((sum, m) => sum + m.days, 0);
    const step = resolution === "year" ? 1 : resolution === "month" ? months[here.month - 1].days / days : 1 / days;
    const candidates = [{ date: here, pos: start }];
    if (!last.era.length || start + step < last.end) {
      const next = positionToDate(this.calendar, start + step + 1e-9, resolution);
      candidates.push({ date: next, pos: position(this.calendar, next) });
    }
    const best = candidates.reduce((a, b) => (Math.abs(this.pxOf(b.pos) - px) < Math.abs(this.pxOf(a.pos) - px) ? b : a));
    return { ...best, px: this.pxOf(best.pos) };
  }

  // Where on the line an event is, or null when it isn't on an empty stretch of it:
  // within LINE_HIT of the line, not on an entry or a button, and not within
  // DOT_CLEAR of an existing dot (the dot takes those clicks).
  lineHit(event) {
    if (this.mode !== "dated" || !this.view || this.axisY == null) return null;
    if (event.target.closest(".tla-item, .tla-edge, .tla-draft")) return null;
    const y = event.clientY - this.canvas.getBoundingClientRect().top;
    if (Math.abs(y - this.axisY) > LINE_HIT) return null;
    const x = event.clientX - this.body.getBoundingClientRect().left;
    // A dot within DOT_CLEAR of the pointer: only entries starting that near.
    for (let i = this.firstFrom(this.posAt(x - DOT_CLEAR - 1)); i < this.items.length; i += 1) {
      const item = this.items[i];
      if (this.pxOf(item.start) - x >= DOT_CLEAR) break;
      if (item.end == null && Math.abs(this.pxOf(item.start) - x) < DOT_CLEAR) return null;
    }
    return this.snapAt(x);
  }

  hover(event) {
    const at = event.buttons || this.draft ? null : this.lineHit(event);
    this.body.classList.toggle("is-over-line", Boolean(at));
    this.ghost.hidden = !at;
    if (!at) return;
    this.ghost.style.left = `${at.px}px`;
    this.ghost.style.top = `${this.axisY}px`;
    this.ghostLabel.textContent = formatDate(this.calendar, at.date);
  }

  // A dot on the line for an entry being started there, with the popover the
  // timeline view fills (`content`). Nothing is saved until the view says so.
  showDraft(at, content) {
    this.draft = { pos: at.pos, date: at.date };
    this.popover.replaceChildren(content);
    this.draftEl.hidden = false;
    this.ghost.hidden = true;
    this.body.classList.remove("is-over-line");
    this.placeDraft();
  }

  hideDraft() {
    this.draft = null;
    this.draftEl.hidden = true;
    this.popover.replaceChildren();
  }

  // The draft dot follows pans and zooms; its popover sits above the line (below
  // when there's no room) and stays inside the axis sideways.
  placeDraft() {
    if (!this.draft || this.axisY == null) return;
    const px = this.pxOf(this.draft.pos);
    Object.assign(this.draftEl.style, { left: `${px}px`, top: `${this.axisY}px` });
    const width = this.popover.offsetWidth || 300;
    const left = Math.min(Math.max(-width / 2, 8 - px), this.width - 8 - px - width);
    const above = this.axisY > (this.popover.offsetHeight || 200) + 24;
    Object.assign(this.popover.style, { left: `${left}px`, top: above ? "" : "16px", bottom: above ? "16px" : "" });
  }

  // --- interaction ---

  itemFor(el) {
    return this.items[this.byKey.get(el?.dataset.key)] || null;
  }

  bind() {
    const body = this.body;
    // The entry popover is part of the axis but works like a form: its pointer,
    // wheel and key events are its own.
    const inPopover = (event) => Boolean(event.target.closest?.(".tla-draft"));
    body.addEventListener("wheel", (event) => {
      if (inPopover(event)) return;
      const rect = body.getBoundingClientRect();
      if (event.ctrlKey || event.metaKey) {
        event.preventDefault();
        this.zoomBy(Math.exp(-event.deltaY * 0.0025), event.clientX - rect.left);
        return;
      }
      // Sideways scrolling pans; plain wheel pans too unless the stacks need to scroll.
      const canScroll = this.stage.scrollHeight > this.stage.clientHeight;
      const dx = event.shiftKey ? event.deltaY || event.deltaX : event.deltaX || (canScroll ? 0 : event.deltaY);
      if (!dx) return;
      event.preventDefault();
      this.setView({ ...this.view, x: this.view.x - dx });
    }, { passive: false });

    body.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || !this.view || inPopover(event)) return;
      const el = this.readOnly ? null : event.target.closest(".tla-item");
      const item = this.itemFor(el);
      const handle = event.target.closest("[data-handle]")?.dataset.handle || null;
      // A press on an empty stretch of the line. A click that just closed an open
      // entry popover (clicking away) doesn't start another.
      const lineAt = !item && !this.readOnly && !this.ignoreLineClick && !event.shiftKey && !event.ctrlKey && !event.metaKey && !event.altKey ? this.lineHit(event) : null;
      this.ignoreLineClick = false;
      this.suppressClick = false;
      const startX = event.clientX;
      const origin = { ...this.view };
      let dragging = false;
      const move = (moveEvent) => {
        const dx = moveEvent.clientX - startX;
        if (!dragging && Math.abs(dx) < DRAG_SLOP) return;
        if (!dragging) {
          dragging = true;
          body.classList.add(item ? "is-dragging-item" : "is-panning");
        }
        if (!item) {
          this.setView({ ...origin, x: origin.x + dx }, { quiet: true });
        } else if (item.entry) {
          this.preview(el, handle, dx);
        }
      };
      const end = (upEvent) => {
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", end);
        window.removeEventListener("pointercancel", end);
        body.classList.remove("is-dragging-item", "is-panning");
        if (!dragging) {
          if (lineAt) this.onLineClick?.(lineAt);
          return;
        }
        if (!item) {
          this.onViewChange?.(this.view);
          return;
        }
        this.suppressClick = true;  // the click that ends a drag isn't a click on the entry
        // That click comes at once, if at all: released off the entry, there is none,
        // and the flag must not wait for (and swallow) a later Enter on some entry.
        setTimeout(() => { this.suppressClick = false; }, 0);
        if (item.entry) this.commitDrag(item, handle, upEvent.clientX - startX);
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", end);
      window.addEventListener("pointercancel", end);
    });

    this.canvas.addEventListener("click", (event) => {
      const el = event.target.closest(".tla-item");
      if (!el) return;
      if (this.suppressClick) {
        this.suppressClick = false;
        return;
      }
      this.activate(this.itemFor(el), event);
    });
    body.addEventListener("pointermove", (event) => this.hover(event));
    body.addEventListener("pointerleave", () => {
      this.ghost.hidden = true;
      body.classList.remove("is-over-line");
    });
    body.addEventListener("dblclick", (event) => {
      if (this.readOnly || event.target.closest(".tla-item, .tla-edge, .tla-draft") || this.mode === "sequence") return;
      // On the line, a click already started an entry there.
      const y = event.clientY - this.canvas.getBoundingClientRect().top;
      if (this.axisY != null && Math.abs(y - this.axisY) <= LINE_HIT) return;
      const rect = body.getBoundingClientRect();
      this.onAdd?.(positionToDate(this.calendar, this.posAt(event.clientX - rect.left), this.resolution()));
    });
    this.canvas.addEventListener("focusin", (event) => {
      const key = event.target.closest(".tla-item")?.dataset.key;
      if (!key) return;
      this.itemEls.get(this.current)?.setAttribute("tabindex", "-1");
      this.current = key;
      event.target.setAttribute("tabindex", "0");
      if (!this.restoring && event.target.matches(":focus-visible")) this.reveal(this.itemFor(event.target));
    });
    body.addEventListener("keydown", (event) => {
      if (inPopover(event)) return;
      const el = event.target.closest(".tla-item");
      const index = this.byKey.get(el?.dataset.key) ?? -1;
      let next = null;
      if (event.key === "ArrowRight" && index >= 0) next = this.items[index + 1];
      else if (event.key === "ArrowLeft" && index >= 0) next = this.items[index - 1];
      else if (event.key === "Home" && index >= 0) next = this.items[0];
      else if (event.key === "End" && index >= 0) next = this.items.at(-1);
      else if (event.key === "+" || event.key === "=") this.zoomBy(1.5);
      else if (event.key === "-") this.zoomBy(1 / 1.5);
      else if (event.key === "0") this.fit();
      else return;
      event.preventDefault();
      if (next) this.elFor(next.key)?.focus();
    });
  }

  activate(item, event) {
    if (!item) return;
    if (item.card) this.onOpenCard(item.card.card_id);
    else if (item.sceneRef) this.onOpenScene?.(item.sceneRef, event);
    else if (!this.readOnly) this.onEdit(item.entry);
    else if (item.entry?.card_id) this.onOpenCard(item.entry.card_id);
  }

  // Keep a keyboard-focused entry on screen. The margin is inside fit's padding,
  // so moving through a fitted timeline never shifts it.
  reveal(item) {
    if (!item) return;
    const px = this.pxOf(item.start);
    if (px > REVEAL_MARGIN && px < this.width - REVEAL_MARGIN) return;
    this.setView({ ...this.view, x: this.view.x + (this.width / 3 - px) });
  }

  // While dragging: slide the element (or stretch a bar) without redrawing.
  preview(el, handle, dx) {
    const left = Number(el.dataset.left);
    const width = Number(el.dataset.width);
    if (handle === "end") {
      el.style.width = `${Math.max(width + dx, 8)}px`;
    } else if (handle === "start") {
      el.style.left = `${left + Math.min(dx, width - 8)}px`;
      el.style.width = `${Math.max(width - dx, 8)}px`;
    } else {
      el.style.left = `${left + dx}px`;
    }
  }

  commitDrag(item, handle, dx) {
    const shift = dx / this.view.k;
    if (this.mode === "sequence") {
      this.onReorder?.(item.entry, Math.max(0, Math.round(item.start + shift)));
      return;
    }
    const resolution = this.resolution();
    const at = (pos) => {
      const date = positionToDate(this.calendar, pos, resolution);
      return item.entry.start?.approx ? { ...date, approx: true } : date;
    };
    const changes = {};
    if (handle === "end") {
      changes.end = at(Math.max(item.end + shift, item.start));
    } else if (handle === "start") {
      changes.start = at(Math.min(item.start + shift, item.end));
    } else {
      changes.start = at(item.start + shift);
      if (item.end != null) changes.end = at(item.end + shift);
    }
    this.onMove?.(item.entry, changes);
    this.draw();  // the server's answer redraws it in its new place
  }

  focus() {
    (this.itemEls?.get(this.current) || this.body).focus?.();
  }

  // Make an entry the axis's Tab stop without focusing it (say, one just added).
  makeCurrent(key) {
    const el = this.elFor(key);
    if (!el) return;
    this.itemEls.get(this.current)?.setAttribute("tabindex", "-1");
    this.current = key;
    el.setAttribute("tabindex", "0");
  }

  // Focus one entry (say, after its dialog closes), bringing it into view.
  // False when it isn't on the axis (filtered out, or undated).
  focusKey(key) {
    const el = this.elFor(key);
    el?.focus();
    return Boolean(el);
  }

  destroy() {
    this.resizeObserver.disconnect();
    this.root.remove();
  }
}
