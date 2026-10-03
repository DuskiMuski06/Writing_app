// The horizontal timeline: era bands and ticks along the top, entries below as
// points (a dot and a label) or spans (a bar), packed into rows so nothing
// overlaps, grouped by lane when entries have lanes.
//
// The view is { x, k }: x is where the time line's 0 sits on screen (px from the
// left of the axis), k is px per year (or per step on an order-only timeline).
// Everything is redrawn from scratch on each change, which is plenty fast for a
// few hundred entries and keeps the code simple.
//
// Mouse: drag the background to pan (wheel or Shift+wheel too), Ctrl+wheel to
// zoom at the pointer, drag an entry to move it, drag a span's ends to resize it,
// double-click empty space to add an entry there. Keyboard: entries are one Tab
// stop; arrows move through them in time order, Enter edits, + − 0 zoom and fit.
import { eraSpans, formatDate, monthStarts, position, positionToDate } from "./calendar.js";
import { h, uid } from "./dom.js";

const ROW_H = 30;
const LANE_GAP = 10;
const RULER_H = 56;
const MIN_TICK_PX = 84;     // ticks at least this far apart
const DRAG_SLOP = 4;
const NICE = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000, 20000, 50000, 100000];
const NO_LANE = "";

const labelWidth = (text) => Math.min(260, 10 + text.length * 7);

export class TimelineAxis {
  constructor({ onEdit, onOpenCard, onAdd, onMove, onReorder, onViewChange }) {
    Object.assign(this, { onEdit, onOpenCard, onAdd, onMove, onReorder, onViewChange });
    this.uid = uid("axis-");
    this.items = [];
    this.view = null;
    this.current = "";

    this.eras = h("div", { class: "tla-eras", "aria-hidden": "true" });
    this.ticks = h("div", { class: "tla-ticks", "aria-hidden": "true" });
    this.ruler = h("div", { class: "tla-ruler" }, this.eras, this.ticks);
    this.lanes = h("div", { class: "tla-lanes" });
    const helpId = `${this.uid}-help`;
    this.body = h("div", { class: "tla-body", role: "group", "aria-label": "Timeline", "aria-describedby": helpId },
      this.lanes,
      h("p", { class: "visually-hidden", id: helpId },
        "Arrow keys move between entries in time order. Enter edits the entry. Plus and minus zoom, 0 shows the whole timeline."));
    // "← 2 earlier" / "5 later →": entries outside the view, one click away.
    this.earlier = h("button", { type: "button", class: "chip tla-edge is-left", hidden: true });
    this.later = h("button", { type: "button", class: "chip tla-edge is-right", hidden: true });
    this.earlier.addEventListener("click", () => this.jump(-1));
    this.later.addEventListener("click", () => this.jump(1));
    this.body.append(this.earlier, this.later);
    this.undated = h("div", { class: "tla-undated" });
    this.root = h("div", { class: "tla" }, this.ruler, this.body, this.undated);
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
  // date, title, tone}]; mode: "dated" | "sequence"; view: saved {x, k} or null.
  update({ entries, cardDates, mode, calendar, view, titleOf }) {
    // Positions mean dates in one mode and steps in the other: on a switch, refit
    // (and save that, so the old mode's saved view isn't applied again).
    const switched = Boolean(this.mode) && mode !== this.mode;
    if (switched) this.view = null;
    this.calendar = calendar;
    this.mode = mode;
    const items = [];
    if (mode === "sequence") {
      entries.forEach((entry, index) => items.push({ key: entry.id, entry, start: index, end: null, label: entry.title, when: `${index + 1}.` }));
    } else {
      for (const entry of entries) {
        if (!entry.start) continue;
        const start = position(calendar, entry.start);
        const end = entry.end ? position(calendar, entry.end) : null;
        if (start == null) continue;
        items.push({
          key: entry.id, entry, start, end: end != null && end > start ? end : null, label: entry.title, lane: entry.lane || NO_LANE,
          when: entry.end ? `${formatDate(calendar, entry.start)} to ${formatDate(calendar, entry.end)}` : formatDate(calendar, entry.start),
        });
      }
      for (const item of cardDates) {
        const start = position(calendar, item.date);
        if (start == null) continue;
        items.push({
          key: `card:${item.card_id}:${item.field}`, card: item, start, end: null, lane: NO_LANE, tone: item.tone,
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
    const pad = 60;
    const k = Math.max((this.width - pad * 2 - 160) / span, 1e-6);  // room for the last label
    this.setView({ x: pad - from * k, k }, { quiet });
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
    this.drawRuler();
    this.drawItems();
    this.drawEdges();
    this.drawUndated();
  }

  drawRuler() {
    const from = this.posAt(0);
    const to = this.posAt(this.width);
    const bands = [];
    if (this.mode !== "sequence") {
      eraSpans(this.calendar, Math.max(to, this.extent()[1]) + 1).forEach((span, i) => {
        const left = this.pxOf(span.start);
        const right = this.pxOf(span.end);
        if (right < 0 || left > this.width) return;
        const visibleLeft = Math.max(left, 0);
        bands.push(h("div", { class: `tla-era${i % 2 ? " is-alt" : ""}`, style: { left: `${left}px`, width: `${right - left}px` } },
          h("span", { class: "tla-era-name", style: { "margin-left": `${visibleLeft - left + 8}px` } },
            span.era.name + (span.era.short ? ` (${span.era.short})` : ""))));
      });
    }
    this.eras.replaceChildren(...bands);

    const ticks = [];
    // Era starts win: an ordinary tick too close to one is left out, so labels
    // never print over each other. A label that would be cut off at the left edge
    // is left out too (its line stays).
    const majors = this.mode === "sequence" ? [] : eraSpans(this.calendar, to + 1).map((s) => this.pxOf(s.start));
    const add = (pos, label, major = false) => {
      const px = this.pxOf(pos);
      if (px < -60 || px > this.width + 60) return;
      if (!major && majors.some((m) => Math.abs(m - px) < MIN_TICK_PX * 0.8)) return;
      ticks.push(h("div", { class: `tla-tick${major ? " is-major" : ""}`, style: { left: `${px}px` } },
        px >= 0 ? h("span", {}, label) : null));
    };
    const step = (unitPx) => NICE.find((n) => n * unitPx >= MIN_TICK_PX) || NICE.at(-1);
    if (this.mode === "sequence") {
      const n = step(this.view.k);
      for (let i = Math.max(0, Math.ceil(from / n) * n); i <= to && ticks.length < 300; i += n) add(i, String(i + 1));
    } else {
      const months = this.calendar.months || [];
      const monthPx = this.view.k / Math.max(months.length, 1);
      const totalDays = months.reduce((sum, m) => sum + m.days, 0);
      const dayPx = totalDays ? this.view.k / totalDays : 0;
      if (months.length && dayPx >= MIN_TICK_PX / 10) {
        // Day ticks: every n days within each month, month starts labelled with the year.
        const n = [1, 2, 5, 10, 15].find((d) => d * dayPx >= MIN_TICK_PX) || 15;
        const starts = monthStarts(this.calendar);
        for (let y = Math.floor(from); y <= to && ticks.length < 400; y++) {
          starts.forEach((at, m) => {
            const year = formatDate(this.calendar, positionToDate(this.calendar, y + 0.0001, "year"));
            for (let day = 1; day <= months[m].days; day += day === 1 ? n - 1 || 1 : n) {
              const pos = y + at + (day - 1) / totalDays;
              if (pos < from - 1 / totalDays || pos > to) continue;
              add(pos, day === 1 ? `1 ${months[m].name} ${year}` : String(day), day === 1);
            }
          });
        }
      } else if (months.length && monthPx >= MIN_TICK_PX * 0.8) {
        const starts = monthStarts(this.calendar);
        for (let y = Math.floor(from); y <= to && ticks.length < 400; y++) {
          starts.forEach((at, m) => {
            const date = positionToDate(this.calendar, y + 0.0001, "year");
            add(y + at, m === 0 ? `${months[0].name} ${formatDate(this.calendar, date)}` : months[m].name, m === 0);
          });
        }
      } else {
        const n = step(this.view.k);
        for (const span of eraSpans(this.calendar, to + 1)) {
          if (span.end < from || span.start > to) continue;
          const { era } = span;
          add(span.start, formatDate(this.calendar, { era: era.id, year: era.counts === "down" && era.length ? era.length : 1 }), true);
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
    }
    this.ticks.replaceChildren(...ticks);
  }

  // Pack items into rows per lane: an item goes in the first row where it starts
  // after the previous one there ends (label included).
  pack() {
    const lanes = new Map();
    for (const item of this.items) {
      const lane = item.lane || NO_LANE;
      if (!lanes.has(lane)) lanes.set(lane, []);
      lanes.get(lane).push(item);
    }
    const names = [...lanes.keys()].sort((a, b) => (a === NO_LANE) - (b === NO_LANE) || a.localeCompare(b));
    return names.map((name) => {
      const rows = [];
      const placed = lanes.get(name).map((item) => {
        const left = this.pxOf(item.start);
        const barWidth = item.end != null ? Math.max(this.pxOf(item.end) - left, 6) : 0;
        const inside = barWidth >= labelWidth(item.label) + 12;
        const width = item.end != null ? (inside ? barWidth : barWidth + 6 + labelWidth(item.label)) : 16 + labelWidth(item.label);
        let row = rows.findIndex((end) => end + 10 <= left);
        if (row < 0) row = rows.push(-Infinity) - 1;
        rows[row] = left + width;
        return { item, left, barWidth, inside, row };
      });
      return { name, rows: Math.max(rows.length, 1), placed };
    });
  }

  drawItems() {
    const hadFocus = this.lanes.contains(document.activeElement) ? document.activeElement.dataset.key : null;
    const blocks = [];
    this.itemEls = new Map();
    if (!this.items.some((i) => i.key === this.current)) this.current = this.items[0]?.key || "";
    const named = this.items.some((i) => i.lane);
    for (const lane of this.pack()) {
      // Named lanes get a header line; without any lanes there's just one block.
      const title = lane.name || (named ? "Other" : "");
      const top = title ? 20 : 0;
      const children = lane.placed.map(({ item, left, barWidth, inside, row }) => {
        const label = h("span", { class: "tla-label" }, item.label);
        const parts = item.end != null
          ? [h("span", { class: "tla-bar", style: { width: `${barWidth}px` } },
              item.card ? null : h("span", { class: "tla-handle is-start", dataset: { handle: "start" } }),
              inside ? label : null,
              item.card ? null : h("span", { class: "tla-handle is-end", dataset: { handle: "end" } })),
            inside ? null : label]
          : [h("span", { class: "tla-dot" }), label];
        const el = h("button", {
          type: "button",
          class: `tla-item${item.end != null ? " is-span" : " is-point"}${item.card ? " is-card" : ""}${item.entry?.start?.approx ? " is-approx" : ""}`,
          style: { left: `${left}px`, top: `${top + row * ROW_H}px`, "--tone": item.tone || "" },
          tabindex: item.key === this.current ? "0" : "-1",
          dataset: { key: item.key },
          title: `${item.label} · ${item.when}`,
          "aria-label": `${item.label}, ${item.when}${item.entry?.lane ? `, lane ${item.entry.lane}` : ""}${item.card ? ", from the card" : ""}`,
        }, parts);
        this.itemEls.set(item.key, el);
        return el;
      });
      blocks.push(h("section", { class: "tla-lane", "aria-label": title || null, style: { height: `${top + lane.rows * ROW_H + LANE_GAP}px` } },
        title ? h("span", { class: "tla-lane-name" }, title) : null, children));
    }
    if (!this.items.length) {
      blocks.push(h("p", { class: "tla-empty" },
        this.mode === "sequence" ? "No entries yet." : "Nothing dated to show yet. Double-click here to add an entry at that date."));
    }
    this.lanes.replaceChildren(...blocks);
    if (hadFocus) this.itemEls.get(hadFocus)?.focus({ preventScroll: true });
  }

  offscreen() {
    const from = this.posAt(0);
    const to = this.posAt(this.width - 140);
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
      // Sideways scrolling pans; plain wheel pans too unless the rows need to scroll.
      const canScroll = this.lanes.scrollHeight > this.lanes.clientHeight;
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
          this.preview(el, item, handle, dx);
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

    this.lanes.addEventListener("click", (event) => {
      const el = event.target.closest(".tla-item");
      if (!el) return;
      if (this.suppressClick) {
        this.suppressClick = false;
        return;
      }
      this.activate(this.itemFor(el));
    });
    body.addEventListener("dblclick", (event) => {
      if (event.target.closest(".tla-item") || this.mode === "sequence") return;
      const rect = body.getBoundingClientRect();
      this.onAdd?.(positionToDate(this.calendar, this.posAt(event.clientX - rect.left), this.resolution()));
    });
    this.lanes.addEventListener("focusin", (event) => {
      const key = event.target.closest(".tla-item")?.dataset.key;
      if (!key) return;
      this.itemEls.get(this.current)?.setAttribute("tabindex", "-1");
      this.current = key;
      event.target.setAttribute("tabindex", "0");
      if (event.target.matches(":focus-visible")) this.reveal(this.itemFor(event.target));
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

  // Keep a keyboard-focused entry on screen.
  reveal(item) {
    if (!item) return;
    const px = this.pxOf(item.start);
    if (px > 40 && px < this.width - 200) return;
    this.setView({ ...this.view, x: this.view.x + (this.width / 3 - px) });
  }

  // While dragging: move the element (or stretch its bar) without redrawing.
  preview(el, item, handle, dx) {
    if (handle === "end") {
      el.querySelector(".tla-bar").style.width = `${Math.max(this.pxOf(item.end) - this.pxOf(item.start) + dx, 6)}px`;
    } else if (handle === "start") {
      el.style.left = `${this.pxOf(item.start) + dx}px`;
      el.querySelector(".tla-bar").style.width = `${Math.max(this.pxOf(item.end) - this.pxOf(item.start) - dx, 6)}px`;
    } else {
      el.style.left = `${this.pxOf(item.start) + dx}px`;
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
    // Keep the original's precision when it was coarser than the zoom.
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

  destroy() {
    this.resizeObserver.disconnect();
    this.root.remove();
  }
}
