// Story plans: chapters of scenes in telling order (see app/plans.py). Numbers
// ("Chapter 3", "3.2") come from that order and are never stored.
//
// Chapters, scenes and the status list change through their own endpoints
// (app/routes/plans.py), each returning the whole plan, which goes through
// store.setDocument so other panes and windows showing it update too. This pane
// lists the plan as it is; the planner's board and outline build on it.
import { api } from "../api.js";
import { formatDate } from "../calendar.js";
import { createDoc, docMenuItems, docUrl, renameDoc } from "../docactions.js";
import { h, icon } from "../dom.js";
import { registerKind } from "./index.js";

export const chapterLabel = (chapter, index) => chapter.title ? `Chapter ${index + 1}: ${chapter.title}` : `Chapter ${index + 1}`;
export const sceneNumber = (chapterIndex, sceneIndex) => `${chapterIndex + 1}.${sceneIndex + 1}`;

// Every card id a plan's scenes name, in any role (some may no longer exist).
export function namedCards(doc) {
  const ids = new Set();
  for (const chapter of doc.data.chapters) {
    for (const scene of chapter.scenes) {
      if (scene.pov) ids.add(scene.pov);
      if (scene.place) ids.add(scene.place);
      for (const id of scene.cards) ids.add(id);
    }
  }
  return [...ids];
}

class PlanView {
  constructor(container, id, ctx) {
    this.ctx = ctx;
    this.id = id;
    this.doc = null;
    this.missing = new Set();
    this.message = h("p", { class: "pane-message" }, "Loading…");
    this.body = h("div", { class: "pl-outline" });
    this.root = h("div", { class: "pl-view" }, this.message, this.body);
    container.append(this.root);

    this.onDocument = (event) => {
      if (event.detail.doc.id !== this.id) return;
      this.doc = event.detail.doc;
      this.render();
    };
    this.onCards = () => this.doc && this.render();
    // Deleting a card takes it out of every scene on the server (docs.sweep_card):
    // when the list no longer has a card this plan names, fetch the plan again.
    // (Ids already missing when it loaded, from a hand-edited file, don't count.)
    this.onRefreshed = () => {
      if (this.doc && namedCards(this.doc).some((id) => !this.missing.has(id) && !ctx.store.getDoc("card", id))) this.load();
    };
    ctx.store.addEventListener("document", this.onDocument);
    ctx.store.addEventListener("documents", this.onCards);
    ctx.store.addEventListener("documents-refreshed", this.onRefreshed);
    ctx.store.addEventListener("card-removed", this.onRefreshed);
    this.load();
  }

  async load() {
    try {
      const doc = await api.get(docUrl(this.ctx, this.id));
      if (!this.root.isConnected) return;
      this.doc = doc;
      this.missing = new Set(namedCards(doc).filter((id) => !this.ctx.store.getDoc("card", id)));
      this.message.hidden = true;
      this.render();
    } catch (error) {
      this.message.textContent = `Couldn't open this plan. ${error.message}`;
    }
  }

  cardTitle(cardId) {
    return this.ctx.store.getDoc("card", cardId)?.title || "Unknown card";
  }

  render() {
    const { statuses, chapters } = this.doc.data;
    const calendar = this.ctx.store.world?.calendar || { eras: [], months: [] };
    if (!chapters.length) {
      this.body.replaceChildren(h("p", { class: "pane-message" }, "No chapters yet."));
      return;
    }
    this.body.replaceChildren(...chapters.map((chapter, c) => h("section", { class: "pl-chapter", "aria-label": chapterLabel(chapter, c) },
      h("h2", { class: "pl-chapter-title" }, chapterLabel(chapter, c)),
      chapter.scenes.length
        ? h("ol", { class: "pl-scenes" }, chapter.scenes.map((scene, s) => {
          const parts = [scene.status && !statuses.includes(scene.status) ? `${scene.status} (other)` : scene.status];
          if (scene.pov) parts.push(`POV ${this.cardTitle(scene.pov)}`);
          if (scene.place) parts.push(`at ${this.cardTitle(scene.place)}`);
          if (scene.start) parts.push(scene.end ? `${formatDate(calendar, scene.start)} – ${formatDate(calendar, scene.end)}` : formatDate(calendar, scene.start));
          return h("li", { class: "pl-scene" },
            h("span", { class: "pl-number" }, sceneNumber(c, s)), " ",
            h("span", { class: "pl-scene-title" }, scene.title || "Untitled scene"),
            h("span", { class: "pl-scene-meta" }, ` · ${parts.filter(Boolean).join(" · ")}`));
        }))
        : h("p", { class: "pl-empty" }, "No scenes yet."))));
  }

  destroy() {
    this.ctx.store.removeEventListener("document", this.onDocument);
    this.ctx.store.removeEventListener("documents", this.onCards);
    this.ctx.store.removeEventListener("documents-refreshed", this.onRefreshed);
    this.ctx.store.removeEventListener("card-removed", this.onRefreshed);
    this.root.remove();
  }
}

registerKind("plan", {
  label: "Plans",
  singular: "Story plan",
  icon: "plan",
  mount: (container, id, ctx) => new PlanView(container, id, ctx),
  create: (ctx) => createDoc(ctx, "plan", { dialogTitle: "New story plan", placeholder: "Name of the book or part" }),
  menuItems: (id, ctx) => docMenuItems("plan", id, ctx, {
    noun: "story plan", deleteMessage: "Its chapters and scenes go with it; the cards they name stay.",
  }),
  rename: (ctx, id) => renameDoc(ctx, "plan", id, "story plan"),
  docIcon: () => icon("plan", "icon small"),
});
