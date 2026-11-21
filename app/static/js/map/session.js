// Who may edit a map that's open in more than one pane or window.
//
// Every open view of a map joins a BroadcastChannel named after it. Exactly one
// of them is the editor; the rest only look, and are told when the editor saves
// so they can load the changed parts again. A view becomes the editor by asking
// who is ("who") and hearing nothing back, or by taking over: the editor is
// asked ("take"), saves what it has, and lets go ("released"). An editor that
// has gone without saying so (a crashed tab) is taken over after a short wait.
//
// Messages, all carrying `from` (the sender's id):
//   who                     -> the editor answers `editor`
//   editor                  "I am editing"
//   claim                   "I am editing now" (two at once: the lower id keeps it)
//   take                    -> the editor saves, then answers `released` { to }
//   released { to }         the one named becomes the editor
//   saved { layer, regions } the editor stored chunks in these region files
//   bye                     the editor closed; the others ask again
//
// Events: "state" (editing or not changed), "saved" (detail: { layer, regions }).
//
// `watchOnly` (a map embedded in a card, spec 13): never edits, never asks to;
// it only hears what the editor saves.

const ANSWER_MS = 250;     // how long an editor has to say it's there
const RELEASE_MS = 2500;   // how long it has to save and let go

let counter = 0;

export class MapSession extends EventTarget {
  // beforeRelease: async, saves what's unsaved before editing passes to another view.
  constructor(worldId, mapId, { beforeRelease = async () => {}, Channel = globalThis.BroadcastChannel, watchOnly = false } = {}) {
    super();
    this.watchOnly = watchOnly;
    this.id = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}-${counter += 1}`;
    this.editing = false;
    this.asked = false;      // has asked who edits, and is waiting
    this.closed = false;
    this.beforeRelease = beforeRelease;
    this.channel = Channel ? new Channel(`worldbuilder:map:${worldId}:${mapId}`) : null;
    this.channel?.addEventListener("message", (event) => this.receive(event.data));
  }

  post(message) {
    try {
      this.channel?.postMessage({ ...message, from: this.id });
    } catch {
      // A closed channel has nobody left to tell.
    }
  }

  setEditing(editing) {
    if (this.editing === editing || this.closed) return;
    this.editing = editing;
    this.dispatchEvent(new CustomEvent("state", { detail: { editing } }));
  }

  // Ask who edits; with no answer, this view does.
  start() {
    if (this.watchOnly) return;
    if (!this.channel) {
      this.setEditing(true);   // nothing to coordinate with
      return;
    }
    this.asked = true;
    this.post({ type: "who" });
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.claim(), ANSWER_MS);
  }

  claim() {
    clearTimeout(this.timer);
    if (this.closed || this.watchOnly) return;
    this.asked = false;
    this.setEditing(true);
    this.post({ type: "claim" });
  }

  // Ask the editor to let go. Resolves once this view is the editor.
  takeOver() {
    if (this.editing || this.watchOnly) return Promise.resolve();
    this.post({ type: "take" });
    return new Promise((resolve) => {
      const done = () => {
        clearTimeout(this.timer);
        this.removeEventListener("state", done);
        resolve();
      };
      this.addEventListener("state", done);
      clearTimeout(this.timer);
      this.timer = setTimeout(() => this.claim(), RELEASE_MS);   // nobody answered: it's gone
    });
  }

  saved(layer, regions, keyframe = "base") {
    this.post({ type: "saved", layer, regions, keyframe });
  }

  async receive(message) {
    if (!message || message.from === this.id || this.closed) return;
    switch (message.type) {
      case "who":
        if (this.editing) this.post({ type: "editor" });
        break;
      case "editor":
        if (this.editing) break;
        clearTimeout(this.timer);   // someone edits: this view looks on
        this.asked = false;
        break;
      case "claim":
        if (this.editing) {
          // Two claimed at once: the lower id keeps it, the other steps back.
          if (message.from < this.id) this.setEditing(false);
          else this.post({ type: "claim" });
        } else {
          clearTimeout(this.timer);
          this.asked = false;
        }
        break;
      case "take":
        if (!this.editing) break;
        try {
          await this.beforeRelease();
        } catch {
          // What couldn't be saved stays in this view, which says so itself.
        }
        this.setEditing(false);
        this.post({ type: "released", to: message.from });
        break;
      case "released":
        if (message.to === this.id) this.claim();
        break;
      case "saved":
        this.dispatchEvent(new CustomEvent("saved", { detail: { layer: message.layer, regions: message.regions, keyframe: message.keyframe || "base" } }));
        break;
      case "bye":
        if (!this.editing) this.start();
        break;
      default:
    }
  }

  close() {
    if (this.closed) return;
    clearTimeout(this.timer);
    if (this.editing) this.post({ type: "bye" });
    this.closed = true;
    this.channel?.close();
  }
}
