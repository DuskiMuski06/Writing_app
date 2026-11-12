// A small pool of Web Workers, one job at a time each. The worker script calls
// serve(handler); the page calls pool.run(payload). Messages:
//   page -> worker  { id, payload }
//   worker -> page  { id, progress }*  then one { id, result } or { id, error }

const TRANSFER = Symbol("transferring");

function defaultSize() {
  const n = typeof navigator !== "undefined" ? navigator.hardwareConcurrency : 0;
  return Math.max(1, Math.min(4, (n || 2) - 1));
}

const abortError = () => Object.assign(new Error("Aborted"), { name: "AbortError" });

export class WorkerPool {
  constructor(url, { size = defaultSize(), type = "module", name = "", WorkerClass = globalThis.Worker } = {}) {
    Object.assign(this, { url, size, type, name, WorkerClass });
    this._slots = [];     // { worker, job }
    this._queue = [];
    this._nextId = 1;
    this._done = false;
  }

  get busy() { return this._slots.filter((s) => s.job).length; }
  get waiting() { return this._queue.length; }

  run(payload, { transfer = [], onProgress = null, signal = null } = {}) {
    if (this._done) return Promise.reject(new Error("WorkerPool terminated"));
    if (signal?.aborted) return Promise.reject(abortError());
    return new Promise((resolve, reject) => {
      const job = { id: this._nextId++, payload, transfer, onProgress, slot: null, resolve, reject, off: null };
      if (signal) {
        const onAbort = () => this._abort(job);
        signal.addEventListener("abort", onAbort, { once: true });
        job.off = () => signal.removeEventListener("abort", onAbort);
      }
      this._queue.push(job);
      this._pump();
    });
  }

  terminate() {
    this._done = true;
    const slots = this._slots.splice(0);
    const jobs = [...slots.map((s) => s.job).filter(Boolean), ...this._queue.splice(0)];
    for (const s of slots) s.worker.terminate();
    for (const j of jobs) this._settle(j, "reject", new Error("WorkerPool terminated"));
  }

  _pump() {
    while (this._queue.length) {
      let slot = this._slots.find((s) => !s.job);
      if (!slot && this._slots.length < this.size) slot = this._spawn();
      if (!slot) return;   // everyone is busy; the next finished job pumps again
      const job = this._queue.shift();
      slot.job = job;
      job.slot = slot;
      slot.worker.postMessage({ id: job.id, payload: job.payload }, job.transfer);
    }
  }

  _spawn() {
    const worker = new this.WorkerClass(this.url, { type: this.type, name: this.name });
    const slot = { worker, job: null };
    worker.onmessage = (e) => this._message(slot, e.data);
    // The script failed to load or threw outside a job: this worker is no good any more.
    worker.onerror = (e) => {
      const job = slot.job;
      this._discard(slot);
      if (job) this._settle(job, "reject", new Error((e && e.message) || "Worker failed"));
      this._pump();
    };
    this._slots.push(slot);
    return slot;
  }

  _message(slot, data) {
    const job = slot.job;
    if (!job || !data || data.id !== job.id) return;
    if ("progress" in data) { job.onProgress?.(data.progress); return; }
    slot.job = null;
    if ("error" in data) this._settle(job, "reject", new Error(data.error));
    else this._settle(job, "resolve", data.result);
    this._pump();
  }

  _abort(job) {
    const queued = this._queue.indexOf(job);
    if (queued >= 0) this._queue.splice(queued, 1);
    else if (job.slot) this._discard(job.slot);   // a busy worker can only be stopped by killing it
    this._settle(job, "reject", abortError());
    this._pump();   // a replacement worker is made here if something is waiting
  }

  _discard(slot) {
    const i = this._slots.indexOf(slot);
    if (i >= 0) this._slots.splice(i, 1);
    slot.job = null;
    slot.worker.terminate();
  }

  _settle(job, how, value) {
    job.off?.();
    job[how](value);
  }
}

// Wrap a handler's return value so its buffers are transferred, not copied.
export function transferring(result, transferList) {
  return { [TRANSFER]: true, result, transfer: transferList };
}

// Worker side: answer each { id, payload } message with progress/result/error.
export function serve(handler) {
  self.onmessage = async (e) => {
    const { id, payload } = e.data;
    try {
      const out = await handler(payload, { progress: (progress) => self.postMessage({ id, progress }) });
      if (out && out[TRANSFER]) self.postMessage({ id, result: out.result }, out.transfer);
      else self.postMessage({ id, result: out });
    } catch (err) {
      self.postMessage({ id, error: String((err && err.message) || err) });
    }
  };
}
