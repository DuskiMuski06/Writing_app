// A card's "Written in chapters" (manuscript, M4): the chapters whose written
// text names the card or links to it (GET /cards/{id}/written, app/manuscript_index.py),
// by plan and chapter order, with how many times, split into links and names,
// and the first places as snippets. A snippet opens the chapter at that spot;
// Ctrl+click opens it beside. Kept apart from "Appears in", which is the plan:
// planned and written are never merged. Hidden when no chapter names the card.
//
// Fetched after the card is on screen, and again a moment after a chapter is
// saved (here or in another window), or cards or plans change. Read-only.
import { api, urls } from "../api.js";
import { emphasised, h, icon } from "../dom.js";

const DELAY = 500;
const EVENTS = ["chapter", "card", "card-removed", "documents", "documents-refreshed"];
const SNIPPETS_SHOWN = 3;
const FIRST_CHAPTERS = 10;
const plural = (n, one, many = `${one}s`) => `${n.toLocaleString()} ${n === 1 ? one : many}`;

export class WrittenIn {
  constructor(view) {
    this.view = view;
    this.seq = 0;
    this.showAll = false;
    const headId = `${view.uid}-written`;
    this.heading = h("h3", { id: headId }, "Written in chapters");
    this.body = h("div", { class: "wr-body" });
    this.root = h("section", { class: "backlinks written", "aria-labelledby": headId, hidden: true }, this.heading, this.body);
    this.onNews = () => this.schedule();
    for (const type of EVENTS) view.ctx.store.addEventListener(type, this.onNews);
  }

  get ctx() {
    return this.view.ctx;
  }

  schedule(delay = DELAY) {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.fetch(), delay);
  }

  async fetch() {
    const seq = ++this.seq;
    try {
      const data = await api.get(`${urls.card(this.ctx.store.worldId, this.view.id)}/written`);
      if (seq !== this.seq || !this.view.alive) return;
      this.data = data;
      this.render();
    } catch {
      // A card deleted meanwhile, or the server unreachable: the section stays as it was.
    }
  }

  open(chapter, row, event) {
    const beside = Boolean(event?.ctrlKey || event?.metaKey);
    const focus = row ? { at: row.at, length: row.length } : true;
    this.ctx.open("chapter", `${chapter.plan_id}~${chapter.chapter_id}`, { beside, focus, state: { title: chapter.chapter_label } });
  }

  render() {
    const { chapters, count } = this.data;
    this.root.hidden = !chapters.length;
    if (!chapters.length) {
      this.body.replaceChildren();
      return;
    }
    const hadFocus = this.root.contains(document.activeElement) ? document.activeElement.dataset.fk : null;
    this.heading.textContent = `Written in chapters (${plural(count, "time")} in ${plural(chapters.length, "chapter")})`;
    const shown = this.showAll ? chapters : chapters.slice(0, FIRST_CHAPTERS);
    const list = h("ul", { class: "link-list mt-list" }, shown.map((chapter) => h("li", { class: "mt-row" }, this.chapterRow(chapter))));
    const parts = [list];
    if (shown.length < chapters.length) {
      const more = h("button", { type: "button", class: "link-button mt-more", dataset: { fk: "more" } }, `Show all ${chapters.length}`);
      more.addEventListener("click", () => {
        this.showAll = true;
        this.render();
        this.root.querySelectorAll(".mt-row")[FIRST_CHAPTERS]?.querySelector("button")?.focus();
      });
      parts.push(more);
    }
    this.body.replaceChildren(...parts);
    if (hadFocus) this.root.querySelector(`[data-fk="${CSS.escape(hadFocus)}"]`)?.focus({ preventScroll: true });
  }

  chapterRow(chapter) {
    const key = `${chapter.plan_id}~${chapter.chapter_id}`;
    const title = h("button", { type: "button", class: "ref", title: "Open the chapter (Ctrl-click to open beside)", dataset: { fk: `open:${key}` } },
      h("span", { class: "mt-mark" }, icon("pen", "icon small")), `${chapter.plan_title} · ${chapter.chapter_label}`);
    title.addEventListener("click", (event) => this.open(chapter, chapter.rows[0], event));
    const split = [chapter.links ? plural(chapter.links, "link") : "", chapter.names ? `${chapter.names.toLocaleString()} by name` : ""].filter(Boolean).join(", ");
    const snippets = chapter.rows.slice(0, SNIPPETS_SHOWN).map((row, i) => {
      const button = h("button", { type: "button", class: "wr-snippet", title: "Open the chapter here (Ctrl-click to open beside)",
        dataset: { fk: `at:${key}:${row.at}` } },
      h("span", { class: "mt-where" }, `${row.via === "link" ? "Link" : "Name"}: `), emphasised(row.snippet, row.ranges, "mt-hit"));
      button.setAttribute("aria-label", `${row.via === "link" ? "Link" : "Name"} ${i + 1} in ${chapter.chapter_label}: ${row.snippet}. Open the chapter here.`);
      button.addEventListener("click", (event) => this.open(chapter, row, event));
      return button;
    });
    const more = chapter.count - snippets.length;
    return [
      h("div", { class: "mt-head" }, title, h("span", { class: "mt-count" }, `${plural(chapter.count, "time")} (${split})`)),
      ...snippets,
      more > 0 ? h("p", { class: "mt-note" }, `and ${more.toLocaleString()} more there`) : null,
    ];
  }

  destroy() {
    clearTimeout(this.timer);
    for (const type of EVENTS) this.ctx.store.removeEventListener(type, this.onNews);
  }
}
