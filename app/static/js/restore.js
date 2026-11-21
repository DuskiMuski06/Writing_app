// Restore and recover (app/storage/restore.py), opened from the Data dialog:
// - restoreDialog: choose the worlds to bring back from a backup (or an uploaded
//   zip), each as a new world (the default) or replacing the world of the same id,
//   which needs its name typed; then follow the restore and show its report;
// - browseDialog: look through one world of a backup (search, kind, type, date),
//   preview an item read-only and restore it as a copy, or with its original id
//   when it's gone from this world.
// Every dialog has its own live region (a modal hides the page's).
import { api } from "./api.js";
import { blocks, blockParts } from "./cardtext.js";
import { h, icon, uid } from "./dom.js";
import { dialogShell } from "./dialogs.js";

const POLL_MS = 400;
const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
const when = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "an unknown date");
const counts = (w) => `${plural(w.cards, "card")}, ${plural(w.documents, "document")}, ${plural(w.words, "word")}${w.maps ? `, ${plural(w.maps, "map")}` : ""}`;

function liveRegion() {
  const live = h("p", { class: "visually-hidden", role: "status", "aria-live": "polite" });
  const say = (text) => {
    live.textContent = "";
    setTimeout(() => { live.textContent = text; }, 30);
  };
  return { live, say };
}

// Tell every window showing a replaced world (this one too) that it changed under it.
function announceReplaced(worldIds) {
  if (!("BroadcastChannel" in window)) return;
  for (const id of worldIds) {
    const channel = new BroadcastChannel(`worldbuilder:${id}`);
    channel.postMessage({ type: "world-restored" });
    channel.close();
  }
}

export async function restoreDialog(name, ctx, { onDone } = {}) {
  const contents = await api.get(`/api/backups/${encodeURIComponent(name)}/contents`);
  const dialog = dialogShell(`Restore from ${contents.label}`);
  dialog.classList.add("bk-dialog", "rs-dialog");
  const { live, say } = liveRegion();
  const body = h("div", { class: "dialog-body bk-body" });
  dialog.append(body, live);

  const rows = contents.worlds.map((world) => {
    const pick = h("input", { type: "checkbox", id: uid("rs-") });
    pick.checked = contents.worlds.length === 1 || world.id === ctx.store.worldId;  // the world open here, to start with
    const group = uid("rs-");
    const asNew = h("input", { type: "radio", name: group, value: "new", id: uid("rs-") });
    asNew.checked = true;
    const replace = h("input", { type: "radio", name: group, value: "replace", id: uid("rs-"), disabled: !world.current });
    const box = h("fieldset", { class: "rs-world" },
      h("legend", {}, h("label", { for: pick.id, class: "rs-pick" }, pick, h("strong", {}, world.name))),
      h("p", { class: "bk-note" }, `In the backup: ${counts(world)}.`,
        world.consistent === false ? " It was copied while edits were arriving; each file in it is whole." : ""),
      h("div", { class: "rs-modes", role: "radiogroup", "aria-label": `How to restore ${world.name}` },
        h("label", { for: asNew.id }, asNew, "As a new world (nothing existing is touched)"),
        h("label", { for: replace.id, class: world.current ? "" : "is-disabled" }, replace,
          world.current
            ? `Replace “${world.current.name}” (now ${counts(world.current)}${world.current.updated_at ? `, changed ${when(world.current.updated_at)}` : ""})`
            : "Replace: there's no world of that id here now")));
    return { world, pick, asNew, replace, box };
  });

  const status = h("p", { class: "bk-status", "aria-hidden": "true" });
  const next = h("button", { type: "button", class: "button primary" }, "Restore…");
  const cancel = h("button", { type: "button", class: "button ghost" }, "Cancel");
  cancel.addEventListener("click", () => dialog.close(""));

  function showChoose() {
    body.replaceChildren(...[
      h("p", { class: "dialog-message" }, `This backup was made ${when(contents.created)}. Choose what to bring back. A safety backup of every world is taken first.`),
      contents.missing.length ? h("p", { class: "bk-warning" }, icon("alert", "icon small"),
        `This backup is incomplete: ${plural(contents.missing.length, "file")} couldn't be read when it was made.`) : null,
      ...rows.map((r) => r.box),
      status,
      h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }), cancel, next),
    ].filter(Boolean));
  }

  next.addEventListener("click", () => {
    const chosen = rows.filter((r) => r.pick.checked);
    if (!chosen.length) {
      status.textContent = "Choose at least one world.";
      say(status.textContent);
      rows[0]?.pick.focus();
      return;
    }
    const replacing = chosen.filter((r) => r.replace.checked);
    if (replacing.length) showConfirm(chosen, replacing);
    else run(chosen.map((r) => ({ world: r.world.id, mode: "new" })));
  });

  function showConfirm(chosen, replacing) {
    const typed = new Map();
    const go = h("button", { type: "button", class: "button danger", disabled: true }, replacing.length === 1 ? `Replace “${replacing[0].world.current.name}”` : "Replace them");
    const back = h("button", { type: "button", class: "button ghost" }, "Back");
    back.addEventListener("click", () => {
      showChoose();
      next.focus();
    });
    const blocks = replacing.map((r) => {
      const current = r.world.current;
      const id = uid("rs-");
      const input = h("input", { id, type: "text", autocomplete: "off", spellcheck: "false" });
      input.addEventListener("input", () => {
        typed.set(r.world.id, input.value);
        go.disabled = !replacing.every((x) => typed.get(x.world.id) === x.world.current.name);
      });
      return h("div", { class: "rs-confirm" },
        h("p", { class: "dialog-message" },
          `Replace “${current.name}”: everything in it now (${counts(current)}${current.updated_at ? `, last changed ${when(current.updated_at)}` : ""}) `
          + `is replaced by the backup's copy from ${when(contents.created)} (${counts(r.world)}). `
          + "Anything changed since then is gone from the world. It stays in the safety backup taken first, so it can be got back."),
        h("div", { class: "form-field" }, h("label", { for: id }, `Type ${current.name} to confirm`), input));
    });
    go.addEventListener("click", () => run(chosen.map((r) => (r.replace.checked
      ? { world: r.world.id, mode: "replace", confirm: typed.get(r.world.id) }
      : { world: r.world.id, mode: "new" }))));
    body.replaceChildren(...blocks, h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }), back, go));
    body.querySelector("input").focus();
    say(`To replace, type the world's name. ${replacing.length === 1 ? "" : `${replacing.length} worlds.`}`);
  }

  async function run(choices) {
    const step = h("p", { class: "bk-status" }, "Starting…");
    body.replaceChildren(h("div", { class: "bk-progress is-busy", role: "progressbar", "aria-label": "Restoring" }, h("div", { class: "bk-progress-bar" })), step);
    say("Restoring…");
    let job;
    try {
      job = (await api.post(`/api/backups/${encodeURIComponent(name)}/restore`, { choices })).job;
      while (job.state === "running") {
        step.textContent = job.step;
        await new Promise((resolve) => setTimeout(resolve, POLL_MS));
        job = await api.get(`/api/backups/restore-jobs/${job.id}`);
      }
    } catch (failure) {
      job = { state: "failed", error: failure.message };
    }
    showReport(job);
  }

  function showReport(job) {
    const close = h("button", { type: "button", class: "button primary" }, "Close");
    close.addEventListener("click", () => dialog.close("done"));
    if (job.state !== "done") {
      body.replaceChildren(h("p", { class: "bk-warning", role: "alert" }, icon("alert", "icon small"), job.error),
        h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }), close));
      say(job.error);
      close.focus();
      return;
    }
    const report = job.report;
    const replaced = report.worlds.filter((w) => w.ok && w.mode === "replace").map((w) => w.world_id);
    const items = report.worlds.map((w) => {
      if (!w.ok) {
        return h("li", {}, h("strong", {}, `${w.name}: not restored. `), "The world is as it was.",
          h("ul", { class: "rs-problems" }, w.problems.slice(0, 20).map((p) => h("li", {}, p)),
            w.problems.length > 20 ? h("li", {}, `and ${w.problems.length - 20} more`) : null));
      }
      const link = h("a", { href: `/worlds/${encodeURIComponent(w.world_id)}` }, w.mode === "new" ? "Open it" : "Open it (reloads)");
      return h("li", {}, icon("check", "icon small"),
        w.mode === "new" ? `Restored as a new world, “${w.name}” (${counts(w)}). ` : `Replaced “${w.name}” with the backup's copy (${counts(w)}). `, link);
    });
    const ok = report.worlds.filter((w) => w.ok).length;
    const summary = `${ok} of ${report.worlds.length} ${report.worlds.length === 1 ? "world" : "worlds"} restored. The safety backup taken first is ${report.pre_restore}.`;
    body.replaceChildren(h("p", { class: "dialog-message" }, summary), h("ul", { class: "rs-report" }, items),
      replaced.length ? h("p", { class: "bk-note" }, "Other windows showing a replaced world are told to reload it.") : null,
      h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }), close));
    say(summary);
    close.focus();
    announceReplaced(replaced);
    onDone?.(report);
  }

  showChoose();
  document.body.append(dialog);
  dialog.showModal();
  (rows.find((r) => r.pick.checked)?.asNew || rows[0]?.pick || next).focus();
  return dialog;
}

// --- recovering single items ---

const KIND_NAMES = { card: "Cards", document: "Documents", word: "Words" };

export async function browseDialog(record, ctx) {
  const name = record.name;
  const contents = await api.get(`/api/backups/${encodeURIComponent(name)}/contents`);
  const dialog = dialogShell(`Recover from ${contents.label}`);
  dialog.classList.add("bk-dialog", "rs-browse");
  const { live, say } = liveRegion();

  const worldSelect = h("select", { id: uid("rs-") }, contents.worlds.map((w) => h("option", { value: w.id }, w.name)));
  const preferred = contents.worlds.find((w) => w.id === ctx.store.worldId) || contents.worlds[0];
  if (preferred) worldSelect.value = preferred.id;
  const search = h("input", { type: "search", id: uid("rs-"), autocomplete: "off", placeholder: "Title, spelling…" });
  const kind = h("select", { id: uid("rs-") }, h("option", { value: "" }, "Everything"),
    Object.entries(KIND_NAMES).map(([value, label]) => h("option", { value }, label)));
  const type = h("select", { id: uid("rs-") }, h("option", { value: "" }, "Any type"));
  const sort = h("select", { id: uid("rs-") }, h("option", { value: "date" }, "Newest first"), h("option", { value: "title" }, "By title"));
  const list = h("ul", { class: "rs-items", role: "listbox", "aria-label": "Items in the backup", tabindex: "0" });
  const count = h("p", { class: "bk-note", "aria-hidden": "true" });
  const preview = h("div", { class: "rs-preview", tabindex: "-1" }, h("p", { class: "bk-note" }, "Choose an item to see it here."));
  const field = (control, text) => h("div", { class: "form-field" }, h("label", { for: control.id }, text), control);

  dialog.append(h("div", { class: "dialog-body bk-body" },
    h("p", { class: "dialog-message" }, `Items come back into this world (${ctx.store.world?.name || "the open world"}). References from other items to them aren't put back; add them again where you need them.`),
    h("div", { class: "rs-filters" },
      contents.worlds.length > 1 ? field(worldSelect, "World in the backup") : null,
      field(search, "Search"), field(kind, "Kind"), field(type, "Type"), field(sort, "Order")),
    count,
    h("div", { class: "rs-split" }, list, preview)), live);

  let items = [];
  let shown = [];
  let current = -1;

  async function load() {
    count.textContent = "Reading the backup…";
    const answer = await api.get(`/api/backups/${encodeURIComponent(name)}/worlds/${encodeURIComponent(worldSelect.value)}/items?target=${encodeURIComponent(ctx.store.worldId)}`);
    items = answer.items;
    const types = [...new Set(items.map((i) => i.subtitle))].sort();
    type.replaceChildren(h("option", { value: "" }, "Any type"), types.map((t) => h("option", { value: t }, t)));
    filter();
  }

  function filter() {
    const q = search.value.trim().toLowerCase();
    shown = items.filter((i) => (!kind.value || i.kind === kind.value) && (!type.value || i.subtitle === type.value)
      && (!q || i.title.toLowerCase().includes(q)));
    shown.sort(sort.value === "title"
      ? (a, b) => a.title.localeCompare(b.title)
      : (a, b) => (b.updated_at || "").localeCompare(a.updated_at || ""));
    current = shown.length ? 0 : -1;
    list.replaceChildren(...shown.slice(0, 300).map((item, index) => h("li", {
      role: "option", id: `rs-item-${index}`, "aria-selected": String(index === current), dataset: { index: String(index) },
    }, h("span", { class: "rs-item-title" }, item.title || "(untitled)"),
      h("span", { class: "bk-note" }, `${item.kind === "document" ? item.subtitle : item.kind === "word" ? `word · ${item.subtitle}` : item.subtitle}`
        + ` · ${when(item.updated_at)}${item.exists ? "" : " · not in this world now"}`))));
    list.setAttribute("aria-activedescendant", current >= 0 ? `rs-item-${current}` : "");
    count.textContent = `${plural(shown.length, "item")}${shown.length > 300 ? "; the first 300 are listed" : ""}`;
    say(count.textContent);
  }

  function pick(index) {
    if (index < 0 || index >= Math.min(shown.length, 300)) return;
    current = index;
    for (const li of list.children) li.setAttribute("aria-selected", String(li.dataset.index === String(index)));
    list.setAttribute("aria-activedescendant", `rs-item-${index}`);
    list.children[index]?.scrollIntoView({ block: "nearest" });
  }

  async function open(index) {
    const item = shown[index];
    if (!item) return;
    pick(index);
    preview.replaceChildren(h("p", { class: "bk-note" }, "Reading…"));
    let detail;
    try {
      detail = (await api.get(`/api/backups/${encodeURIComponent(name)}/worlds/${encodeURIComponent(worldSelect.value)}/items/${item.kind}/${encodeURIComponent(item.id)}`)).item;
    } catch (failure) {
      preview.replaceChildren(h("p", { class: "bk-warning", role: "alert" }, icon("alert", "icon small"), failure.message));
      return;
    }
    const copy = h("button", { type: "button", class: "button primary small" }, "Restore as copy");
    copy.addEventListener("click", () => bringBack(item, "copy"));
    const original = item.exists ? null : h("button", { type: "button", class: "button ghost small" }, "Restore with its original id");
    original?.addEventListener("click", () => bringBack(item, "original"));
    preview.replaceChildren(h("div", { class: "rs-preview-head" },
      h("h3", {}, item.title || "(untitled)"),
      h("p", { class: "bk-note" }, `${item.kind === "card" ? `Card · ${item.subtitle}` : item.kind === "word" ? `Word in ${item.subtitle}` : `Document · ${item.subtitle}`} · saved ${when(item.updated_at)}`),
      h("div", { class: "bk-actions" }, copy, original),
      item.exists ? h("p", { class: "bk-note" }, "It's still in this world; a copy comes back beside it.") : h("p", { class: "bk-note" }, "It's not in this world now.")),
    readOnly(item.kind, detail));
    say(`${item.title}. Read-only preview.`);
  }

  async function bringBack(item, mode) {
    try {
      const result = await api.post(`/api/worlds/${encodeURIComponent(ctx.store.worldId)}/recover`,
        { source: name, world: worldSelect.value, kind: item.kind, id: item.id, mode });
      await ctx.store.refreshDocuments().catch(() => {});
      if (result.kind === "word") ctx.store.lexiconChanged(result.language_id);
      const openIt = h("button", { type: "button", class: "button ghost small" }, "Open it");
      openIt.addEventListener("click", () => {
        dialog.close("");
        if (result.kind === "card") ctx.open("card", result.id);
        else if (result.kind === "document") ctx.open(result.doc_kind, result.id);
        else ctx.open("language", result.language_id);
      });
      preview.append(h("div", { class: "rs-done", role: "group", "aria-label": "Restored" },
        h("p", {}, icon("check", "icon small"), `Restored “${result.title}”.`),
        h("ul", {}, result.notes.map((n) => h("li", {}, n))), openIt));
      say(`Restored ${result.title}. ${result.notes.join(" ")}`);
      openIt.focus();
      const fresh = await api.get(`/api/backups/${encodeURIComponent(name)}/worlds/${encodeURIComponent(worldSelect.value)}/items?target=${encodeURIComponent(ctx.store.worldId)}`);
      items = fresh.items;
    } catch (failure) {
      preview.append(h("p", { class: "bk-warning", role: "alert" }, icon("alert", "icon small"), failure.message));
      say(failure.message);
    }
  }

  list.addEventListener("click", (event) => {
    const li = event.target.closest("li[data-index]");
    if (li) open(Number(li.dataset.index));
  });
  list.addEventListener("keydown", (event) => {
    const last = Math.min(shown.length, 300) - 1;
    const moves = { ArrowDown: current + 1, ArrowUp: current - 1, Home: 0, End: last };
    if (event.key in moves) {
      event.preventDefault();
      pick(Math.max(0, Math.min(last, moves[event.key])));
    } else if (event.key === "Enter" && current >= 0) {
      event.preventDefault();
      open(current).then(() => preview.querySelector("button")?.focus());
    }
  });
  for (const control of [kind, type, sort]) control.addEventListener("change", filter);
  search.addEventListener("input", filter);
  worldSelect.addEventListener("change", () => load());

  document.body.append(dialog);
  dialog.showModal();
  search.focus();
  load().catch((failure) => {
    count.textContent = `Couldn't read the backup. ${failure.message}`;
    say(count.textContent);
  });
  return dialog;
}

// A read-only view of an item as stored: text through textContent only.
function readOnly(kind, item) {
  const out = h("div", { class: "rs-read" });
  const para = (label, text) => (text ? h("p", {}, h("span", { class: "bk-note" }, `${label}: `), text) : null);
  if (kind === "card") {
    out.append(...[
      para("Aliases", (item.aliases || []).join(", ")),
      para("Tags", (item.tags || []).join(", ")),
      Object.keys(item.fields || {}).length ? h("table", { class: "rs-fields" }, h("caption", { class: "visually-hidden" }, "Properties"),
        h("tbody", {}, Object.entries(item.fields).map(([key, value]) => h("tr", {}, h("th", { scope: "row" }, key),
          h("td", {}, typeof value === "string" ? value : JSON.stringify(value)))))) : null,
      ...blocks(item).map((block) => {
        const parts = blockParts(block);
        const title = parts.find((p) => p.heading);
        return h("section", { class: "rs-section" }, title ? h("h4", {}, title.text) : null,
          parts.filter((p) => !p.heading).map((p) => h("p", { class: "rs-body" }, p.text)));
      }),
    ].filter(Boolean));
  } else if (kind === "word") {
    out.append(...[
      para("Pronunciation", item.pronunciation), para("Part of speech", item.part_of_speech),
      h("ol", {}, (item.senses || []).map((s) => h("li", {}, s.definition, s.example ? h("em", {}, ` ${s.example}`) : null))),
      ...(item.sections || []).map((s) => h("section", { class: "rs-section" }, s.heading ? h("h4", {}, s.heading) : null, h("p", { class: "rs-body" }, s.body))),
    ].filter(Boolean));
  } else {
    const data = item.data || {};
    const facts = [];
    if (data.chapters) facts.push(`${plural(data.chapters.length, "chapter")}, ${plural(data.chapters.reduce((n, c) => n + (c.scenes || []).length, 0), "scene")}`);
    if (data.entries) facts.push(plural(data.entries.length, "entry").replace("entrys", "entries"));
    if (data.items) facts.push(plural(data.items.length, "card") + " placed");
    out.append(h("p", {}, `A ${item.kind}${facts.length ? `: ${facts.join(", ")}` : ""}.`));
    for (const chapter of (data.chapters || []).slice(0, 50)) {
      out.append(h("p", { class: "rs-body" }, h("strong", {}, chapter.title || "Chapter"), (chapter.scenes || []).map((s) => `\n· ${s.title || "Untitled scene"}`).join("")));
    }
  }
  return out;
}

// Upload a zip from elsewhere, then the same restore dialog.
export function pickUpload(ctx, { onDone, onError } = {}) {
  const input = h("input", { type: "file", accept: ".zip,application/zip", hidden: true });
  input.addEventListener("change", async () => {
    const file = input.files?.[0];
    input.remove();
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    try {
      const response = await fetch("/api/backups/upload", { method: "POST", body: form });
      const answer = await response.json();
      if (!response.ok) throw new Error(answer?.detail?.errors?.file || answer?.detail || `Upload failed (${response.status})`);
      await restoreDialog(answer.name, ctx, { onDone });
    } catch (failure) {
      onError?.(failure.message);
    }
  });
  document.body.append(input);
  input.click();
}
