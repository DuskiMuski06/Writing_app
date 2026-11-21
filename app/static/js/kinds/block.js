// One block of a card in a pane of its own (spec 9, "Open in panel"), keyed by
// card id and block id ("<card>/<block>"). It edits through the card's session,
// the same one the card's pane uses, so an edit in either shows in both at once.
import { h, icon, setTone, typeIcon } from "../dom.js";
import { setText } from "../editable.js";
import { renderStatus } from "../status.js";
import { BodyEditor } from "../blocks/body.js";
import { findBlock } from "../blocks/ops.js";
import { kindLabel } from "../blocks/kinds.js";
import { registerKind } from "./index.js";

const split = (id) => {
  const at = String(id).lastIndexOf("/");
  return at < 0 ? [String(id), ""] : [id.slice(0, at), id.slice(at + 1)];
};

function blockTitle(store, id) {
  const [cardId, blockId] = split(id);
  const card = store.getDoc("card", cardId);
  const block = findBlock(store.sessions.get(cardId)?.card?.body || [], blockId);
  const name = block ? (block.title || "").trim() || kindLabel(block.kind) : "Block";
  return card ? `${name} · ${card.title}` : name;
}

class BlockView {
  constructor(container, id, ctx) {
    [this.id, this.blockId] = split(id);
    this.key = id;
    this.ctx = ctx;
    this.alive = true;
    this.root = h("article", { class: "card-view block-view", "aria-busy": "true" }, h("p", { class: "pane-message" }, "Loading…"));
    container.append(this.root);
    this.onChange = (event) => this.update(event.detail.origin);
    this.onStatus = () => renderStatus(ctx.pane?.status, this.session);
    this.onDocuments = () => { if (this.blocks) { this.drawFrom(); this.blocks.sync(null); } };
    ctx.store.addEventListener("documents", this.onDocuments);
    ctx.store.openSession(this.id).then((session) => {
      if (!this.alive) return;
      this.session = session;
      session.addEventListener("change", this.onChange);
      session.addEventListener("status", this.onStatus);
      this.build();
      this.onStatus();
    }).catch((error) => {
      if (!this.alive) return;
      this.root.removeAttribute("aria-busy");
      this.root.replaceChildren(h("p", { class: "pane-message", role: "alert" },
        error.status === 404 ? "This card no longer exists." : `Couldn't load this block. ${error.message}`));
    });
  }

  get card() { return this.session.card; }

  build() {
    this.root.removeAttribute("aria-busy");
    this.from = h("button", { type: "button", class: "block-view-from", title: "Open the card. Ctrl+click opens it beside." });
    this.from.addEventListener("click", (event) => this.ctx.open("card", this.id, { beside: event.ctrlKey || event.metaKey }));
    this.blocks = new BodyEditor(this, { only: this.blockId });
    this.root.replaceChildren(h("p", { class: "block-view-head" }, this.from), this.blocks.el);
    this.update("server");
  }

  drawFrom() {
    const type = this.ctx.store.cardType(this.card.type);
    setTone(this.root, type);
    this.from.replaceChildren(typeIcon(type, "icon small"), h("span", {}, this.card.title || "Untitled"), icon("external", "icon small"));
    this.from.setAttribute("aria-label", `From the card ${this.card.title || "Untitled"}. Open it`);
  }

  update(origin) {
    if (!this.blocks) return;
    const ownEcho = origin === this || origin === this.session;
    const apply = (el, text) => {
      if (ownEcho && el === document.activeElement) return;
      setText(el, text);
    };
    this.drawFrom();
    this.blocks.sync(origin !== this ? apply : null);
    // The tab shows the block's title: follow it.
    const title = blockTitle(this.ctx.store, this.key);
    if (title !== this.shownTitle) {
      this.shownTitle = title;
      this.ctx.workspace?.tabStateChanged?.(`block:${this.key}`);
    }
  }

  focus() {
    if (this.blocks) this.blocks.focusBlock(this.blockId, "content");
  }

  destroy() {
    this.alive = false;
    this.ctx.store.removeEventListener("documents", this.onDocuments);
    this.blocks?.destroy();
    if (this.session) {
      this.session.removeEventListener("change", this.onChange);
      this.session.removeEventListener("status", this.onStatus);
      this.session.flush();
    }
    if (this.ctx.pane?.status) this.ctx.pane.status.replaceChildren();
    this.root.remove();
  }
}

registerKind("block", {
  label: "Block",
  singular: "Block",
  icon: "panel-right",
  listed: false,
  documents: false,
  exists: (id, store) => Boolean(store.getDoc("card", split(id)[0])),
  title: (id, store) => blockTitle(store, id),
  mount: (container, id, ctx) => new BlockView(container, id, ctx),
});
