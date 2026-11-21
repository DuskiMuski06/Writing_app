// Version history (B4; app/storage/history.py): an item's earlier versions, each
// beside the item as it is now (a word-level comparison of its text and a table
// of its other changes), a read-only preview that keeps the card-name and
// dictionary marks, copying text out, and restoring one. What's there now is
// kept as a version first, so a restore can be undone from here too.
//
// openHistory(ctx, { kind, id, title }): kind is card, document, word or world
// (id "world"); ctx: { store, notify }.
import { api, urls } from "./api.js";
import { formatDate } from "./calendar.js";
import { watch as markText } from "./detect.js";
import { blocks, blockParts } from "./cardtext.js";
import { announce, h, icon, iconButton, uid } from "./dom.js";
import { confirmDialog, dialogShell } from "./dialogs.js";

const NOUNS = { card: "card", document: "document", word: "word", world: "world's settings", chapter: "chapter" };
const META = new Set(["id", "revision", "updated_at", "created_at", "schema_version", "kind", "language_id"]);
const LABELS = {
  title: "Title", name: "Name", heading: "Heading", body: "Text", description: "Description", summary: "Summary",
  notes: "Notes", pov: "Point of view", place: "Place", place_id: "Place", card_id: "Card", cards: "Cards present",
  aliases: "Aliases", tags: "Tags", spelling: "Spelling", pronunciation: "Pronunciation", part_of_speech: "Part of speech",
  definition: "Definition", example: "Example", senses: "Senses", subsenses: "Sub-senses", sections: "Sections",
  chapters: "Chapters", scenes: "Scenes", entries: "Entries", status: "Status", start: "Start", end: "End",
  card_types: "Card types", relation_types: "Relation types", folders: "Folders", calendar: "Calendar", style: "Style",
  fields: "Properties", label: "Label", value: "Value", data: "", visible: "Shown to readers", folder_id: "Folder",
};
const WORKING = "Working out what changed…";
const LONG = 80;            // characters: a longer text is compared word by word, not in the table
const MOST_ROWS = 300;      // rows of changes shown at once
const when = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "");
const label = (key) => (key in LABELS ? LABELS[key] : key.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()));

// --- comparing text, word by word ---

// [{ type: "same" | "del" | "ins", text }] turning `before` into `after`.
export function diffWords(before, after) {
  // Words with the spaces after them, so a lone space never pairs two changes up.
  const a = String(before || "").match(/\s+|\S+\s*/g) || [];
  const b = String(after || "").match(/\s+|\S+\s*/g) || [];
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start += 1;
  let endA = a.length;
  let endB = b.length;
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) { endA -= 1; endB -= 1; }
  const parts = [];
  const push = (type, text) => {
    if (!text) return;
    const last = parts[parts.length - 1];
    if (last && last.type === type) last.text += text;
    else parts.push({ type, text });
  };
  push("same", a.slice(0, start).join(""));
  const midA = a.slice(start, endA);
  const midB = b.slice(start, endB);
  if (midA.length * midB.length > 2_000_000) {
    // Too long to line up word by word: the changed stretch as a whole.
    push("del", midA.join(""));
    push("ins", midB.join(""));
  } else {
    const n = midA.length;
    const m = midB.length;
    const lcs = new Uint32Array((n + 1) * (m + 1));
    for (let i = n - 1; i >= 0; i -= 1) {
      for (let j = m - 1; j >= 0; j -= 1) {
        lcs[i * (m + 1) + j] = midA[i] === midB[j] ? lcs[(i + 1) * (m + 1) + j + 1] + 1
          : Math.max(lcs[(i + 1) * (m + 1) + j], lcs[i * (m + 1) + j + 1]);
      }
    }
    let i = 0;
    let j = 0;
    while (i < n && j < m) {
      if (midA[i] === midB[j]) { push("same", midA[i]); i += 1; j += 1; }
      else if (lcs[(i + 1) * (m + 1) + j] >= lcs[i * (m + 1) + j + 1]) { push("del", midA[i]); i += 1; }
      else { push("ins", midB[j]); j += 1; }
    }
    while (i < n) { push("del", midA[i]); i += 1; }
    while (j < m) { push("ins", midB[j]); j += 1; }
  }
  push("same", a.slice(endA).join(""));
  return parts;
}

function diffNode(before, after) {
  return h("div", { class: "hs-text" }, diffWords(before, after).map((part) => {
    if (part.type === "same") return part.text;
    const tag = part.type === "del" ? "del" : "ins";
    return h(tag, {}, h("span", { class: "visually-hidden" }, part.type === "del" ? " [only in this version: " : " [only now: "),
      part.text, h("span", { class: "visually-hidden" }, "] "));
  }));
}

// --- what an item holds, as labelled values ---

function cardTitle(store, id) {
  return store.getDoc("card", id)?.title;
}

function show(store, value, field) {
  if (value === null || value === undefined || value === "" || (Array.isArray(value) && !value.length)) return "";
  if (field?.kind === "card_ref") return cardTitle(store, value) || "(a card no longer here)";
  if (field?.kind === "card_refs") {
    const ids = Array.isArray(value) ? value : [value];
    return ids.filter((id) => id).map((id) => cardTitle(store, id) || "(a card no longer here)").join(", ");
  }
  if (field?.kind === "world_date" && typeof value === "object") return formatDate(store.world?.calendar, value) || JSON.stringify(value);
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (Array.isArray(value)) return value.map((v) => show(store, v)).filter(Boolean).join(", ");
  if (typeof value === "object") return Object.values(value).map((v) => show(store, v)).filter(Boolean).join(" ");
  if (typeof value === "string" && /^[a-z0-9][a-z0-9-]*-[0-9a-f]{6}$/.test(value) && cardTitle(store, value)) return cardTitle(store, value);
  return String(value);
}

// Map key → { label, value (shown), text (true for long text) } for one version.
function entries(store, kind, item) {
  const out = new Map();
  const put = (key, name, value, isText = false) => out.set(key, { label: name, value: value ?? "", text: isText || String(value ?? "").length > LONG || String(value ?? "").includes("\n") });
  if (!item) return out;
  if (kind === "card") {
    const type = store.world?.card_types?.find((t) => t.id === item.type);
    put("title", "Title", item.title);
    put("type", "Type", type?.name || item.type);
    put("aliases", "Aliases", (item.aliases || []).join(", "));
    put("tags", "Tags", (item.tags || []).join(", "));
    put("visible", "Shown to readers", item.visible === false ? "No" : "Yes");
    for (const [key, value] of Object.entries(item.fields || {})) {
      const field = type?.fields?.find((f) => f.key === key);
      put(`field:${key}`, field?.label || key, show(store, value, field), field?.kind === "longtext");
    }
    for (const prop of item.custom_properties || []) {
      const typed = prop.kind && prop.kind !== "text";
      put(`prop:${prop.id}`, prop.label || "Own property", typed ? show(store, prop.value, prop) : prop.value, prop.kind === "longtext");
    }
    (item.links || []).forEach((link) => put(`link:${link.relation}:${link.target_card_id}`, "Link",
      `${link.relation} ${cardTitle(store, link.target_card_id) || "(a card no longer here)"}`));
    // Text blocks keep the keys sections had, so a version from before blocks lines up by id.
    let textN = 0;
    for (const block of blocks(item)) {
      const parts = blockParts(block);
      if (block.kind === "text") {
        textN += 1;
        const body = parts.find((p) => p.slot === "body");
        put(`section:${block.id}`, (typeof block.title === "string" && block.title) || `Section ${textN}`, body?.text ?? "", true);
      } else {
        for (const part of parts) put(`block:${block.id}:${part.slot}`, part.label, part.text, true);
      }
    }
    const images = item.images || [];
    const imageName = (image) => image.original_name || image.file;
    images.forEach((image) => put(`image:${image.id}`, `Image ${imageName(image)}`, image.caption || "(no caption)"));
    if (images.length > 1) put("image-order", "Order of images", images.map(imageName).join(", "));
    const main = images.find((image) => image.id === item.hero_image);
    put("image-main", "Main image", main ? imageName(main) : "");
    return out;
  }
  if (kind === "chapter") {
    // A chapter's written text (manuscript): the text, compared word by word.
    put("text", "Text", item.text, true);
    put("language", "Language", item.language || "The world's default");
    put("target", "Word target", item.target ? item.target.toLocaleString() : "");
    return out;
  }
  if (kind === "word") {
    put("spelling", "Spelling", item.spelling);
    put("pronunciation", "Pronunciation", item.pronunciation);
    put("part_of_speech", "Part of speech", item.part_of_speech);
    (item.senses || []).forEach((sense, n) => {
      put(`sense:${sense.id}:definition`, `Sense ${n + 1}`, sense.definition, true);
      if (sense.example) put(`sense:${sense.id}:example`, `Sense ${n + 1}, example`, sense.example, true);
      (sense.subsenses || []).forEach((sub, k) => put(`sub:${sub.id}`, `Sense ${n + 1}.${k + 1}`, [sub.definition, sub.example].filter(Boolean).join("\n"), true));
    });
    (item.sections || []).forEach((section, n) => put(`section:${section.id}`, section.heading || `Section ${n + 1}`, section.body, true));
    (item.relations || []).forEach((r) => put(`rel:${r.type}:${r.target_word_id}`, "Link",
      `${r.type.replace(/_/g, " ")} ${store.words?.get(r.target_word_id)?.word?.spelling || "another word"}`));
    return out;
  }
  // Documents and world settings: every value, labelled by where it sits.
  const walk = (value, key, path) => {
    if (Array.isArray(value)) {
      if (value.length && value.every((v) => v && typeof v === "object" && "id" in v)) {
        // A note on a canvas has no title: "Note", and its text is what's compared.
        value.forEach((v, i) => walk(v, `${key}/${v.id}`, [...path, "text" in v && !v.card_id ? `Note ${i + 1}` : `“${v.title || v.name || v.heading || v.label || i + 1}”`]));
      } else if (value.every((v) => v === null || typeof v !== "object")) {
        put(key, path.join(" › "), value.map((v) => show(store, v)).join(", "));
      } else {
        value.forEach((v, i) => walk(v, `${key}/${i}`, [...path, String(i + 1)]));
      }
    } else if (value && typeof value === "object") {
      for (const [k, v] of Object.entries(value)) {
        if (META.has(k) || k === "folder_id") continue;
        const name = label(k);
        walk(v, `${key}/${k}`, name ? [...path, name] : path);
      }
    } else {
      put(key, path.join(" › ") || "Value", show(store, value));
    }
  };
  walk(item, "", []);
  return out;
}

// --- the dialog ---

export function openHistory(ctx, { kind, id, title }) {
  const { store } = ctx;
  // A chapter's id is "<plan id>~<chapter id>"; its history lives under both.
  const base = kind === "chapter"
    ? `${urls.world(store.worldId)}/history/chapter/${id.split("~").map(encodeURIComponent).join("/")}`
    : `${urls.world(store.worldId)}/history/${kind}/${encodeURIComponent(id)}`;
  const intro = uid("hs-");
  const dialog = dialogShell(`Version history: ${title || NOUNS[kind]}`, intro);
  dialog.classList.add("bk-dialog", "hs-dialog");
  const live = h("p", { class: "visually-hidden", role: "status", "aria-live": "polite" });
  const say = (text) => {
    live.textContent = "";
    setTimeout(() => { live.textContent = text; }, 30);
  };
  const list = h("ul", { class: "hs-list", role: "listbox", "aria-label": "Versions" });
  const tabs = h("div", { class: "hs-tabs", role: "tablist", "aria-label": "Show" });
  const changesTab = h("button", { type: "button", role: "tab", id: uid("hs-tab-"), class: "hs-tab" }, "Changes from now");
  const previewTab = h("button", { type: "button", role: "tab", id: uid("hs-tab-"), class: "hs-tab" }, "Preview");
  tabs.append(changesTab, previewTab);
  const panel = h("div", { class: "hs-panel", role: "tabpanel", tabindex: "0" });
  const restoreButton = h("button", { type: "button", class: "button primary" }, icon("restore", "icon small"), "Restore this version…");
  const copyAll = h("button", { type: "button", class: "button ghost" }, icon("copy", "icon small"), "Copy all its text");
  const heading = h("p", { class: "hs-heading" });
  dialog.append(h("div", { class: "dialog-body bk-body hs-body" },
    h("p", { id: intro, class: "dialog-message" },
      `Earlier versions of this ${NOUNS[kind]} are kept as you work: when you save after 5 minutes, whenever something is removed, `
      + "and before a restore, a sweep or a change made to many cards at once. Up to 60 are kept; after 30 days, one a day."),
    kind === "card" ? h("p", { class: "bk-note" }, "Image files aren't kept in history, but their captions, order and main image are. Restoring brings those back, with any images deleted since that are still in the trash. Images added since stay. Its folder stays as it is now.") : null,
    h("div", { class: "hs-columns" },
      h("div", { class: "hs-side" }, list),
      h("div", { class: "hs-main" }, heading, tabs, panel, h("div", { class: "bk-actions hs-actions" }, restoreButton, copyAll))),
    live));

  let data = null;          // the listing
  let selected = "";        // a version's name, or "" for now
  let shown = null;         // { version, current } for the selected version
  let view = "changes";
  let stops = [];           // marks to stop when the panel is redrawn

  function clearMarks() {
    for (const stop of stops) stop();
    stops = [];
  }

  let toMark = [];  // marked once they're on the page
  function marked(el) {
    toMark.push(el);
    return el;
  }

  function copyButton(name, text) {
    const button = iconButton("copy", `Copy ${name}`, { class: "icon-button hs-copy" });
    button.addEventListener("click", () => copy(text, name));
    return button;
  }

  async function copy(text, name) {
    try {
      await navigator.clipboard.writeText(text);
      say(`Copied ${name}.`);
    } catch {
      say("Couldn't copy here; select the text and press Ctrl+C.");
    }
  }

  function option(entry) {
    const isNow = entry === null;
    const name = isNow ? "" : entry.name;
    const node = h("li", { role: "option", id: uid("hs-v-"), class: "hs-option", tabindex: "-1", dataset: { name } },
      h("span", { class: "hs-when" }, isNow ? "Now" : when(entry.saved_at || entry.replaced_at)),
      h("span", { class: "hs-summary" }, isNow ? data.current.summary || "" : entry.summary ?? WORKING),
      !isNow && entry.note ? h("span", { class: "hs-note" }, entry.note) : null);
    node.setAttribute("aria-selected", "false");
    node.addEventListener("click", () => select(name, { focus: true }));
    node.addEventListener("keydown", (event) => {
      const options = [...list.querySelectorAll("[role=option]")];
      const at = options.indexOf(node);
      const go = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: options.length - 1 }[event.key];
      if (go === undefined) return;
      event.preventDefault();
      const next = options[Math.max(0, Math.min(options.length - 1, go))];
      select(next.dataset.name, { focus: true });
    });
    return node;
  }

  function renderList() {
    list.replaceChildren(option(null), ...data.versions.map((v) => option(v)));
    if (!data.versions.length) list.append(h("li", { class: "bk-note hs-empty", role: "presentation" }, "No earlier versions kept yet."));
  }

  async function select(name, { focus = false, quiet = false } = {}) {
    selected = name;
    for (const node of list.querySelectorAll("[role=option]")) {
      const on = node.dataset.name === name;
      node.setAttribute("aria-selected", String(on));
      node.tabIndex = on ? 0 : -1;
      if (on && focus) node.focus();
    }
    restoreButton.disabled = !name || !data.exists;
    const entry = data.versions.find((v) => v.name === name);
    heading.textContent = name ? `The version saved ${when(entry?.saved_at || entry?.replaced_at)} (revision ${entry?.revision})` : "Now";
    changesTab.disabled = !name;
    if (!name) {
      view = "preview";
      shown = { version: null, current: (await api.get(`${base}?item=1`)).item };
    } else {
      shown = await api.get(`${base}/${encodeURIComponent(name)}`);
    }
    if (selected !== name) return;  // another was chosen meanwhile
    render();
    if (!quiet) say(name ? `Version of ${when(entry?.saved_at || entry?.replaced_at)}: ${entry?.summary ?? WORKING}` : "Now.");
  }

  function setTab(next, { focus = false } = {}) {
    view = next;
    render();
    if (focus) (next === "changes" ? changesTab : previewTab).focus();
  }

  for (const [tab, name] of [[changesTab, "changes"], [previewTab, "preview"]]) {
    tab.addEventListener("click", () => setTab(name));
    tab.addEventListener("keydown", (event) => {
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      event.preventDefault();
      const other = name === "changes" ? "preview" : "changes";
      if (other === "changes" && changesTab.disabled) return;
      setTab(other, { focus: true });
    });
  }

  function render() {
    clearMarks();
    if (!selected) view = "preview";
    const onChanges = view === "changes";
    changesTab.setAttribute("aria-selected", String(onChanges));
    previewTab.setAttribute("aria-selected", String(!onChanges));
    changesTab.tabIndex = onChanges ? 0 : -1;
    previewTab.tabIndex = onChanges ? -1 : 0;
    panel.setAttribute("aria-labelledby", (onChanges ? changesTab : previewTab).id);
    const item = selected ? shown.version : shown.current;
    copyAll.disabled = !item;
    toMark = [];
    panel.replaceChildren(...(onChanges ? renderChanges() : renderPreview(item)));
    for (const el of toMark) stops.push(markText(el, kind === "card" ? { card: id } : {}));
  }

  function renderChanges() {
    const before = entries(store, kind, shown.version);
    const now = entries(store, kind, shown.current);
    if (!shown.current) return [h("p", { class: "bk-note" }, `This ${NOUNS[kind]} isn't here now (it may be in the trash), so there's nothing to compare with.`)];
    const rows = [];
    const texts = [];
    for (const key of new Set([...before.keys(), ...now.keys()])) {
      const a = before.get(key);
      const b = now.get(key);
      if ((a?.value ?? "") === (b?.value ?? "")) continue;
      if (a?.text || b?.text) texts.push({ key, label: (a || b).label, a: a?.value ?? "", b: b?.value ?? "", gone: !b, added: !a });
      else rows.push([(a || b).label, a?.value ?? "", b?.value ?? ""]);
    }
    // A text only in this version and one only now, of the same sort (sections
    // saved without their ids, say), are compared with each other, in order.
    const unpaired = texts.filter((t) => t.added);
    for (let i = 0; i < texts.length; i += 1) {
      const gone = texts[i];
      if (!gone.gone) continue;
      const sort = gone.key.split(":")[0];
      const match = unpaired.find((t) => t.key.split(":")[0] === sort);
      if (!match) continue;
      unpaired.splice(unpaired.indexOf(match), 1);
      texts.splice(texts.indexOf(match), 1);
      texts[i] = { ...gone, label: match.label, b: match.b, gone: false, added: false };
    }
    if (!rows.length && !texts.length) return [h("p", { class: "bk-note" }, "This version is the same as now.")];
    const out = [];
    if (rows.length) {
      out.push(h("table", { class: "bk-table hs-table" }, h("caption", {}, `Other changes (${rows.length})`),
        h("thead", {}, h("tr", {}, ["", "This version", "Now"].map((t) => h("th", { scope: "col" }, t)))),
        h("tbody", {}, rows.slice(0, MOST_ROWS).map(([name, a, b]) => h("tr", {},
          h("th", { scope: "row" }, name), h("td", {}, a || h("span", { class: "hs-none" }, "(empty)")),
          h("td", {}, b || h("span", { class: "hs-none" }, "(empty)")))))));
      if (rows.length > MOST_ROWS) out.push(h("p", { class: "bk-note" }, `And ${rows.length - MOST_ROWS} more.`));
    }
    for (const t of texts.slice(0, MOST_ROWS)) {
      const note = t.gone ? " (not there now)" : t.added ? " (added since)" : "";
      out.push(h("section", { class: "hs-block" },
        h("div", { class: "hs-block-head" }, h("h3", {}, t.label, h("span", { class: "hs-none" }, note)), t.a ? copyButton(`${t.label} from this version`, t.a) : null),
        diffNode(t.a, t.b)));
    }
    if (texts.length > MOST_ROWS) out.push(h("p", { class: "bk-note" }, `And ${texts.length - MOST_ROWS} more texts changed.`));
    out.push(h("p", { class: "bk-note hs-key" }, h("del", {}, "Struck through"), ": only in this version. ", h("ins", {}, "Underlined"), ": only now."));
    return out;
  }

  function renderPreview(item) {
    if (!item) return [h("p", { class: "bk-note" }, "Nothing to show.")];
    const all = entries(store, kind, item);
    const rows = [];
    const blocks = [];
    for (const entry of all.values()) {
      if (!entry.value) continue;
      if (entry.text) blocks.push(entry);
      else rows.push(entry);
    }
    const out = [];
    if (rows.length) {
      out.push(h("table", { class: "bk-table hs-table" }, h("caption", {}, "Details"),
        h("tbody", {}, rows.slice(0, MOST_ROWS).map((r) => h("tr", {}, h("th", { scope: "row" }, r.label), h("td", {}, r.value))))));
    }
    for (const block of blocks.slice(0, MOST_ROWS)) {
      out.push(h("section", { class: "hs-block" },
        h("div", { class: "hs-block-head" }, h("h3", {}, block.label), copyButton(block.label, block.value)),
        marked(h("div", { class: "hs-text" }, block.value))));
    }
    if (blocks.length > MOST_ROWS || rows.length > MOST_ROWS) out.push(h("p", { class: "bk-note" }, "Only the first part is shown."));
    return out;
  }

  copyAll.addEventListener("click", () => {
    const item = selected ? shown?.version : shown?.current;
    const text = [...entries(store, kind, item).values()].filter((e) => e.value).map((e) => `${e.label}\n${e.value}`).join("\n\n");
    copy(text, "all its text");
  });

  restoreButton.addEventListener("click", async () => {
    const entry = data.versions.find((v) => v.name === selected);
    if (!entry) return;
    const sure = await confirmDialog({
      title: "Restore this version?",
      message: `Make the version saved ${when(entry.saved_at || entry.replaced_at)} the current one? What's there now is kept as a version first, so you can undo this from here.`,
      confirmLabel: "Restore", danger: false,
    });
    if (!sure) return;
    restoreButton.disabled = true;
    try {
      // Typing not saved yet goes first, so it's in the version kept before the restore.
      await store.flushAll().catch(() => {});
      const session = kind === "card" ? store.sessions.get(id) : kind === "word" ? store.wordSessions.get(id)
        : kind === "chapter" ? { hasUnsaved: store.hasUnsaved } : store.docSessions?.get(id);
      if (session && (session.hasUnsaved || session.status === "conflict" || session.status === "error")) {
        throw new Error(`Your latest changes to this ${NOUNS[kind]} aren't saved yet, so nothing was restored. Let them save (or sort out the problem shown) and try again.`);
      }
      const fresh = await api.get(`${base}/${encodeURIComponent(selected)}`);
      const result = await api.post(`${base}/${encodeURIComponent(selected)}/restore`, { base_revision: kind === "world" ? null : fresh.current?.revision });
      await publish(result.item);
      const text = [`Restored the version saved ${when(entry.saved_at || entry.replaced_at)}.`, ...result.notes].join(" ");
      await load({ quiet: true });  // the newest version now is what was there just before: Restore on it undoes this
      announce(text);
      say(text);
      if (result.notes.length) ctx.notify(text, { icon: "alert" });
    } catch (failure) {
      const text = failure.status === 409 ? "It was changed meanwhile (here or in another window). Look again and restore if you still want to." : failure.message;
      say(`Not restored. ${text}`);
      ctx.notify(`Couldn't restore that version. ${text}`, { icon: "alert" });
      restoreButton.disabled = false;
      if (failure.status === 409) await load({ pick: selected });
    }
  });

  async function publish(item) {
    if (kind === "chapter") {
      // Open editors take it as one undoable edit (manuscript/session.js).
      const [planId, chapterId] = id.split("~");
      store.emit("chapter", { planId, chapterId, chapter: item, origin: "server" });
    } else if (kind === "card") {
      store.setCard(item, "server");
    } else if (kind === "word") {
      await store.refreshWord(item.language_id, item.id).catch(() => store.setWord(item, "server"));
      store.lexiconChanged(item.language_id);
    } else if (kind === "document") {
      store.setDocument(item, "server");
      await store.refreshDocuments().catch(() => {});
    } else {
      await store.refreshWorld().catch(() => {});
    }
  }

  async function load({ pick, quiet = false } = {}) {
    data = await api.get(base);
    renderList();
    const first = pick ?? data.versions[0]?.name ?? "";
    view = first ? "changes" : "preview";
    await select(data.versions.some((v) => v.name === first) ? first : "", { focus: true, quiet });
    fillSummaries();
  }

  // A long history of a large document: the server works out its summaries a
  // part at a time; ask again until they're all in, filling the rows in place.
  let filling = false;
  async function fillSummaries() {
    if (filling) return;
    filling = true;
    try {
      while (data.pending && dialog.open) {
        const more = await api.get(base);
        for (const row of more.versions) {
          const node = [...list.querySelectorAll("[role=option]")].find((n) => n.dataset.name === row.name);
          const known = data.versions.find((v) => v.name === row.name);
          if (known && row.summary && !known.summary) known.summary = row.summary;
          if (known && row.saved_at && !known.saved_at) known.saved_at = row.saved_at;
          if (node && row.summary) node.querySelector(".hs-summary").textContent = row.summary;
          if (node && row.saved_at) node.querySelector(".hs-when").textContent = when(row.saved_at);
        }
        data.pending = more.pending;
      }
    } catch {
      // The rows keep saying they're being worked out; reopening asks again.
    } finally {
      filling = false;
    }
  }

  dialog.addEventListener("close", clearMarks);
  document.body.append(dialog);
  dialog.showModal();
  load().catch((failure) => {
    say(`Couldn't read the history. ${failure.message}`);
    panel.replaceChildren(h("p", { class: "bk-note" }, `Couldn't read the history. ${failure.message}`));
  });
}
