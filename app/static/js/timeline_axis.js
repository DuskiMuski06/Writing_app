// The horizontal timeline: one shared line across the view.
//
//   above the line   single-date entries (and cards' dates) as dots ON the line,
//                    each with a label pill floating above it on a short stem;
//                    labels that would collide lift to higher tiers
//   the line         ticks with date labels beneath; era starts are taller,
//                    named ticks
//   below the line   spans (entries with an end date) as pill-shaped bars,
//                    stacked by date so overlapping spans take separate rows
//
// The stacking rules live in timeline_layout.js. Dates become x as
// `x = view.x + position(calendar, date) * view.k` (calendar.js): view.k is px per
// year (per step on an order-only timeline), view.x where the time line's 0 sits.
// Everything is redrawn from scratch on each change, which is plenty fast for a
// few hundred entries and keeps the code simple.
//
// Mouse: drag the background to pan (wheel or Shift+wheel too), Ctrl+wheel to
// zoom at the pointer, drag a dot or a bar to move it, drag a bar's ends to
// resize it, double-click empty space to add an entry there. Keyboard: entries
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
const MIN_TICK_PX = 84;     // ticks at least this far apart
const DRAG_SLOP = 4;
const FIT_PAD = 150;        // fit leaves this much each side: labels are centred on their dots
const REVEAL_MARGIN = 120;  // a focused entry closer than this to an edge scrolls into view
const NICE = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000, 20000, 50000, 100000];

// A label pill's width, estimated from its text (an icon adds 20px).
const pillWidth = (text, icon) => Math.min(280, 24 + (icon ? 20 : 0) + text.length * 7.2);

export class TimelineAxis {
  constructor({ onEdit, onOpenCard, onAdd, onMove, onReorder, onViewChange }) {
    Object.assign(this, { onEdit, onOpenCard, onAdd, onMove, onReorder, onViewChange });
    this.uid = uid("axis-");
    this.items = [];
    this.view = null;
    this.current = "";

    this.canvas = h("div", { class: "tla-canvas" });
    this.stage = h("div", { class: "tla-stage" }, this.canvas);
    const helpId = `${this.uid}-help`;
    this.body = h("div", { class: "tla-body", role: "group", "aria-label": "Timeline", "aria-describedby": helpId },
      this.stage,
      h("p", { class: "visually-hidden", id: helpId },
        "Arrow keys move between entries in time order. Enter edits the entry. Plus and minus zoom, 0 shows the whole timeline."));
    // "← 2 earlier" / "5 later →": entries outside the view, one click away.
    this.earlier = h("button", { type: "button", class: "chip tla-edge is-left", hidden: true });
    this.later = h("button", { type: "button", class: "chip tla-edge is-right", hidden: true });
    this.earlier.addEventListener("click", () => this.jump(-1));
    this.later.addEventListener("click", () => this.jump(1));
    this.body.append(this.earlier, this.later);
    this.undated = h("div", { class: "tla-undated" });
    this.root = h("div", { class: "tla" }, this.body, this.undated);
    this.bind();
    this.resizeObserver = new ResizeObserver(() => {
      if (!this.calendar) return;  // no data yet
      if (!this.view) this.fit({ quiet: true });  // first sight (e.g. a pane that was hidden): not a change to save
      else this.draw();
    });
    this.resizeObserver.observe(this.body);
  }

  get width() {
    return this.body.clientWidth;
  }

  // --- data in ---

  // entries: the timeline's entries (already filtered); cardDates: [{card_id, label,
  // date}]; mode: "dated" | "sequence"; view: saved {x, k} or null. look(cardId)
  // gives a card's { icon: () => Node, tone } for its label, or null.
  update({ entries, cardDates, mode, calendar, view, titleOf, look }) {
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
    }
    this.items = items.sort((a, b) => a.start - b.start || a.label.localeCompare(b.label));
    this.undatedEntries = mode === "sequence" ? [] : entries.filter((e) => !e.start || position(calendar, e.start) == null);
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
    this.draw();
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

  resolution() {
    const months = this.calendar?.months?.length || 0;
    if (!months) return "year";
    const monthPx = this.view.k / months;
    return monthPx >= 120 ? "day" : monthPx >= 18 ? "month" : "year";
  }

  // --- drawing ---

  draw() {
    if (!this.view || !this.width || !this.calendar) return;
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
    const points = stackLabels(this.items.filter((i) => i.end == null).map((item) => ({
      item, x: this.pxOf(item.start), width: pillWidth(item.label, item.look),
    })));
    const spans = stackSpans(this.items.filter((i) => i.end != null).map((item) => ({ item, start: item.start, end: item.end })));
    const tiers = points.reduce((most, p) => Math.max(most, p.tier + 1), 0);
    const rows = spans.reduce((most, s) => Math.max(most, s.row + 1), 0);
    const above = tiers ? STEM + PILL_H + (tiers - 1) * TIER_H + 16 : 40;
    const below = TICK_ROW + (rows ? rows * (BAR_H + BAR_GAP) + 16 : 0);
    // The line sits a little above the middle unless the labels need more room.
    const height = this.stage.clientHeight;
    const axisY = Math.max(above, Math.round(height * 0.42));
    this.canvas.style.height = `${Math.max(axisY + below, height)}px`;

    const nodes = [];
    // The line, with caps where the timeline's entries begin and end.
    nodes.push(h("div", { class: "tla-line", style: { top: `${axisY}px` }, "aria-hidden": "true" }));
    if (this.items.length) {
      const [from, to] = this.extent();
      for (const pos of new Set([from, to])) {
        nodes.push(h("span", { class: "tla-cap", style: { left: `${this.pxOf(pos)}px`, top: `${axisY}px` }, "aria-hidden": "true" }));
      }
    }
    for (const tick of this.tickMarks()) {
      nodes.push(h("div", { class: `tla-tick${tick.era ? " is-era" : ""}`, style: { left: `${tick.px}px`, top: `${axisY}px` }, "aria-hidden": "true" },
        tick.px >= 0 ? h("span", { class: "tla-tick-label" }, tick.era ? [h("strong", {}, tick.era), h("br"), tick.label] : tick.label) : null));
    }

    this.itemEls = new Map();
    const button = (item, props, children) => {
      const el = h("button", {
        type: "button",
        tabindex: item.key === this.current ? "0" : "-1",
        dataset: { key: item.key },
        title: `${item.label} · ${item.when}`,
        "aria-label": `${item.label}, ${item.when}${item.entry?.lane ? `, lane ${item.entry.lane}` : ""}${item.card ? ", from the card" : ""}`,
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
      nodes.push(button(item, {
        class: `tla-item tla-point${item.card ? " is-card" : ""}${item.entry?.start?.approx ? " is-approx" : ""}`,
        style: { left: `${x - width / 2}px`, top: `${top}px`, width: `${width}px`, height: `${lift + PILL_H + 5}px`, "--tone": item.look?.tone || "" },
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
      // The name stays within the part of the bar that's on screen.
      const hiddenLeft = Math.max(0, -left);
      const hiddenRight = Math.max(0, left + width - this.width);
      const visible = width - hiddenLeft - hiddenRight;
      nodes.push(button(item, {
        // Too narrow for its name: the bar alone (the name is in its tooltip and label).
        class: `tla-item tla-span${item.entry?.start?.approx ? " is-approx" : ""}${visible < 56 ? " is-narrow" : ""}`,
        style: { left: `${left}px`, top: `${axisY + TICK_ROW + row * (BAR_H + BAR_GAP)}px`, width: `${width}px`, "--tone": item.look?.tone || "" },
        dataset: { key: item.key, left: String(left), width: String(width) },
      }, [
        h("span", { class: "tla-handle is-start", dataset: { handle: "start" } }),
        h("span", { class: "tla-span-text", style: { left: `${hiddenLeft}px`, right: `${hiddenRight}px` } }, item.label),
        h("span", { class: "tla-handle is-end", dataset: { handle: "end" } }),
      ]));
    }

    if (!this.items.length) {
      nodes.push(h("p", { class: "tla-empty", style: { top: `${axisY + TICK_ROW}px` } },
        this.mode === "sequence" ? "No entries yet." : "Nothing dated to show yet. Double-click here to add an entry at that date."));
    }
    this.canvas.replaceChildren(...nodes);
    // Focus goes back to the same entry; that isn't the user moving to it, so the
    // view stays where it is (see reveal).
    if (hadFocus) this.restoreFocus(hadFocus);
  }

  restoreFocus(key) {
    this.restoring = true;
    try {
      this.itemEls.get(key)?.focus({ preventScroll: true });
    } finally {
      this.restoring = false;
    }
  }

  offscreen() {
    const from = this.posAt(0);
    const to = this.posAt(this.width);
    return {
      before: this.items.filter((i) => (i.end ?? i.start) < from),
      after: this.items.filter((i) => i.start > to),
    };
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
    this.itemEls.get(target.key)?.focus({ preventScroll: true });
  }

  drawUndated() {
    const list = this.undatedEntries || [];
    this.undated.hidden = !list.length;
    this.undated.replaceChildren(h("span", { class: "tla-undated-title" }, "Undated"), ...list.map((entry) => {
      const button = h("button", { type: "button", class: "chip tla-undated-item" }, entry.title);
      button.addEventListener("click", () => this.onEdit(entry));
      return button;
    }));
  }

  // --- interaction ---

  itemFor(el) {
    return this.items.find((i) => i.key === el?.dataset.key) || null;
  }

  bind() {
    const body = this.body;
    body.addEventListener("wheel", (event) => {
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
      if (event.button !== 0 || !this.view) return;
      const el = event.target.closest(".tla-item");
      const item = this.itemFor(el);
      const handle = event.target.closest("[data-handle]")?.dataset.handle || null;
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
        } else if (!item.card) {
          this.preview(el, handle, dx);
        }
      };
      const end = (upEvent) => {
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", end);
        window.removeEventListener("pointercancel", end);
        body.classList.remove("is-dragging-item", "is-panning");
        if (!dragging) return;
        if (!item) {
          this.onViewChange?.(this.view);
          return;
        }
        this.suppressClick = true;  // the click that ends a drag isn't a click on the entry
        if (!item.card) this.commitDrag(item, handle, upEvent.clientX - startX);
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
      this.activate(this.itemFor(el));
    });
    body.addEventListener("dblclick", (event) => {
      if (event.target.closest(".tla-item, .tla-edge") || this.mode === "sequence") return;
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
      const el = event.target.closest(".tla-item");
      const index = this.items.findIndex((i) => i.key === el?.dataset.key);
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
      if (next) this.itemEls.get(next.key)?.focus();
    });
  }

  activate(item) {
    if (!item) return;
    if (item.card) this.onOpenCard(item.card.card_id);
    else this.onEdit(item.entry);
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
    const el = this.itemEls?.get(key);
    if (!el) return;
    this.itemEls.get(this.current)?.setAttribute("tabindex", "-1");
    this.current = key;
    el.setAttribute("tabindex", "0");
  }

  // Focus one entry (say, after its dialog closes), bringing it into view.
  // False when it isn't on the axis (filtered out, or undated).
  focusKey(key) {
    const el = this.itemEls?.get(key);
    el?.focus();
    return Boolean(el);
  }

  destroy() {
    this.resizeObserver.disconnect();
    this.root.remove();
  }
}
