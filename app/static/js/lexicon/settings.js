// A language's settings, shown in place of the word: name, icon, script (built-in,
// Latin letters only, or an uploaded font), the letter map for the kind of script
// in use, fused pairs (built-in scripts) and Delete language.
//
// Everything except files goes through the language's DocSession (session.js), so
// it autosaves with the pane's status, conflicts and drafts like any other edit.
// Icon and font uploads have their own endpoints; their answers are published to
// the store, and the session takes them in like news from elsewhere. Removing a
// file keeps a copy of it in the page, so Undo can upload it again.
import { api, urls } from "../api.js";
import { announce, h, icon, iconButton, uid } from "../dom.js";
import { loadFont } from "../scripts/font.js";
import { restoreFromTrash } from "../trash.js";
import { offerUndo } from "../undo.js";
import { allScripts, getScript, glyphTile, glyphUnits, writeWord } from "../scripts/index.js";
import { defaultFontMap, defaultGlyphMap, tokenize } from "../scripts/tokenize.js";
import { charPicker, closeGlyphPicker, fontCodepoints, glyphPicker } from "./pickers.js";

const ICON_TYPES = "image/png,image/jpeg,image/webp,image/gif";
const FONT_TYPES = ".ttf,.otf,.woff,.woff2";
const MAX_SEQUENCE = 4;
const MAX_OUTPUT = 16;
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const copy = (value) => JSON.parse(JSON.stringify(value));
const seqKey = (seq) => String(seq || "").normalize("NFC").toLowerCase();
const kindOf = (script) => (script === "font" ? "font" : getScript(script) ? "glyph" : null);
const fileUrl = (worldId, languageId, name) =>
  `/worlds/${encodeURIComponent(worldId)}/languages/${encodeURIComponent(languageId)}/files/${encodeURIComponent(name)}`;

export class LanguageSettings {
  constructor(view) {
    this.view = view;
    this.ctx = view.ctx;
    this.store = view.ctx.store;
    this.session = view.session;
    this.id = view.id;
    this.uid = uid("lxs-");
    this.root = h("div", { class: "lx-settings" });
    this.build();
    this.update("server");
  }

  get doc() {
    return this.session.value;
  }

  get worldId() {
    return this.store.worldId;
  }

  editData(change, { immediate = true } = {}) {
    this.session.edit("data", change, this, { immediate });
  }

  // --- building ---

  build() {
    this.root.append(
      h("h2", { class: "lx-settings-title" }, "Settings"),
      this.buildName(),
      this.buildIcon(),
      this.buildScript(),
      this.mapSlot = h("div", { class: "lx-settings-block" }),
      this.pairsSlot = h("div", { class: "lx-settings-block" }),
      this.buildPreview(),
      this.buildDelete());
  }

  section(title, ...children) {
    const id = uid("lxh-");
    return h("section", { class: "lx-settings-section", "aria-labelledby": id },
      h("h3", { class: "lx-settings-head", id }, title), ...children);
  }

  // Name: the document's title.
  buildName() {
    const id = `${this.uid}-name`;
    this.nameInput = h("input", { type: "text", id, class: "lx-name-input", autocomplete: "off", spellcheck: "false",
      "aria-describedby": `${id}-error`, maxlength: "120" });
    this.nameError = h("p", { class: "form-error lx-field-error", id: `${id}-error`, role: "alert" });
    this.nameInput.addEventListener("input", () => {
      const name = this.nameInput.value.trim();
      // An empty name is pointed out and never sent.
      this.nameError.textContent = name ? "" : "A language needs a name.";
      this.nameInput.setAttribute("aria-invalid", String(!name));
      if (name) this.session.edit("title", name, this);
    });
    return h("div", { class: "lx-field" }, h("label", { class: "lx-label", for: id }, "Name"), this.nameInput, this.nameError);
  }

  // --- icon ---

  buildIcon() {
    this.iconInput = h("input", { type: "file", accept: ICON_TYPES, hidden: true });
    this.iconPreview = h("span", { class: "lx-icon-preview lx-icon-static" });
    this.iconChoose = h("button", { type: "button", class: "button ghost small" }, icon("upload", "icon small"), "Choose…");
    this.iconRemove = h("button", { type: "button", class: "button ghost small" }, icon("x", "icon small"), "Remove");
    this.iconError = h("p", { class: "form-error lx-field-error", role: "alert" });
    this.iconChoose.addEventListener("click", () => this.iconInput.click());
    this.iconInput.addEventListener("change", () => {
      const file = this.iconInput.files[0];
      this.iconInput.value = "";
      if (file) this.uploadIcon(file);
    });
    this.iconRemove.addEventListener("click", () => this.removeIcon());
    return h("div", { class: "lx-field" }, h("span", { class: "lx-label" }, "Icon"),
      h("div", { class: "lx-icon-row" }, this.iconPreview, this.iconChoose, this.iconRemove, this.iconInput),
      this.iconError);
  }

  renderIcon() {
    const record = this.doc.data.icon;
    if (this.iconPreview.dataset.id === (record?.id || "")) return;
    this.iconPreview.dataset.id = record?.id || "";
    this.iconPreview.replaceChildren(record
      ? h("img", { src: fileUrl(this.worldId, this.id, record.thumb_file), alt: "" })
      : h("span", { class: "lx-icon-empty" }, icon("language")));
    this.iconChoose.lastChild.textContent = record ? "Replace…" : "Choose…";
    this.iconRemove.hidden = !record;
  }

  // An upload's answer is the whole document: everyone is told, and the sidebar's
  // thumbnail follows on the next documents refresh.
  async upload(kind, file, { errorEl, name = file.name } = {}) {
    const body = new FormData();
    body.append("file", file, name);
    errorEl.textContent = "";
    try {
      const doc = await api.post(`${urls.language(this.worldId, this.id)}/${kind}`, body);
      this.store.setDocument(doc, "server");
      this.store.refreshDocuments().catch(() => {});
      return doc;
    } catch (error) {
      errorEl.textContent = error.detail?.errors?.[kind] || error.message;
      return null;
    }
  }

  async uploadIcon(file) {
    if (await this.upload("icon", file, { errorEl: this.iconError })) announce("Icon saved.");
  }

  // Removing deletes the file on the server, so a copy is kept here for Undo.
  async removeFile(kind, record, errorEl) {
    let kept = null;
    try {
      const response = await fetch(fileUrl(this.worldId, this.id, record.file));
      if (response.ok) kept = new File([await response.blob()], record.original_name || record.file);
    } catch {
      // Without a copy there's no Undo; removing still works.
    }
    try {
      const doc = await api.delete(`${urls.language(this.worldId, this.id)}/${kind}`);
      this.store.setDocument(doc, "server");
      this.store.refreshDocuments().catch(() => {});
      return kept;
    } catch (error) {
      errorEl.textContent = error.message;
      return undefined;
    }
  }

  async removeIcon() {
    const record = this.doc.data.icon;
    if (!record) return;
    const kept = await this.removeFile("icon", record, this.iconError);
    if (kept === undefined) return;
    this.iconChoose.focus();
    this.ctx.notify("Icon removed.", kept ? { action: "Undo", run: () => this.uploadIcon(kept) } : { icon: "check" });
  }

  // --- script ---

  buildScript() {
    const group = `${this.uid}-script`;
    const headId = `${this.uid}-script-head`;
    this.scriptOptions = h("div", { class: "lx-script-options", role: "radiogroup", "aria-labelledby": headId });
    const option = (id, title, note) => {
      const radio = h("input", { type: "radio", name: group, value: id, class: "lx-script-radio" });
      const preview = h("span", { class: "lx-script-preview", "aria-hidden": "true" });
      const noteEl = h("span", { class: "lx-script-note" }, note);
      const label = h("label", { class: "lx-script-option", dataset: { script: id } }, radio, preview,
        h("span", { class: "lx-script-name" }, title), noteEl);
      radio.addEventListener("change", () => this.chooseScript(id));
      return { id, title, radio, preview, label, noteEl };
    };
    this.scriptChoices = [
      ...allScripts().map((script) => option(script.id, script.label, script.note)),
      option("none", "Latin letters only", "no script yet"),
      option("font", "Your font", ""),
    ];
    this.scriptOptions.append(...this.scriptChoices.map((c) => c.label));

    this.fontInput = h("input", { type: "file", accept: FONT_TYPES, hidden: true });
    this.fontUpload = h("button", { type: "button", class: "lx-link" }, "Or upload a font of your own…");
    this.fontRemove = h("button", { type: "button", class: "button ghost small" }, icon("x", "icon small"), "Remove font");
    this.fontError = h("p", { class: "form-error lx-field-error", role: "alert" });
    this.fontUpload.addEventListener("click", () => this.fontInput.click());
    this.fontInput.addEventListener("change", () => {
      const file = this.fontInput.files[0];
      this.fontInput.value = "";
      if (file) this.uploadFont(file);
    });
    this.fontRemove.addEventListener("click", () => this.removeFont());
    return h("div", { class: "lx-field" },
      h("span", { class: "lx-label", id: headId }, "Script"),
      this.scriptOptions,
      h("div", { class: "lx-font-row" }, this.fontUpload, this.fontRemove, this.fontInput),
      this.fontError);
  }

  chooseScript(id) {
    if (id === this.doc.data.script) return;
    this.editData({ script: id });
    const choice = this.scriptChoices.find((c) => c.id === id);
    announce(`Script: ${choice.title}.`);
  }

  async uploadFont(file, { use = true } = {}) {
    const doc = await this.upload("font", file, { errorEl: this.fontError });
    if (!doc) return;
    if (use && doc.data.script !== "font") this.editData({ script: "font" });
    announce(`Font saved: ${doc.data.font.family_name || file.name}.`);
  }

  async removeFont() {
    const record = this.doc.data.font;
    if (!record) return;
    const wasUsed = this.doc.data.script === "font";
    const kept = await this.removeFile("font", record, this.fontError);
    if (kept === undefined) return;
    this.fontUpload.focus();
    this.ctx.notify(`Font removed.${wasUsed ? " The language now shows Latin letters." : ""}`,
      kept ? { action: "Undo", run: () => this.uploadFont(kept, { use: wasUsed }) } : { icon: "check" });
  }

  renderScript() {
    const { script, font } = this.doc.data;
    const name = this.doc.title;
    for (const choice of this.scriptChoices) {
      choice.radio.checked = choice.id === script;
      choice.label.classList.toggle("is-chosen", choice.id === script);
      if (choice.id === "font") {
        choice.label.hidden = !font;
        if (!font) continue;
        choice.noteEl.textContent = `${font.family_name || font.original_name} · ${plural(font.char_count, "character")}`;
      }
      const sample = { id: this.id, data: { ...this.doc.data, script: choice.id } };
      const drawn = choice.id === "none" ? h("span", { class: "lx-latin" }, name) : writeWord(sample, name, { worldId: this.worldId });
      choice.preview.replaceChildren(drawn || "");
    }
    this.fontUpload.textContent = font ? "Replace the font…" : "Or upload a font of your own…";
    this.fontRemove.hidden = !font;
  }

  // --- the letter map and fused pairs follow the kind of script ---

  renderKind() {
    const kind = kindOf(this.doc.data.script);
    const scriptId = this.doc.data.script;
    if (kind !== this.kind || scriptId !== this.scriptId) {
      this.kind = kind;
      this.scriptId = scriptId;
      this.map?.destroy();
      this.pairs = null;
      this.map = kind ? new LetterMapEditor(this, kind) : null;
      this.mapSlot.replaceChildren(this.map ? this.map.root : this.section("Letter map",
        h("p", { class: "lx-settings-note" }, "Latin letters only: there's no script to map yet. Choose one above, and its letter map appears here.")));
      this.pairs = kind === "glyph" ? new FusedPairsEditor(this) : null;
      this.pairsSlot.replaceChildren(this.pairs ? this.pairs.root : "");
      this.pairsSlot.hidden = !this.pairs;
    }
  }

  // --- a preview of any word, with the settings as they are now ---

  buildPreview() {
    const id = `${this.uid}-try`;
    this.tryInput = h("input", { type: "text", id, class: "lx-input lx-try-input", autocomplete: "off", spellcheck: "false" });
    this.tryOut = h("div", { class: "lx-try-out", "aria-live": "polite" });
    this.tryMissing = h("p", { class: "lx-settings-note" });
    this.tryInput.addEventListener("input", () => {
      this.tryTouched = true;
      this.renderPreview();
    });
    return this.section("Preview",
      h("label", { class: "lx-label", for: id }, "Try a word"), this.tryInput, this.tryOut, this.tryMissing);
  }

  renderPreview() {
    const text = this.tryInput.value;
    const drawn = text.trim() ? writeWord(this.doc, text, { worldId: this.worldId }) : null;
    this.tryOut.replaceChildren(drawn || h("span", { class: "lx-settings-note" }, text.trim() ? "Latin letters only." : "Type something to see it written."));
    const missing = kindOf(this.doc.data.script) === "glyph" ? glyphUnits(this.doc, text).unmapped : [];
    this.tryMissing.textContent = missing.length ? `Not in the letter map, so left out: ${missing.join(" ")}` : "";
  }

  // --- delete ---

  buildDelete() {
    const messageId = `${this.uid}-delete`;
    this.deleteButton = h("button", { type: "button", class: "button ghost lx-delete" }, icon("trash", "icon small"), "Delete language");
    this.deleteMessage = h("p", { id: messageId, class: "lx-confirm-text" });
    const confirm = h("button", { type: "button", class: "button danger small" }, "Delete language");
    const cancel = h("button", { type: "button", class: "button ghost small" }, "Cancel");
    this.deleteConfirm = h("div", { class: "lx-confirm", role: "group", "aria-describedby": messageId, hidden: true },
      icon("alert", "icon small"), this.deleteMessage, confirm, cancel);
    this.deleteButton.addEventListener("click", () => {
      const count = this.view.list.words.length;
      this.deleteMessage.textContent = `Delete “${this.doc.title}” and its ${plural(count, "word")}? Its font and icon go too, and links to its words from other languages are removed. Together they go to the trash, where you can restore them for 60 days.`;
      this.deleteButton.hidden = true;
      this.deleteConfirm.hidden = false;
      cancel.focus();
    });
    cancel.addEventListener("click", () => {
      this.deleteConfirm.hidden = true;
      this.deleteButton.hidden = false;
      this.deleteButton.focus();
    });
    confirm.addEventListener("click", async () => {
      confirm.disabled = true;
      const title = this.doc.title;
      try {
        const result = await api.delete(`${urls.world(this.worldId)}/documents/${encodeURIComponent(this.id)}`);
        await this.store.refreshDocuments();  // closes its tabs here and, via sync, elsewhere
        announce(`Moved ${title} to the trash.`);
        offerUndo(this.ctx.notify, `Moved “${title}” to the trash.`, () => restoreFromTrash(this.ctx, result.trash)
          .catch((error) => this.ctx.notify(`Couldn't restore it. ${error.message}`)));
      } catch (error) {
        confirm.disabled = false;
        this.ctx.notify(`Couldn't delete the language. ${error.message}`);
      }
    });
    return h("div", { class: "lx-danger" }, this.deleteButton, this.deleteConfirm);
  }

  // --- updating ---

  update(origin) {
    const own = origin === this || origin === this.session;
    if (!(own && document.activeElement === this.nameInput) && this.nameInput.value !== this.doc.title) {
      this.nameInput.value = this.doc.title;
    }
    const refused = this.session.invalid.get("title");  // e.g. too long: the server's message
    if (refused) this.nameError.textContent = refused;
    if (!this.tryInput.value && !this.tryTouched) this.tryInput.value = this.doc.title;
    this.renderIcon();
    this.renderScript();
    this.renderKind();
    this.map?.update(origin);
    this.pairs?.update(origin);
    this.renderPreview();
  }

  focus() {
    this.nameInput.focus();
  }

  destroy() {
    closeGlyphPicker();
    this.map?.destroy();
    this.root.remove();
  }
}

// --- the letter map ---

// Rows are edited locally (with an id each, so typing never loses its place) and
// sent whole whenever they change. Rows that aren't ready (no letters yet, too
// long, a duplicate) are shown with their problem and left out of what's sent, so
// the server never has to refuse the map.
class LetterMapEditor {
  constructor(settings, kind) {
    this.settings = settings;
    this.kind = kind;  // "glyph" or "font"
    this.uid = uid("lxm-");
    this.rows = [];
    this.rowEls = new Map();
    this.sent = "";
    this.codepoints = null;

    this.body = h("tbody");
    const outputHead = kind === "glyph" ? "Glyph" : "Writes";
    this.table = h("table", { class: "lx-map-table" },
      h("thead", {}, h("tr", {},
        h("th", { scope: "col" }, "Letters"),
        h("th", { scope: "col" }, outputHead),
        kind === "font" ? h("th", { scope: "col" }, "In the font") : null,
        h("th", { scope: "col" }, h("span", { class: "visually-hidden" }, "Remove")))),
      this.body);
    this.addButton = h("button", { type: "button", class: "lx-add" }, icon("plus", "icon small"), "Add a row");
    this.addButton.addEventListener("click", () => this.addRow());
    this.resetButton = h("button", { type: "button", class: "lx-add" }, icon("retry", "icon small"), "Reset to default");
    this.resetButton.addEventListener("click", () => this.reset());
    this.summary = h("p", { class: "lx-settings-note", role: "status" });

    this.root = settings.section("Letter map",
      h("p", { class: "lx-settings-note" }, kind === "glyph"
        ? "Each row writes Latin letters as one glyph of the script. Longer rows are matched first (th before t), and case doesn't matter. Letters with no row are left out."
        : "Each row writes Latin letters as text in your font. Longer rows are matched first, and case doesn't matter. Letters with no row are shown as typed."),
      h("div", { class: "lx-map-scroll" }, this.table),
      h("div", { class: "lx-map-actions" }, this.addButton, this.resetButton),
      this.summary);

    if (kind === "font" && settings.doc.data.font) {
      const { font } = settings.doc.data;
      fontCodepoints(settings.worldId, settings.id, font).then((set) => {
        this.codepoints = set;
        this.renderRows();
      }).catch(() => {});
    }
  }

  get doc() {
    return this.settings.doc;
  }

  get scriptId() {
    return this.doc.data.script;
  }

  fromDoc() {
    return copy(this.doc.data.letter_maps[this.kind]).map((row) => ({ ...row, key: uid("r") }));
  }

  // The rows that can be saved, without the local keys.
  valid() {
    return this.rows.filter((row) => !this.problem(row)).map(({ key, ...row }) => row);
  }

  problem(row) {
    const seq = seqKey(row.seq);
    if (!seq) return "empty";
    if ([...seq].length > MAX_SEQUENCE) return `At most ${MAX_SEQUENCE} letters.`;
    if (/\s/u.test(seq)) return "No spaces.";
    const first = this.rows.find((other) => seqKey(other.seq) === seq);
    if (first !== row) return `“${seq}” is already in the map.`;
    if (this.kind === "font") {
      if (!row.out) return "empty";
      if ([...row.out].length > MAX_OUTPUT) return `At most ${MAX_OUTPUT} characters.`;
    }
    return "";
  }

  send({ immediate = false } = {}) {
    const rows = this.valid();
    this.sent = JSON.stringify(rows);
    this.settings.editData({ letter_maps: { ...this.doc.data.letter_maps, [this.kind]: rows } }, { immediate });
    this.renderSummary();
  }

  update(origin) {
    const own = origin === this.settings || origin === this.settings.session;
    const stored = JSON.stringify(this.doc.data.letter_maps[this.kind]);
    // News from elsewhere (another window, Load theirs) replaces the rows; our own
    // edits and their echoes leave the rows (and anything half-typed) alone.
    if (!this.rows.length || (!own && stored !== this.sent && stored !== JSON.stringify(this.valid()))) {
      this.rows = this.fromDoc();
      this.sent = stored;
    }
    this.renderRows();
  }

  renderRows() {
    const keep = new Set(this.rows.map((row) => row.key));
    for (const [key, parts] of this.rowEls) {
      if (!keep.has(key)) {
        parts.tr.remove();
        this.rowEls.delete(key);
      }
    }
    this.rows.forEach((row, index) => {
      let parts = this.rowEls.get(row.key);
      if (!parts) {
        parts = this.rowElement(row);
        this.rowEls.set(row.key, parts);
      }
      this.refreshRow(parts, row, index);
      if (this.body.children[index] !== parts.tr) this.body.insertBefore(parts.tr, this.body.children[index] || null);
    });
    this.renderSummary();
  }

  rowElement(row) {
    const parts = {};
    const errorId = uid("lxe-");
    parts.seq = h("input", { type: "text", class: "lx-map-seq", autocomplete: "off", spellcheck: "false",
      maxlength: "8", "aria-describedby": errorId });
    parts.seq.value = row.seq;
    parts.seq.addEventListener("input", () => {
      row.seq = parts.seq.value;
      this.changed();
    });
    parts.error = h("span", { class: "lx-map-error", id: errorId });
    if (this.kind === "glyph") {
      parts.glyph = h("button", { type: "button", class: "lx-map-glyph", "aria-haspopup": "dialog", "aria-expanded": "false" });
      parts.glyph.addEventListener("click", () => glyphPicker(parts.glyph, {
        scriptId: this.scriptId,
        current: row.slot,
        label: `Glyph for “${row.seq || "this row"}”`,
        lettersFor: (slot) => this.rows.filter((r) => r.slot === slot && seqKey(r.seq)).map((r) => seqKey(r.seq)).join(", "),
        onPick: (slot) => {
          row.slot = slot;
          this.changed({ immediate: true });
          announce(`Glyph ${slot + 1} chosen.`);
        },
      }));
      parts.output = h("td", {}, parts.glyph);
    } else {
      parts.out = h("input", { type: "text", class: "lx-map-out", autocomplete: "off", spellcheck: "false", maxlength: "32",
        "aria-describedby": errorId });
      parts.out.value = row.out;
      parts.out.addEventListener("input", () => {
        row.out = parts.out.value;
        this.changed();
      });
      parts.pick = h("button", { type: "button", class: "button ghost small lx-map-pick" }, "Pick…");
      parts.pick.addEventListener("click", () => this.pickChar(row, parts));
      parts.drawn = h("span", { class: "script-font lx-map-drawn", "aria-hidden": "true" });
      parts.output = h("td", {}, h("div", { class: "lx-map-out-cell" }, parts.out, parts.pick));
      parts.drawnCell = h("td", {}, parts.drawn);
    }
    parts.remove = iconButton("x", "Remove row", { class: "icon-button lx-remove lx-map-remove" });
    parts.remove.addEventListener("click", () => this.removeRow(row));
    parts.tr = h("tr", { dataset: { key: row.key } },
      h("td", {}, parts.seq, parts.error), parts.output, parts.drawnCell || null, h("td", {}, parts.remove));
    return parts;
  }

  refreshRow(parts, row, index) {
    const name = seqKey(row.seq) || `row ${index + 1}`;
    parts.seq.setAttribute("aria-label", `Letters, row ${index + 1}`);
    if (document.activeElement !== parts.seq && parts.seq.value !== row.seq) parts.seq.value = row.seq;
    const problem = this.problem(row);
    const shown = problem === "empty" ? "" : problem;
    let warning = "";
    if (this.kind === "glyph") {
      parts.glyph.replaceChildren(h("span", { class: "lx-map-glyph-art" }, glyphTile(this.scriptId, row.slot)),
        h("span", { class: "lx-map-glyph-n" }, String(row.slot + 1)));
      parts.glyph.setAttribute("aria-label", `Glyph for ${name}: glyph ${row.slot + 1}. Change`);
    } else {
      if (document.activeElement !== parts.out && parts.out.value !== row.out) parts.out.value = row.out;
      parts.out.setAttribute("aria-label", `What ${name} writes`);
      parts.pick.setAttribute("aria-label", `Pick a character for ${name}`);
      this.drawFont(parts.drawn, row.out);
      const missing = this.codepoints ? [...row.out].filter((c) => !this.codepoints.has(c.codePointAt(0))) : [];
      if (missing.length) warning = `The font has no glyph for ${missing.map((c) => `“${c}”`).join(", ")}.`;
    }
    parts.remove.setAttribute("aria-label", `Remove the row for ${name}`);
    parts.error.textContent = shown || warning;
    parts.error.classList.toggle("is-warning", !shown && Boolean(warning));
    parts.seq.setAttribute("aria-invalid", String(Boolean(shown)));
  }

  drawFont(el, text) {
    const font = this.doc.data.font;
    if (!font) {
      el.textContent = "";
      return;
    }
    const entry = loadFont(this.settings.worldId, this.settings.id, font);
    const show = () => {
      el.style.setProperty("font-family", entry.state === "ready" ? `"${entry.family}"` : "");
      el.textContent = entry.state === "ready" ? text : "";
    };
    show();
    if (entry.state === "loading") entry.ready.then(show);
  }

  renderSummary() {
    const waiting = this.rows.filter((row) => this.problem(row)).length;
    this.summary.textContent = `${plural(this.valid().length, "row")}${waiting ? `; ${waiting} not saved until finished` : ""}.`;
  }

  changed(options = {}) {
    this.renderRows();
    this.send(options);
    this.settings.renderPreview();
    this.settings.pairs?.update("map");
  }

  addRow() {
    const used = new Set(this.rows.map((row) => row.slot));
    const row = this.kind === "glyph"
      ? { key: uid("r"), seq: "", slot: [...Array(30).keys()].find((slot) => !used.has(slot)) ?? 0 }
      : { key: uid("r"), seq: "", out: "" };
    this.rows.push(row);
    this.renderRows();
    this.rowEls.get(row.key).seq.focus();
  }

  removeRow(row) {
    const index = this.rows.indexOf(row);
    const wasSaved = !this.problem(row);  // a half-typed or refused row has nothing to undo
    this.rows.splice(index, 1);
    this.changed({ immediate: true });
    const next = this.rows[Math.min(index, this.rows.length - 1)];
    (next ? this.rowEls.get(next.key).seq : this.addButton).focus();
    if (wasSaved) {
      this.settings.ctx.notify(`Removed the row for “${seqKey(row.seq)}”.`, {
        action: "Undo",
        run: () => {
          this.rows.splice(Math.min(index, this.rows.length), 0, row);
          this.changed({ immediate: true });
        },
      });
    }
  }

  reset() {
    const before = this.rows;
    const fresh = this.kind === "glyph" ? defaultGlyphMap() : defaultFontMap();
    this.rows = fresh.map((row) => ({ ...row, key: uid("r") }));
    this.changed({ immediate: true });
    this.settings.ctx.notify("Letter map reset to the default.", {
      action: "Undo",
      run: () => {
        this.rows = before;
        this.changed({ immediate: true });
      },
    });
  }

  async pickChar(row, parts) {
    const font = this.doc.data.font;
    if (!font) return;
    const entry = loadFont(this.settings.worldId, this.settings.id, font);
    const char = await charPicker({ worldId: this.settings.worldId, languageId: this.settings.id, font,
      family: entry.state === "ready" ? entry.family : "" });
    parts.pick.focus();
    if (!char) return;
    const next = [...(row.out + char)].slice(0, MAX_OUTPUT).join("");
    row.out = next;
    parts.out.value = next;
    this.changed({ immediate: true });
    announce(`Added ${char}.`);
  }

  destroy() {
    closeGlyphPicker();
  }
}

// --- fused pairs (built-in scripts) ---

class FusedPairsEditor {
  constructor(settings) {
    this.settings = settings;
    this.uid = uid("lxp-");
    this.list = h("ul", { class: "lx-pairs", role: "list", "aria-label": "Fused pairs" });
    this.choice = [null, null];

    const side = (index) => {
      const input = h("input", { type: "text", class: "lx-input lx-pair-letters", autocomplete: "off", spellcheck: "false",
        maxlength: "8", "aria-label": index ? "Second letters" : "First letters", placeholder: index ? "second" : "first" });
      const glyph = h("button", { type: "button", class: "lx-map-glyph", "aria-haspopup": "dialog", "aria-expanded": "false" });
      input.addEventListener("input", () => {
        // Letters resolve through the letter map to exactly one glyph.
        const { units } = tokenize(input.value, this.doc.data.letter_maps.glyph);
        this.choice[index] = input.value.trim() && units.length === 1 && units[0].t === "one" ? units[0].a : null;
        this.renderDraft();
      });
      glyph.addEventListener("click", () => glyphPicker(glyph, {
        scriptId: this.doc.data.script,
        current: this.choice[index],
        label: index ? "Second glyph of the pair" : "First glyph of the pair",
        lettersFor: (slot) => this.lettersFor(slot),
        onPick: (slot) => {
          this.choice[index] = slot;
          input.value = this.lettersFor(slot).split(", ")[0] || "";
          this.renderDraft();
        },
      }));
      return { input, glyph };
    };
    this.sides = [side(0), side(1)];
    this.draft = h("span", { class: "lx-pair-result", "aria-hidden": "true" });
    this.addButton = h("button", { type: "button", class: "button ghost small" }, icon("plus", "icon small"), "Add pair");
    this.addButton.addEventListener("click", () => this.addPair());
    this.message = h("p", { class: "lx-settings-note", role: "status" });

    this.root = settings.section("Fused pairs",
      h("p", { class: "lx-settings-note" }, "Two glyphs listed here are drawn as one joined sign wherever they meet. Pairs work on glyphs after the letter map, so a t + h pair doesn't apply where “th” has a glyph of its own."),
      this.list,
      h("div", { class: "lx-pair-form", role: "group", "aria-label": "New fused pair" },
        this.sides[0].input, this.sides[0].glyph, h("span", { "aria-hidden": "true" }, "+"),
        this.sides[1].input, this.sides[1].glyph, h("span", { "aria-hidden": "true" }, "→"), this.draft, this.addButton),
      this.message);
    this.renderDraft();
  }

  get doc() {
    return this.settings.doc;
  }

  lettersFor(slot) {
    return this.doc.data.letter_maps.glyph.filter((row) => row.slot === slot).map((row) => row.seq).join(", ");
  }

  label(slot) {
    return this.lettersFor(slot).split(", ")[0] || `glyph ${slot + 1}`;
  }

  fused(a, b) {
    const el = getScript(this.doc.data.script).renderWord([{ t: "lig", a, b }]);
    el.classList.add("script-word");
    el.dataset.script = this.doc.data.script;
    el.setAttribute("aria-hidden", "true");
    return el;
  }

  renderDraft() {
    this.sides.forEach(({ glyph }, index) => {
      const slot = this.choice[index];
      glyph.replaceChildren(slot === null ? h("span", { class: "lx-map-glyph-n" }, "Choose…")
        : h("span", { class: "lx-map-glyph-art" }, glyphTile(this.doc.data.script, slot)));
      glyph.setAttribute("aria-label", `${index ? "Second" : "First"} glyph: ${slot === null ? "none chosen" : this.label(slot)}. Choose`);
    });
    const [a, b] = this.choice;
    this.draft.replaceChildren(a !== null && b !== null ? this.fused(a, b) : "");
    this.addButton.disabled = a === null || b === null;
  }

  update() {
    const pairs = this.doc.data.fused_pairs;
    const signature = JSON.stringify([pairs, this.doc.data.script, this.doc.data.letter_maps.glyph]);
    if (signature === this.signature) return;
    this.signature = signature;
    const hadFocus = this.list.contains(document.activeElement) ? [...this.list.querySelectorAll(".lx-remove")].indexOf(document.activeElement) : -1;
    this.list.replaceChildren(...pairs.map(([a, b], index) => {
      const name = `${this.label(a)} + ${this.label(b)}`;
      const remove = iconButton("x", `Remove the pair ${name}`, { class: "icon-button lx-remove" });
      remove.addEventListener("click", () => this.removePair(index));
      return h("li", { class: "lx-pair" },
        h("span", { class: "lx-pair-glyph", "aria-hidden": "true" }, glyphTile(this.doc.data.script, a)),
        h("span", { class: "lx-pair-op", "aria-hidden": "true" }, "+"),
        h("span", { class: "lx-pair-glyph", "aria-hidden": "true" }, glyphTile(this.doc.data.script, b)),
        h("span", { class: "lx-pair-op", "aria-hidden": "true" }, "→"),
        h("span", { class: "lx-pair-result" }, this.fused(a, b)),
        h("span", { class: "lx-pair-name" }, name),
        remove);
    }));
    if (!pairs.length) this.list.append(h("li", { class: "lx-settings-note" }, "No fused pairs."));
    if (hadFocus >= 0) {
      const removes = this.list.querySelectorAll(".lx-remove");
      (removes[Math.min(hadFocus, removes.length - 1)] || this.sides[0].input).focus();
    }
    this.renderDraft();
  }

  addPair() {
    const [a, b] = this.choice;
    if (a === null || b === null) return;
    const pairs = this.doc.data.fused_pairs;
    if (pairs.some(([x, y]) => x === a && y === b)) {
      this.message.textContent = "That pair is already in the list.";
      return;
    }
    this.settings.editData({ fused_pairs: [...pairs, [a, b]] });
    this.message.textContent = "";
    announce(`Added the pair ${this.label(a)} + ${this.label(b)}.`);
    this.choice = [null, null];
    for (const { input } of this.sides) input.value = "";
    this.renderDraft();
    this.sides[0].input.focus();
  }

  removePair(index) {
    const pairs = copy(this.doc.data.fused_pairs);
    const [removed] = pairs.splice(index, 1);
    this.settings.editData({ fused_pairs: pairs });
    this.settings.ctx.notify(`Removed the pair ${this.label(removed[0])} + ${this.label(removed[1])}.`, {
      action: "Undo",
      run: () => {
        const restored = copy(this.doc.data.fused_pairs);
        restored.splice(Math.min(index, restored.length), 0, removed);
        this.settings.editData({ fused_pairs: restored });
      },
    });
  }
}
