// Lists that only draw the rows in view.
//
// One scrolling element holds any number of lists (the sidebar: a list per group
// and per folder). Each list's container keeps its full height, so the scrollbar
// and everything below it sit exactly where they would with every row drawn; its
// rows are placed by their index and exist only while they're within `overscan`
// pixels of the viewport, or while the owner pins them (the row with keyboard
// focus, a row being dragged: taking those out of the page would drop the focus
// or the drag).
//
// Row heights must be known without drawing: heightOf(index) in pixels, the same
// for every draw. Rows stay in index order in the page, so reading order and
// querySelectorAll order are the list's order.
//
// The arithmetic (rowOffsets, rowsBetween) is exported for the Node tests.

// Where each row starts: offsets[i] is row i's top, offsets[count] the full height.
export function rowOffsets(count, heightOf, gap = 0) {
  const offsets = new Float64Array(count + 1);
  let at = 0;
  for (let i = 0; i < count; i += 1) {
    offsets[i] = at;
    at += heightOf(i) + (i < count - 1 ? gap : 0);
  }
  offsets[count] = at;
  return offsets;
}

// The rows that overlap [from, to) (pixels from the list's top): [first, last],
// or null when none do. A binary search, so a list of any length costs the same.
export function rowsBetween(offsets, from, to) {
  const count = offsets.length - 1;
  if (!count || to <= 0 || from >= offsets[count]) return null;
  // The last row starting at or before `from`.
  let low = 0;
  let high = count - 1;
  while (low < high) {
    const mid = (low + high + 1) >> 1;
    if (offsets[mid] <= from) low = mid;
    else high = mid - 1;
  }
  const first = low;
  // The last row starting before `to`.
  high = count - 1;
  while (low < high) {
    const mid = (low + high + 1) >> 1;
    if (offsets[mid] < to) low = mid;
    else high = mid - 1;
  }
  return [first, low];
}

class Section {
  constructor(list, container, { count, heightOf, gap = 0, render, release = null, pinned = null }) {
    this.list = list;
    this.container = container;
    this.count = count;
    this.heightOf = heightOf;
    this.render = render;      // (index) → the row's element
    this.release = release;    // (index, element): the row has left the page
    this.pinned = pinned;      // () → indexes that stay drawn wherever the view is
    this.offsets = rowOffsets(count, heightOf, gap);
    this.rows = new Map();     // index → element, for the rows drawn now
    this.top = 0;              // the container's top within the scrolling content
    container.style.height = `${this.offsets[count]}px`;
  }

  element(index) {
    return this.rows.get(index) || null;
  }

  // Draw exactly the rows in [first, last] plus the pinned ones.
  show(range) {
    const wanted = new Set(this.pinned?.() || []);
    if (range) for (let i = range[0]; i <= range[1]; i += 1) wanted.add(i);
    for (const [index, el] of this.rows) {
      if (wanted.has(index)) continue;
      el.remove();
      this.rows.delete(index);
      this.release?.(index, el);
    }
    const missing = [...wanted].filter((i) => i >= 0 && i < this.count && !this.rows.has(i)).sort((a, b) => a - b);
    if (!missing.length) return;
    // Rows go in index order: before the next drawn row after them.
    const drawn = [...this.rows.keys()].sort((a, b) => a - b);
    let next = 0;
    for (const index of missing) {
      while (next < drawn.length && drawn[next] < index) next += 1;
      const el = this.render(index);
      el.style.top = `${this.offsets[index]}px`;
      el.style.height = `${this.heightOf(index)}px`;
      this.container.insertBefore(el, next < drawn.length ? this.rows.get(drawn[next]) : null);
      this.rows.set(index, el);
    }
  }

  // Scroll just far enough that the row is fully in view, and draw it.
  reveal(index) {
    const { scroller } = this.list;
    this.list.measure();
    const top = this.top + this.offsets[index];
    const bottom = top + this.heightOf(index);
    if (top < scroller.scrollTop) scroller.scrollTop = top;
    else if (bottom > scroller.scrollTop + scroller.clientHeight) scroller.scrollTop = bottom - scroller.clientHeight;
    this.list.refresh();
    return this.element(index);
  }
}

export class VirtualList {
  // overscan: pixels kept drawn above and below the viewport; by default one
  // viewport's height (at least 400), so a wheel step or Page Down never shows a gap.
  constructor(scroller, { overscan = null } = {}) {
    this.scroller = scroller;
    this.overscan = overscan;
    this.sections = [];
    this.onScroll = () => this.refresh();
    scroller.addEventListener("scroll", this.onScroll, { passive: true });
    this.resizeObserver = typeof ResizeObserver === "function" ? new ResizeObserver(() => this.refresh()) : null;
    this.resizeObserver?.observe(scroller);
  }

  // A list inside the scroller. `container` holds only this list's rows.
  add(container, spec) {
    const section = new Section(this, container, spec);
    this.sections.push(section);
    return section;
  }

  // Forget every list (the owner is about to replace them).
  clear() {
    this.sections = [];
  }

  // Where each list sits. Read together, before anything is written, so the
  // browser lays the page out once.
  measure() {
    const base = this.scroller.getBoundingClientRect().top + this.scroller.clientTop - this.scroller.scrollTop;
    for (const section of this.sections) section.top = section.container.getBoundingClientRect().top - base;
  }

  refresh() {
    if (!this.sections.length) return;
    this.measure();
    const height = this.scroller.clientHeight;
    const extra = this.overscan ?? Math.max(400, height);
    const from = this.scroller.scrollTop - extra;
    const to = this.scroller.scrollTop + height + extra;
    for (const section of this.sections) section.show(rowsBetween(section.offsets, from - section.top, to - section.top));
  }

  destroy() {
    this.scroller.removeEventListener("scroll", this.onScroll);
    this.resizeObserver?.disconnect();
    this.sections = [];
  }
}
