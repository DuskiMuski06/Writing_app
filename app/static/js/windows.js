// Other open windows of the same world (workspace-drag P3): who they are, and
// moving a pane or a tab from one to another.
//
// Every window has an id, kept in sessionStorage so a reload keeps it (and its
// saved layout, persist.js), and a number for people ("Window 2"), the lowest
// nobody holds. While open, it keeps a timestamp in localStorage
// (`worldbuilder:window-alive:<world>:<id>`, every 20 s, removed when it closes),
// so a window loading can tell at once whether others are open (openWindowIds())
// without waiting for answers. window.open and Edge's "Duplicate tab" copy sessionStorage, so a
// window opened by "Move to new window" takes a fresh id, and a copy that finds
// its id already open takes another.
//
// Messages on BroadcastChannel `worldbuilder:windows:<world>`, each with `from`
// (the sender's id) and `nonce` (its page), and `to` when meant for one window:
//   hello { born }          who's open? -> here
//   here, state { number, name, born }   I'm open; what I show changed
//   taken { toNonce }       your id is mine: take another
//   bye                     closing
//   ready { moveId }        a window opened by "Move to new window" is up
//   request { moveId, key, pane }  (a drop) send me that document
//   offer { moveId, doc, scroll, title, fromNumber }  here's a document: show it
//   shown { moveId, existing }     shown (or it was open here already)
//   refused { moveId, reason }     couldn't show it
//   failed { moveId, message }     (after a request) the move didn't happen
//   cancel { moveId }       the mover stopped waiting
//
// A move: the mover saves what's unsaved first (refused if it can't), offers
// the document, and closes its own pane or tab only once the other window says
// it's shown. If that doesn't come, nothing moves. A map's editing passes with
// its pane: the mover's view lets go when it closes (map/session.js), and the
// other window's view, looking on until then, takes over.
import { announce, uid } from "./dom.js";
import { lowestFree, windowName } from "./windowlayouts.js";

const ID_KEY = "worldbuilder:window";
const NUMBER_KEY = "worldbuilder:window-number";
const ANSWER_MS = 200;         // how long windows have to say they're open
const MOVE_MS = 3000;          // how long a window has to show a moved document
const NEW_WINDOW_MS = 20000;   // how long a new window has to load
const ALIVE_EVERY = 20000;     // how often an open window says so in localStorage…
const ALIVE_FOR = 90000;       // …and how long that counts (a hidden tab's timers can slow to once a minute)
const alivePrefix = (worldId) => `worldbuilder:window-alive:${worldId}:`;

// The ids of the other windows of this world that are open now (by their
// timestamps; ones too old are cleared).
export function openWindowIds(worldId, exceptId) {
  const ids = [];
  const now = Date.now();
  try {
    const prefix = alivePrefix(worldId);
    const keys = [];
    for (let i = 0; i < localStorage.length; i += 1) {
      const key = localStorage.key(i);
      if (key?.startsWith(prefix)) keys.push(key);
    }
    for (const key of keys) {
      const id = key.slice(prefix.length);
      if (now - Number(localStorage.getItem(key)) >= ALIVE_FOR) localStorage.removeItem(key);
      else if (id !== exceptId) ids.push(id);
    }
  } catch {
    // No storage: as if alone.
  }
  return ids;
}

function session(key, value) {
  try {
    if (value === undefined) return sessionStorage.getItem(key);
    sessionStorage.setItem(key, value);
  } catch {
    // No session storage: the window just gets a new id each load.
  }
  return null;
}

export class Windows {
  constructor({ store, workspace, notify, Channel = globalThis.BroadcastChannel }) {
    this.store = store;
    this.workspace = workspace;
    this.notify = notify;
    const url = new URL(window.location.href);
    // Opened by "Move to new window": a fresh window, waiting for its document.
    this.moveIn = url.searchParams.get("move");
    if (this.moveIn) {
      url.searchParams.delete("move");
      window.history.replaceState(window.history.state, "", url);
    }
    this.id = (!this.moveIn && session(ID_KEY)) || uid("w-");
    session(ID_KEY, this.id);
    this.nonce = uid("p-");
    this.born = Date.now();
    this.number = 0;
    this.ready = false;
    this.roster = new Map();    // id -> { number, name, born }: the other open windows
    this.waiting = new Map();   // moveId -> function: an answer this window waits for
    this.places = new Map();    // moveId -> where a document dropped here goes (a drop plan)
    this.cancelled = new Set();
    this.channel = Channel && store.worldId ? new Channel(`worldbuilder:windows:${store.worldId}`) : null;
    this.channel?.addEventListener("message", (event) => this.receive(event.data));
    // Going: say so, and stop saying it's open (Edge fires visibilitychange after
    // pagehide, which mustn't put the mark back). Back from the back/forward cache: open again.
    window.addEventListener("pagehide", () => {
      this.closing = true;
      this.post({ type: "bye" });
      try { localStorage.removeItem(alivePrefix(store.worldId) + this.id); } catch { /* cleared when it goes stale */ }
    });
    window.addEventListener("pageshow", (event) => {
      if (!event.persisted) return;
      this.closing = false;
      this.beat();
      if (this.ready) this.post({ type: "here", ...this.summary() });
    });
    this.beat();
    setInterval(() => this.beat(), ALIVE_EVERY);
    document.addEventListener("visibilitychange", () => this.beat());
    workspace.addEventListener("change", () => this.stateSoon());
    workspace.addEventListener("tab-state", () => this.stateSoon());
  }

  beat() {
    if (this.closing) return;
    try {
      localStorage.setItem(alivePrefix(this.store.worldId) + this.id, String(Date.now()));
    } catch {
      // Others just won't know this window is open before it says so.
    }
  }

  post(message) {
    try {
      this.channel?.postMessage({ ...message, from: this.id, nonce: this.nonce });
    } catch {
      // A closed channel (the page going) has nobody left to tell.
    }
  }

  // Ask who else has this world open. Resolves once they've had time to answer,
  // with this window's number settled.
  hello() {
    this.post({ type: "hello", born: this.born });
    return new Promise((resolve) => setTimeout(() => {
      this.settle();
      resolve();
    }, this.channel ? ANSWER_MS : 0));
  }

  settle() {
    const taken = this.others().map((other) => other.number);
    const kept = Number(session(NUMBER_KEY)) || 0;
    this.number = kept && !taken.includes(kept) ? kept : lowestFree(taken);
    session(NUMBER_KEY, String(this.number));
    this.ready = true;
    this.post({ type: "here", ...this.summary() });
    this.retitle();
    if (this.moveIn) this.post({ type: "ready", moveId: this.moveIn });
  }

  // What this window shows, for the others' "Move to window…".
  summary() {
    const ws = this.workspace;
    const activeTab = ws.activeKey() ? ws.tab(ws.activeKey()) : null;
    const open = ws.tabs.filter((tab) => !ws.isTransient(tab));
    const active = activeTab && !ws.isTransient(activeTab) ? ws.tabTitle(activeTab) : "";
    return { number: this.number, born: this.born, name: windowName({ active, count: open.length }) };
  }

  stateSoon() {
    if (!this.ready) return;
    clearTimeout(this.stateTimer);
    this.stateTimer = setTimeout(() => this.post({ type: "state", ...this.summary() }), 250);
  }

  // The other open windows, by number: [{ id, number, name }].
  others() {
    return [...this.roster.entries()].filter(([, other]) => other.number)
      .map(([id, other]) => ({ id, ...other })).sort((a, b) => a.number - b.number);
  }

  // While several windows of the world are open, each says its number in its title.
  retitle() {
    const name = this.store.world?.name || "Worldbuilder";
    document.title = this.others().length && this.number ? `${name} · Window ${this.number} · Worldbuilder` : `${name} · Worldbuilder`;
  }

  receive(message) {
    if (!message || message.nonce === this.nonce) return;
    if (message.to && message.to !== this.id) return;
    const { type, from } = message;
    if (type === "hello") {
      if (from === this.id) {
        // A copy of this window carries its id: the newer one takes another.
        if (this.born <= message.born) this.post({ type: "taken", toNonce: message.nonce });
        return;
      }
      if (!this.roster.has(from)) this.roster.set(from, { number: 0, name: "", born: message.born });
      if (this.ready) this.post({ type: "here", to: from, ...this.summary() });
    } else if (type === "taken") {
      if (message.toNonce === this.nonce) {
        this.id = uid("w-");
        session(ID_KEY, this.id);
        this.beat();
        this.post({ type: "here", ...this.summary() });
      }
    } else if (type === "here" || type === "state") {
      this.roster.set(from, { number: message.number, name: message.name, born: message.born });
      // Two windows that opened at once can pick the same number: the newer one moves.
      if (this.ready && message.number === this.number && (message.born < this.born || (message.born === this.born && from < this.id))) {
        this.number = lowestFree(this.others().map((other) => other.number));
        session(NUMBER_KEY, String(this.number));
        this.post({ type: "state", ...this.summary() });
      }
      this.retitle();
    } else if (type === "bye") {
      this.roster.delete(from);
      this.retitle();
    } else if (type === "ready" || type === "shown" || type === "refused") {
      this.waiting.get(message.moveId)?.(message);
    } else if (type === "offer") {
      this.take(message);
    } else if (type === "request") {
      const ws = this.workspace;
      const pane = message.pane && ws.panes.find((p) => p.id === message.pane && p.tabKey === message.key);
      this.moveTo(from, pane ? { pane } : { key: message.key }, { moveId: message.moveId, requested: true });
    } else if (type === "failed") {
      this.places.delete(message.moveId);
      this.say(message.message);
    } else if (type === "cancel") {
      this.cancelled.add(message.moveId);
    }
  }

  // The next answer to `moveId`, or null after `ms`.
  answer(moveId, ms) {
    return new Promise((resolve) => {
      const done = (message) => {
        clearTimeout(timer);
        this.waiting.delete(moveId);
        resolve(message);
      };
      const timer = setTimeout(() => done(null), ms);
      this.waiting.set(moveId, done);
    });
  }

  say(message) {
    this.notify(message);
    announce(message);
  }

  // Everything unsaved goes out first; a move waits for it and is refused if
  // anything is still unsaved after (a save that failed, a conflict).
  async saved() {
    try {
      await this.store.flushAll();
    } catch {
      // Judged below.
    }
    return !this.store.hasUnsaved;
  }

  where(id) {
    const number = this.roster.get(id)?.number;
    return number ? `window ${number}` : "the other window";
  }

  // Move a pane's document ({ pane }) or a tab's ({ key }) to the open window
  // `targetId`. Resolves true when it moved. `requested`: the other window asked
  // (a drop there), and is told if it doesn't happen.
  async moveTo(targetId, subject, { moveId = uid("m-"), requested = false } = {}) {
    const ws = this.workspace;
    const key = subject.pane?.tabKey || subject.key;
    const tab = key ? ws.tab(key) : null;
    if (!tab) return false;
    const label = ws.tabTitle(tab);
    const fail = (why) => {
      const message = `Couldn't move ${label}: ${why}. Nothing moved.`;
      this.say(message);
      if (requested) this.post({ type: "failed", to: targetId, moveId, message });
      return false;
    };
    if (!await this.saved()) return fail("its changes aren't saved yet");
    if (subject.pane && subject.pane.tabKey !== key) return false;   // it changed meanwhile
    const pane = subject.pane || ws.paneShowing(key);
    const reply = this.answer(moveId, MOVE_MS);
    this.post({
      type: "offer", to: targetId, moveId, title: label, fromNumber: this.number,
      doc: { kind: tab.kind, id: tab.id, ...(tab.state ? { state: tab.state } : {}) },
      scroll: pane ? [pane.scroll.scrollTop, pane.scroll.scrollLeft] : null,
    });
    const answer = await reply;
    if (answer?.type !== "shown") {
      this.post({ type: "cancel", to: targetId, moveId });
      return fail(answer?.type === "refused" ? answer.reason : `${this.where(targetId)} didn't answer`);
    }
    if (subject.pane) {
      if (ws.panes.includes(subject.pane)) ws.closePane(subject.pane);
    } else if (ws.tab(key)) {
      ws.closeTab(key);
    }
    announce(answer.existing ? `${label} is already open in ${this.where(targetId)}.` : `Moved ${label} to ${this.where(targetId)}.`);
    return true;
  }

  // "Move to new window": the window opens at once, inside the click (anything
  // later can be blocked), then the move waits for it to be ready.
  moveToNew(subject) {
    const ws = this.workspace;
    const key = subject.pane?.tabKey || subject.key;
    const tab = key ? ws.tab(key) : null;
    if (!tab) return;
    const label = ws.tabTitle(tab);
    const moveId = uid("m-");
    const url = `/worlds/${encodeURIComponent(this.store.worldId)}?move=${encodeURIComponent(moveId)}`;
    const opened = window.open(url, "_blank", `popup,width=${window.outerWidth},height=${window.outerHeight}`);
    if (!opened) {
      this.say(`Couldn't move ${label}: a new window couldn't be opened. Nothing moved.`);
      return;
    }
    const ready = this.answer(moveId, NEW_WINDOW_MS);
    (async () => {
      const answer = await ready;
      if (!answer) {
        try { opened.close(); } catch { /* not ours to close after all */ }
        this.say(`Couldn't move ${label}: the new window didn't open in time. Nothing moved.`);
        return;
      }
      if (!await this.moveTo(answer.from, subject)) {
        try { opened.close(); } catch { /* not ours to close after all */ }
      }
    })();
  }

  // A pane or tab of another window dropped here (workspace.js): ask that
  // window for it. `plan` is where it goes when it comes (null: as opened).
  pull(data, plan) {
    const moveId = uid("m-");
    this.places.set(moveId, plan);
    setTimeout(() => this.places.delete(moveId), 60000);
    this.post({ type: "request", to: data.window, moveId, key: data.key, pane: data.pane || null });
  }

  // Another window offers a document: show it (where it was dropped, if it was),
  // then say so, here and there.
  async take(message) {
    if (this.cancelled.has(message.moveId)) return;
    const plan = this.places.get(message.moveId) || null;
    this.places.delete(message.moveId);
    let result;
    try {
      result = await this.workspace.receiveDocument(message.doc, plan, message.scroll);
    } catch (error) {
      result = { ok: false, reason: error.message };
    }
    if (!result.ok) {
      this.post({ type: "refused", to: message.from, moveId: message.moveId, reason: result.reason || "the other window couldn't open it" });
      return;
    }
    this.post({ type: "shown", to: message.from, moveId: message.moveId, existing: result.existing });
    const from = message.fromNumber ? `window ${message.fromNumber}` : "another window";
    announce(result.existing ? `${message.title} is already open.` : `${message.title} moved here from ${from}.`);
  }
}
