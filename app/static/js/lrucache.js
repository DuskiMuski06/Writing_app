// A least-recently-used cache limited by a byte budget (not an entry count), for
// things like rendered chunk bitmaps whose sizes differ a lot.

export class LruCache {
  constructor({ maxBytes, onEvict = null }) {
    this.maxBytes = maxBytes;
    this.onEvict = onEvict;
    this._map = new Map();   // key -> { value, bytes }; Map order is the recency order, oldest first
    this._bytes = 0;
  }

  get bytes() { return this._bytes; }
  get size() { return this._map.size; }
  has(key) { return this._map.has(key); }
  keys() { return this._map.keys(); }

  peek(key) { return this._map.get(key)?.value; }

  get(key) {
    const e = this._map.get(key);
    if (!e) return undefined;
    this._map.delete(key);
    this._map.set(key, e);
    return e.value;
  }

  set(key, value, bytes) {
    if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes < 0) {
      throw new TypeError("LruCache.set: bytes must be a finite number >= 0");
    }
    const gone = [];
    this._take(key, gone);
    let kept = bytes <= this.maxBytes;
    if (kept) {
      this._map.set(key, { value, bytes });
      this._bytes += bytes;
      this._trim(gone);
    } else gone.push([key, value, bytes]);
    this._notify(gone);
    return kept;
  }

  delete(key) {
    const gone = [];
    const had = this._take(key, gone);
    this._notify(gone);
    return had;
  }

  clear() {
    const gone = [];
    for (const [key, e] of this._map) gone.push([key, e.value, e.bytes]);
    this._map.clear();
    this._bytes = 0;
    this._notify(gone);
  }

  resize(maxBytes) {
    this.maxBytes = maxBytes;
    const gone = [];
    this._trim(gone);
    this._notify(gone);
  }

  // Bookkeeping is finished before any onEvict runs, so a callback that throws
  // can't leave the totals wrong: every callback still runs, the first error is rethrown.
  _notify(gone) {
    let failed = false, error;
    for (const [key, value, bytes] of gone) {
      try { this.onEvict?.(key, value, bytes); } catch (e) { if (!failed) { failed = true; error = e; } }
    }
    if (failed) throw error;
  }

  _take(key, gone) {
    const e = this._map.get(key);
    if (!e) return false;
    this._map.delete(key);
    this._bytes -= e.bytes;
    gone.push([key, e.value, e.bytes]);
    return true;
  }

  _trim(gone) {
    while (this._bytes > this.maxBytes) this._take(this._map.keys().next().value, gone);
  }
}
