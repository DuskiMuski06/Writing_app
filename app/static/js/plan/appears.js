// A card's "Appears in": where it appears in story plans (GET /cards/{id}/
// appearances, app/appearances.py). Per plan: the counts, the first and last
// appearance (in telling order, and in story time when scenes are dated), a strip
// with one cell per chapter (POV, present, setting or absent, as shapes), and the
// scenes grouped by chapter. Everything opens the plan with that scene selected;
// Ctrl+click opens it beside. Hidden when the card appears in no plan.
//
// Fetched after the card is on screen, and again a moment after plans, cards or
// the world change. Read-only.
import { api, urls } from "../api.js";
import { formatDate } from "../calendar.js";
import { h, icon } from "../dom.js";
import { roleLegend, rolesText, strongestRole } from "./parts.js";

const DELAY = 500;
const EVENTS = ["document", "documents-refreshed", "card", "card-removed", "world"];
const SCENES_OPEN = 12;  // scene lists longer than this start folded
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export class AppearsIn {
  constructor(view) {
    this.view = view;
    this.seq = 0;
    this.open = new Set();  // plans whose scene list the user unfolded or folded (by id -> state)
    const headId = `${view.uid}-appears`;
    this.heading = h("h3", { id: headId }, "Appears in");
    this.body = h("div", { class: "ap-plans" });
    this.root = h("section", { class: "backlinks appears", "aria-labelledby": headId, hidden: true }, this.heading, this.body);
    this.onNews = (event) => {
      if (event.type === "document" && !["plan", "timeline"].includes(event.detail.doc?.kind)) return;
      this.schedule();
    };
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
      const data = await api.get(`${urls.card(this.ctx.store.worldId, this.view.id)}/appearances`);
      if (seq !== this.seq || !this.view.alive) return;
      this.data = data;
      this.render();
    } catch {
      // A card deleted meanwhile, or the server unreachable: the section stays as it was.
    }
  }

  openScene(plan, ref, event) {
    const beside = Boolean(event?.ctrlKey || event?.metaKey);
    const focus = ref.scene_id ? { scene: ref.scene_id } : { chapter: ref.chapter_id };
    this.ctx.open("plan", plan.doc_id, { beside, focus });
  }

  sceneButton(plan, ref, { roles = true } = {}) {
    const what = `${ref.number} ${ref.title || "Untitled scene"}`;
    const button = h("button", { type: "button", class: "ref ap-scene", title: "Open the plan at this scene (Ctrl-click to open beside)",
      dataset: { fk: `scene:${plan.doc_id}:${ref.scene_id}` } }, what);
    button.addEventListener("click", (event) => this.openScene(plan, ref, event));
    return roles ? [button, h("span", { class: "relation" }, ` · ${rolesText(ref.roles)}`)] : button;
  }

  render() {
    const { data } = this;
    const card = this.view.card;
    const name = card?.title || "This card";
    this.root.hidden = !data.plans.length;
    if (!data.plans.length) {
      this.body.replaceChildren();
      return;
    }
    const hadFocus = this.root.contains(document.activeElement) ? document.activeElement.dataset.fk : null;
    const calendar = this.ctx.store.world?.calendar || { eras: [], months: [] };
    const when = (ref) => ref?.start ? ` (${formatDate(calendar, ref.start)})` : "";
    this.heading.textContent = `Appears in (${plural(data.plans.length, "plan")})`;

    this.body.replaceChildren(roleLegend(), ...data.plans.map((plan) => {
      const title = h("button", { type: "button", class: "ref", dataset: { fk: `plan:${plan.doc_id}` }, title: "Open the plan (Ctrl-click to open beside)" },
        icon("plan", "icon small"), this.ctx.store.getDoc("plan", plan.doc_id)?.title || plan.title);
      title.addEventListener("click", (event) => this.ctx.open("plan", plan.doc_id, { beside: event.ctrlKey || event.metaKey, focus: true }));

      const ends = [h("span", { class: "ap-label" }, "First "), this.sceneButton(plan, plan.first, { roles: false }),
        h("span", { class: "ap-label" }, " · Last "), this.sceneButton(plan, plan.last, { roles: false })];
      const story = plan.first_story
        ? h("p", { class: "ap-ends" }, h("span", { class: "ap-label" }, "In story time: first "),
          this.sceneButton(plan, plan.first_story, { roles: false }), when(plan.first_story),
          h("span", { class: "ap-label" }, " · last "), this.sceneButton(plan, plan.last_story, { roles: false }), when(plan.last_story),
          plan.undated ? h("span", { class: "ap-label" }, ` · ${plan.undated} undated`) : null)
        : null;

      return h("section", { class: "ap-plan", "aria-label": plan.title },
        h("h4", { class: "ap-plan-head" }, title),
        h("p", { class: "ap-counts" }, `${plural(plan.count, "scene")} in ${plan.chapters_with} of ${plural(plan.chapter_count, "chapter")}`),
        h("p", { class: "ap-ends" }, ends),
        story,
        this.strip(plan, name),
        this.sceneList(plan));
    }));
    if (hadFocus) this.root.querySelector(`[data-fk="${CSS.escape(hadFocus)}"]`)?.focus({ preventScroll: true });
  }

  // One cell per chapter, a single Tab stop: ← → Home End move, Enter opens.
  strip(plan, name) {
    const cells = plan.chapters.map((chapter, c) => {
      const cell = plan.presence[c];
      const role = strongestRole(cell?.roles);
      const label = cell
        ? `${chapter.label}: ${rolesText(cell.roles)}, ${plural(cell.scenes, "scene")}`
        : `${chapter.label}: absent`;
      const button = h("button", { type: "button", class: `ap-cell ap-mark is-${role}`, tabindex: c === 0 ? "0" : "-1",
        "aria-label": label, title: label, dataset: { fk: `cell:${plan.doc_id}:${c}` } });
      button.addEventListener("click", (event) => {
        const first = plan.scenes.find((ref) => ref.chapter === c);
        this.openScene(plan, first || { chapter_id: chapter.id }, event);
      });
      return button;
    });
    const strip = h("div", { class: "ap-strip", role: "group", "aria-label": `${name} in each chapter of ${plan.title}` }, cells);
    strip.addEventListener("keydown", (event) => {
      const at = cells.indexOf(document.activeElement);
      if (at < 0) return;
      const to = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: cells.length - 1 }[event.key];
      if (to === undefined) return;
      event.preventDefault();
      const next = cells[Math.max(0, Math.min(to, cells.length - 1))];
      cells.forEach((cell) => cell.setAttribute("tabindex", cell === next ? "0" : "-1"));
      next.focus();
    });
    strip.addEventListener("focusin", (event) => {
      if (cells.includes(event.target)) cells.forEach((cell) => cell.setAttribute("tabindex", cell === event.target ? "0" : "-1"));
    });
    return strip;
  }

  // The scenes, grouped by chapter, in telling order.
  sceneList(plan) {
    const groups = [];
    for (const ref of plan.scenes) {
      if (groups.at(-1)?.chapter !== ref.chapter) groups.push({ chapter: ref.chapter, label: ref.chapter_label, refs: [] });
      groups.at(-1).refs.push(ref);
    }
    const details = h("details", { class: "ap-scenes" },
      h("summary", { dataset: { fk: `list:${plan.doc_id}` } }, `Scenes (${plan.count})`),
      h("ul", { class: "ap-groups" }, groups.map((group) => h("li", {},
        h("span", { class: "ap-chapter" }, group.label),
        h("ul", { class: "link-list" }, group.refs.map((ref) => h("li", {}, this.sceneButton(plan, ref))))))));
    const remembered = this.open.has(`${plan.doc_id}:open`) || (plan.count <= SCENES_OPEN && !this.open.has(`${plan.doc_id}:closed`));
    details.open = remembered;
    details.addEventListener("toggle", () => {
      this.open.delete(`${plan.doc_id}:${details.open ? "closed" : "open"}`);
      this.open.add(`${plan.doc_id}:${details.open ? "open" : "closed"}`);
    });
    return details;
  }

  destroy() {
    clearTimeout(this.timer);
    for (const type of EVENTS) this.ctx.store.removeEventListener(type, this.onNews);
  }
}
