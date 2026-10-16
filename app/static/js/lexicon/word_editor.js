// A word, edited in place: the headword in its script, the Latin spelling,
// pronunciation, part of speech, senses with sub-senses and examples, sections of
// the user's own, links to other words, and Delete word.
//
// Like the card view, it owns no word data: it reads `session.value` (server copy
// plus unsaved edits) and reports edits through session.edit(); the WordSession
// autosaves, handles conflicts and keeps drafts across reloads. Lists are keyed by
// id and built once, so typing is never interrupted by a redraw. Links have their
// own endpoints (they can be stored on the other word), so they bypass the session.
import { api, urls } from "../api.js";
import { watch as detectWords } from "../detect.js";
import { announce, fold, h, icon, iconButton, uid } from "../dom.js";
import { focusEnd, focusStart, makeEditable, setText } from "../editable.js";
import { openMenu } from "../menu.js";
import { unmappedLetters, writeWord } from "../scripts/index.js";
import { renderStatus } from "../status.js";
import { openHistory } from "../history.js";
import { restoreFromTrash } from "../trash.js";
import { offerUndo } from "../undo.js";
import { distinguish } from "./wordlist.js";

// Same shape the server generates: lowercase hex.
const newId = () => crypto.randomUUID().replace(/-/g, "").slice(0, 10);

export const PARTS_OF_SPEECH = [
  "noun", "verb", "adjective", "adverb", "pronoun", "preposition", "postposition", "conjunction",
  "interjection", "particle", "article", "numeral", "prefix", "suffix", "phrase",
];

// How a link reads from this word. "Derives" is a "derived from" stored on the
// other word, pointing here.
const LINK_KINDS = [
  { value: "derived_from", label: "Derived from", type: "derived_from", incoming: false },
  { value: "derives", label: "Derives", type: "derived_from", incoming: true },
  { value: "related_to", label: "Related to", type: "related_to", incoming: false },
  { value: "opposite_of", label: "Opposite of", type: "opposite_of", incoming: false },
];
const SYMMETRIC = new Set(["related_to", "opposite_of"]);
const PICKER_LIMIT = 8;
const LINKS_REFRESH_DELAY = 200;  // ms; a burst of link news refetches once

const copy = (value) => JSON.parse(JSON.stringify(value));

export class WordEditor {
  /**
   * view: the LanguageView (its `doc`, `list`, `ctx`, `openWord(languageId, wordId,
   * {beside})` and `wordDeleted(id)`).
   */
  constructor(view, wordId) {
    this.view = view;
    this.ctx = view.ctx;
    this.store = view.ctx.store;
    this.languageId = view.id;
    this.wordId = wordId;
    this.uid = uid("lxe-");
    this.session = null;
    this.alive = true;
    this.phantomId = newId();     // the first sense, shown before it exists
    this.senseEls = new Map();
    this.sectionEls = new Map();
    this.links = { targets: {}, incoming: [] };
    this.pendingFocus = null;
    // Detection never marks the word's own spelling in its own examples and sections.
    this.ownSpelling = () => this.session?.value?.spelling || "";

    this.root = h("article", { class: "lx-entry lx-editor", "aria-busy": "true" },
      h("p", { class: "pane-message" }, "Loading…"));

    this.onChange = (event) => this.update(event.detail.origin);
    this.onStatus = () => renderStatus(this.ctx.pane?.status, this.session);
    // Link lists change when this word's links change, or when another word gains
    // or loses a link to this one (here or in another window).
    this.onWord = (event) => {
      const { word } = event.detail;
      if (!this.session) return;
      const mine = word.id === this.wordId;
      const touchesMe = word.relations?.some((r) => r.target_word_id === this.wordId)
        || this.links.incoming.some((link) => link.word.id === word.id)
        || this.links.targets[word.id];
      if (mine ? this.relationsUnknown() : touchesMe) this.scheduleLinks();
    };
    this.store.addEventListener("word", this.onWord);

    this.store.openWordSession(this.languageId, wordId)
      .then((session) => {
        if (!this.alive) return;
        this.session = session;
        const cached = this.store.words.get(wordId);
        this.links = { targets: cached?.targets || {}, incoming: cached?.incoming || [] };
        session.addEventListener("change", this.onChange);
        session.addEventListener("status", this.onStatus);
        this.build();
        this.onStatus();
      })
      .catch((error) => {
        if (!this.alive) return;
        this.root.removeAttribute("aria-busy");
        this.root.replaceChildren(h("p", { class: "pane-message", role: "alert" },
          error.status === 404 ? "This word no longer exists." : `Couldn't load this word. ${error.message}`));
      });
  }

  get word() {
    return this.session.value;
  }

  // --- building ---

  build() {
    this.root.removeAttribute("aria-busy");
    this.headword = h("div", { class: "lx-headword" });
    this.unmapped = h("p", { class: "lx-unmapped", role: "status" });

    this.spelling = makeEditable(h("span", { class: "lx-spelling-text" }), {
      label: "Spelling",
      placeholder: "Spelling",
      onChange: (text) => this.editSpelling(text),
      onEnter: () => focusEnd(this.pronunciation),
    });
    this.spellingError = h("p", { class: "form-error lx-inline-error", id: `${this.uid}-spelling-error`, role: "alert" });
    this.spelling.setAttribute("aria-describedby", this.spellingError.id);

    this.pronunciation = makeEditable(h("span", { class: "lx-pron-text" }), {
      label: "Pronunciation",
      placeholder: "pronunciation",
      onChange: (text) => this.session.edit("pronunciation", text, this),
      onEnter: () => this.focusFirstDefinition(),
    });
    // Invented words and their sounds aren't in the browser's dictionary.
    this.spelling.spellcheck = false;
    this.pronunciation.spellcheck = false;

    this.posButton = h("button", { type: "button", class: "lx-pos-chip", "aria-haspopup": "menu", "aria-expanded": "false" });
    this.posButton.addEventListener("click", () => this.openPosMenu());
    this.posInput = h("input", { type: "text", class: "lx-pos-input", hidden: true, "aria-label": "Part of speech",
      placeholder: "Part of speech", autocomplete: "off", maxlength: "40" });
    this.posInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        this.commitPosInput();
      } else if (event.key === "Escape") {
        event.preventDefault();
        this.closePosInput();
      }
    });
    this.posInput.addEventListener("blur", () => { if (!this.posInput.hidden) this.commitPosInput({ refocus: false }); });

    this.sensesEl = h("ol", { class: "lx-senses" });
    this.addSenseButton = h("button", { type: "button", class: "lx-add" }, icon("plus", "icon small"), "another sense");
    this.addSenseButton.addEventListener("click", () => this.addSense());

    this.sectionsEl = h("div", { class: "lx-sections" });
    this.addSectionButton = h("button", { type: "button", class: "button ghost lx-add-section" }, icon("plus", "icon small"), "Add a section");
    this.addSectionButton.addEventListener("click", () => this.addSection());

    this.buildLinks();
    this.buildDelete();

    this.root.replaceChildren(
      this.headword,
      this.unmapped,
      h("h2", { class: "lx-entry-spelling" }, this.spelling),
      this.spellingError,
      h("p", { class: "lx-pron" }, h("span", { "aria-hidden": "true" }, "| "), this.pronunciation, h("span", { "aria-hidden": "true" }, " |")),
      h("div", { class: "lx-pos-row" }, this.posButton, this.posInput),
      this.sensesEl,
      this.addSenseButton,
      this.sectionsEl,
      this.addSectionButton,
      this.linksRoot,
      this.deleteRoot,
    );
    this.update("server");
    if (this.pendingFocus) this.focus(this.pendingFocus);
  }

  // Bring the DOM up to date. As in the card view: text the user is typing in is
  // never replaced by their own edit or its save echo; news from elsewhere replaces
  // it with the caret kept.
  update(origin) {
    if (!this.spelling) return;
    const word = this.word;
    const ownEcho = origin === this || origin === this.session;
    const apply = (el, text) => {
      if (ownEcho && el === document.activeElement) return;
      setText(el, text);
    };
    if (origin !== this) {
      apply(this.spelling, word.spelling);
      apply(this.pronunciation, word.pronunciation);
    }
    this.syncSenses(this.senses(), origin !== this ? apply : null);
    this.syncSections(word.sections, origin !== this ? apply : null);
    this.renderPos();
    this.renderHeadword(this.spelling.textContent.trim() || word.spelling);
    this.renderLinks();
    this.spellingError.textContent = this.session.fieldError("spelling") || this.localSpellingError || "";
  }

  // --- headword, spelling ---

  renderHeadword(spelling) {
    const drawn = writeWord(this.view.doc, spelling, { worldId: this.store.worldId });
    this.headword.replaceChildren(drawn || "");
    this.headword.hidden = !drawn;
    const missing = unmappedLetters(this.view.doc, spelling);
    this.unmapped.replaceChildren(...(missing.length
      ? [icon("alert", "icon small"), ` No glyph for ${missing.map((c) => `“${c}”`).join(", ")}: ${missing.length === 1 ? "it's" : "they're"} left out of the script. Add ${missing.length === 1 ? "it" : "them"} to the letter map in the language's settings.`]
      : []));
    this.unmapped.hidden = !missing.length;
  }

  editSpelling(text) {
    this.renderHeadword(text.trim() || this.word.spelling);
    // An empty spelling is never sent (the server would refuse it); it's pointed out here.
    if (!text.trim()) {
      this.localSpellingError = "A word needs a spelling.";
      this.spellingError.textContent = this.localSpellingError;
      return;
    }
    this.localSpellingError = "";
    this.spellingError.textContent = "";
    this.session.edit("spelling", text, this);
  }

  // --- part of speech ---

  partsOfSpeech() {
    const used = new Set(this.view.list.words.map((w) => w.part_of_speech).filter(Boolean));
    const extra = [...used].filter((p) => !PARTS_OF_SPEECH.includes(p)).sort((a, b) => a.localeCompare(b));
    return [...PARTS_OF_SPEECH, ...extra];
  }

  renderPos() {
    const value = this.word.part_of_speech;
    this.posButton.replaceChildren(value ? h("span", {}, value) : h("span", {}, icon("plus", "icon small"), "Part of speech"));
    this.posButton.classList.toggle("is-empty", !value);
    this.posButton.setAttribute("aria-label", value ? `Part of speech: ${value}` : "Choose a part of speech");
  }

  openPosMenu() {
    const value = this.word.part_of_speech;
    const set = (next) => {
      this.session.edit("part_of_speech", next, this, { immediate: true });
      announce(next ? `Part of speech: ${next}.` : "Part of speech cleared.");
    };
    openMenu(this.posButton, [
      { heading: "Part of speech" },
      ...this.partsOfSpeech().map((part) => ({ label: part, checked: part === value, onSelect: () => set(part) })),
      { separator: true },
      { label: "Other…", icon: "pen", onSelect: () => this.openPosInput() },
      ...(value ? [{ label: "None", icon: "x", onSelect: () => set("") }] : []),
    ], { label: "Part of speech" });
  }

  openPosInput() {
    this.posInput.value = this.word.part_of_speech;
    this.posButton.hidden = true;
    this.posInput.hidden = false;
    this.posInput.focus();
    this.posInput.select();
  }

  commitPosInput({ refocus = true } = {}) {
    const value = this.posInput.value.trim().replace(/\s+/g, " ");
    if (value !== this.word.part_of_speech) this.session.edit("part_of_speech", value, this, { immediate: true });
    this.closePosInput({ refocus });
  }

  closePosInput({ refocus = true } = {}) {
    this.posInput.hidden = true;
    this.posButton.hidden = false;
    this.renderPos();
    if (refocus) this.posButton.focus();
  }

  // --- senses ---

  // A word with no senses still shows one, empty, ready to type in; it's saved
  // when something is typed into it.
  senses() {
    const senses = this.word.senses;
    return senses.length ? senses : [{ id: this.phantomId, definition: "", example: "", subsenses: [] }];
  }

  sensesCopy() {
    return copy(this.senses());
  }

  senseElement(sense) {
    const parts = { subEls: new Map() };
    parts.definition = makeEditable(h("p", { class: "lx-definition" }), {
      label: "Definition",
      placeholder: "Definition",
      onChange: (text) => this.editSense(sense.id, { definition: text }),
      onEnter: () => focusStart(parts.example),
    });
    parts.example = makeEditable(h("p", { class: "lx-example" }), {
      label: "Example",
      placeholder: "Example (optional)",
      onChange: (text) => this.editSense(sense.id, { example: text }),
    });
    detectWords(parts.example, { skip: this.ownSpelling });  // never the word's own spelling here
    parts.remove = iconButton("x", "Remove this sense", { class: "icon-button lx-remove" });
    parts.remove.addEventListener("click", () => this.removeSense(sense.id));
    parts.subs = h("ol", { class: "lx-subsenses" });
    parts.addSub = h("button", { type: "button", class: "lx-add" }, icon("plus", "icon small"), "sub-sense");
    parts.addSub.addEventListener("click", () => this.addSub(sense.id));
    parts.root = h("li", { class: "lx-sense", dataset: { id: sense.id } },
      parts.remove, h("div", { class: "lx-sense-main" }, parts.definition, parts.example, parts.subs, parts.addSub));
    setText(parts.definition, sense.definition);
    setText(parts.example, sense.example);
    return parts;
  }

  subElement(senseId, sub) {
    const parts = {};
    parts.definition = makeEditable(h("p", { class: "lx-definition" }), {
      label: "Sub-sense definition",
      placeholder: "Sub-sense",
      onChange: (text) => this.editSub(senseId, sub.id, { definition: text }),
      onEnter: () => focusStart(parts.example),
    });
    parts.example = makeEditable(h("p", { class: "lx-example" }), {
      label: "Sub-sense example",
      placeholder: "Example (optional)",
      onChange: (text) => this.editSub(senseId, sub.id, { example: text }),
    });
    detectWords(parts.example, { skip: this.ownSpelling });
    parts.remove = iconButton("x", "Remove this sub-sense", { class: "icon-button lx-remove" });
    parts.remove.addEventListener("click", () => this.removeSub(senseId, sub.id));
    parts.root = h("li", { class: "lx-subsense", dataset: { id: sub.id } },
      parts.remove, h("div", { class: "lx-sense-main" }, parts.definition, parts.example));
    setText(parts.definition, sub.definition);
    setText(parts.example, sub.example);
    return parts;
  }

  // Keyed reconciliation, as for card sections: nodes move only when out of place
  // (moving a node drops its focus) and `apply` updates text from elsewhere.
  syncSenses(senses, apply) {
    reconcile(this.sensesEl, this.senseEls, senses, (sense) => this.senseElement(sense), (parts, sense, index) => {
      if (apply) {
        apply(parts.definition, sense.definition);
        apply(parts.example, sense.example);
      }
      const n = senses.length > 1 ? ` ${index + 1}` : "";
      parts.definition.setAttribute("aria-label", `Definition${n}`);
      parts.example.setAttribute("aria-label", `Example for definition${n}`);
      parts.remove.setAttribute("aria-label", `Remove definition${n}`);
      parts.remove.title = "Remove this sense";
      parts.addSub.setAttribute("aria-label", `Add a sub-sense to definition${n || " 1"}`);
      reconcile(parts.subs, parts.subEls, sense.subsenses, (sub) => this.subElement(sense.id, sub), (subParts, sub, subIndex) => {
        if (apply) {
          apply(subParts.definition, sub.definition);
          apply(subParts.example, sub.example);
        }
        const label = `${index + 1}${String.fromCharCode(97 + subIndex)}`;
        subParts.definition.setAttribute("aria-label", `Sub-sense ${label}`);
        subParts.example.setAttribute("aria-label", `Example for sub-sense ${label}`);
        subParts.remove.setAttribute("aria-label", `Remove sub-sense ${label}`);
      });
    });
    this.sensesEl.classList.toggle("is-numbered", senses.length > 1);
  }

  editSense(id, change) {
    const senses = this.sensesCopy();
    const sense = senses.find((s) => s.id === id);
    if (!sense) return;
    Object.assign(sense, change);
    this.session.edit("senses", senses, this);
  }

  editSub(senseId, subId, change) {
    const senses = this.sensesCopy();
    const sub = senses.find((s) => s.id === senseId)?.subsenses.find((s) => s.id === subId);
    if (!sub) return;
    Object.assign(sub, change);
    this.session.edit("senses", senses, this);
  }

  addSense() {
    const senses = this.sensesCopy();
    const sense = { id: newId(), definition: "", example: "", subsenses: [] };
    senses.push(sense);
    this.session.edit("senses", senses, this, { immediate: true });
    this.syncSenses(this.senses(), null);
    this.senseEls.get(sense.id)?.definition.focus();
  }

  addSub(senseId) {
    const senses = this.sensesCopy();
    const sense = senses.find((s) => s.id === senseId);
    if (!sense) return;
    const sub = { id: newId(), definition: "", example: "" };
    sense.subsenses.push(sub);
    this.session.edit("senses", senses, this, { immediate: true });
    this.syncSenses(this.senses(), null);
    this.senseEls.get(senseId)?.subEls.get(sub.id)?.definition.focus();
  }

  removeSense(id) {
    const senses = this.sensesCopy();
    const index = senses.findIndex((s) => s.id === id);
    if (index < 0) return;
    const [removed] = senses.splice(index, 1);
    this.session.edit("senses", senses, this, { immediate: true });
    this.syncSenses(this.senses(), null);
    const next = this.senses()[Math.min(index, this.senses().length - 1)];
    this.senseEls.get(next.id)?.definition.focus();
    const hasContent = removed.definition.trim() || removed.example.trim() || removed.subsenses.length;
    if (hasContent) {
      this.ctx.notify(`Removed “${removed.definition || "a sense"}”.`, {
        action: "Undo",
        run: () => {
          const restored = copy(this.word.senses);
          restored.splice(Math.min(index, restored.length), 0, removed);
          this.session.edit("senses", restored, this, { immediate: true });
          this.syncSenses(this.senses(), null);
          this.senseEls.get(removed.id)?.definition.focus();
        },
      });
    }
  }

  removeSub(senseId, subId) {
    const senses = this.sensesCopy();
    const sense = senses.find((s) => s.id === senseId);
    const index = sense?.subsenses.findIndex((s) => s.id === subId) ?? -1;
    if (index < 0) return;
    const [removed] = sense.subsenses.splice(index, 1);
    this.session.edit("senses", senses, this, { immediate: true });
    this.syncSenses(this.senses(), null);
    const parts = this.senseEls.get(senseId);
    const next = sense.subsenses[Math.min(index, sense.subsenses.length - 1)];
    (next ? parts.subEls.get(next.id).definition : parts.addSub).focus();
    if (removed.definition.trim() || removed.example.trim()) {
      this.ctx.notify(`Removed “${removed.definition || "a sub-sense"}”.`, {
        action: "Undo",
        run: () => {
          const restored = copy(this.word.senses);
          const owner = restored.find((s) => s.id === senseId);
          if (!owner) return;
          owner.subsenses.splice(Math.min(index, owner.subsenses.length), 0, removed);
          this.session.edit("senses", restored, this, { immediate: true });
          this.syncSenses(this.senses(), null);
        },
      });
    }
  }

  focusFirstDefinition() {
    const first = this.senses()[0];
    focusStart(this.senseEls.get(first.id).definition);
  }

  // --- sections (the card section look) ---

  sectionElement(section) {
    const parts = {};
    parts.heading = makeEditable(h("span", { class: "section-heading-text" }), {
      label: "Section heading",
      placeholder: "Heading",
      onChange: (text) => this.editSection(section.id, { heading: text }),
      onEnter: () => focusStart(parts.body),
    });
    parts.heading.spellcheck = false;  // headings like Origin or Notes often name invented things
    parts.body = makeEditable(h("div", { class: "section-body" }), {
      multiline: true,
      label: "Section text",
      placeholder: "Write here…",
      onChange: (text) => this.editSection(section.id, { body: text }),
    });
    detectWords(parts.body, { skip: this.ownSpelling });
    const remove = iconButton("trash", "Delete section", { class: "icon-button section-tool" });
    remove.addEventListener("click", () => this.removeSection(section.id));
    parts.root = h("section", { class: "card-section lx-section-edit", dataset: { id: section.id } },
      h("div", { class: "section-head" },
        h("h3", { class: "section-heading" }, parts.heading),
        h("div", { class: "section-tools", role: "group", "aria-label": "Section" }, remove)),
      parts.body);
    setText(parts.heading, section.heading);
    setText(parts.body, section.body);
    return parts;
  }

  syncSections(sections, apply) {
    reconcile(this.sectionsEl, this.sectionEls, sections, (section) => this.sectionElement(section), (parts, section) => {
      if (!apply) return;
      apply(parts.heading, section.heading);
      apply(parts.body, section.body);
    });
  }

  editSection(id, change) {
    const sections = copy(this.word.sections);
    const section = sections.find((s) => s.id === id);
    if (!section) return;
    Object.assign(section, change);
    this.session.edit("sections", sections, this);
  }

  addSection() {
    const sections = copy(this.word.sections);
    const section = { id: newId(), heading: "", body: "" };
    sections.push(section);
    this.session.edit("sections", sections, this, { immediate: true });
    this.syncSections(this.word.sections, null);
    this.sectionEls.get(section.id)?.heading.focus();
  }

  removeSection(id) {
    const sections = copy(this.word.sections);
    const index = sections.findIndex((s) => s.id === id);
    if (index < 0) return;
    const [removed] = sections.splice(index, 1);
    this.session.edit("sections", sections, this, { immediate: true });
    this.syncSections(this.word.sections, null);
    const next = this.word.sections[Math.min(index, this.word.sections.length - 1)];
    (next ? this.sectionEls.get(next.id).heading : this.addSectionButton).focus();
    if (removed.heading.trim() || removed.body.trim()) {
      this.ctx.notify(`Deleted section “${removed.heading || "Untitled"}”.`, {
        action: "Undo",
        run: () => {
          const restored = copy(this.word.sections);
          restored.splice(Math.min(index, restored.length), 0, removed);
          this.session.edit("sections", restored, this, { immediate: true });
          this.syncSections(this.word.sections, null);
          this.sectionEls.get(removed.id)?.heading.focus();
        },
      });
    }
  }

  // --- links ---

  buildLinks() {
    const headingId = `${this.uid}-links`;
    this.linkGroups = h("div", { class: "lx-link-groups" });
    this.addLinkButton = h("button", { type: "button", class: "lx-add" }, icon("plus", "icon small"), "Add link");
    this.addLinkButton.addEventListener("click", () => this.openLinkForm());

    // The form: a link type and a word picker (combobox) across every language.
    const kindId = `${this.uid}-link-kind`;
    this.linkKind = h("select", { id: kindId, class: "lx-link-kind" },
      LINK_KINDS.map((kind) => h("option", { value: kind.value }, kind.label)));
    const listId = `${this.uid}-link-options`;
    this.linkInput = h("input", { type: "text", class: "lx-link-input", role: "combobox", autocomplete: "off",
      spellcheck: "false", "aria-autocomplete": "list", "aria-expanded": "false", "aria-controls": listId,
      "aria-label": "Word to link to", placeholder: "Find a word…" });
    this.linkOptions = h("ul", { class: "lx-link-options", id: listId, role: "listbox", "aria-label": "Words", hidden: true });
    this.linkError = h("p", { class: "lx-link-error", role: "status" });
    const add = h("button", { type: "submit", class: "button primary small" }, "Link");
    const cancel = h("button", { type: "button", class: "button ghost small" }, "Cancel");
    cancel.addEventListener("click", () => this.closeLinkForm());
    this.linkForm = h("form", { class: "lx-link-form", hidden: true },
      h("label", { class: "visually-hidden", for: kindId }, "Link type"),
      this.linkKind,
      h("div", { class: "lx-link-combo" }, this.linkInput, this.linkOptions),
      add, cancel, this.linkError);
    this.linkForm.addEventListener("submit", (event) => {
      event.preventDefault();
      this.addLink();
    });
    this.linkForm.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && this.linkOptions.hidden) {
        event.preventDefault();
        this.closeLinkForm();
      }
    });
    this.linkInput.addEventListener("input", () => {
      this.linkChoice = null;
      this.renderOptions();
    });
    this.linkInput.addEventListener("keydown", (event) => this.onPickerKey(event));
    this.linkInput.addEventListener("blur", () => setTimeout(() => this.showOptions(false), 150));

    this.linksRoot = h("section", { class: "lx-links", "aria-labelledby": headingId },
      h("h3", { class: "lx-links-head", id: headingId }, "Links"),
      this.linkGroups, this.addLinkButton, this.linkForm);
  }

  // Each link as read from this word: a type label, the other word, and whether
  // the other word holds it.
  linkItems() {
    const items = [];
    for (const relation of this.word.relations || []) {
      const other = this.links.targets[relation.target_word_id];
      if (other) items.push({ type: relation.type, incoming: false, word: other });
    }
    for (const link of this.links.incoming) items.push({ type: link.type, incoming: true, word: link.word });
    return items;
  }

  relationsUnknown() {
    return (this.word?.relations || []).some((r) => !this.links.targets[r.target_word_id]);
  }

  renderLinks() {
    const items = this.linkItems();
    const groups = [
      { label: "Derived from", match: (i) => i.type === "derived_from" && !i.incoming },
      { label: "Derives", match: (i) => i.type === "derived_from" && i.incoming },
      { label: "Related to", match: (i) => i.type === "related_to" },
      { label: "Opposite of", match: (i) => i.type === "opposite_of" },
    ];
    const rows = groups.map((group) => {
      const inGroup = items.filter(group.match);
      if (!inGroup.length) return null;
      return h("div", { class: "lx-link-group" },
        h("span", { class: "lx-link-type" }, group.label),
        h("ul", { class: "lx-link-list", role: "list", "aria-label": group.label }, inGroup.map((item) => h("li", {}, this.wordRef(item.word),
          (() => {
            const remove = iconButton("x", `Remove link: ${group.label.toLowerCase()} ${item.word.spelling}`, { class: "icon-button lx-remove" });
            remove.addEventListener("click", () => this.removeLink(item, group.label));
            return remove;
          })()))));
    }).filter(Boolean);
    this.linkGroups.replaceChildren(...(rows.length ? rows : [h("p", { class: "lx-links-empty" }, "No links yet.")]));
  }

  wordRef(word) {
    const other = word.language_id !== this.languageId;
    const button = h("button", { type: "button", class: "lx-word-ref",
      title: `${[other ? word.language : "", distinguish(word)].filter(Boolean).join(" · ")}\nOpen (Ctrl-click to open beside)` },
      h("span", { class: "lx-word-ref-spelling" }, word.spelling),
      other ? h("span", { class: "lx-word-ref-meta" }, word.language) : null);
    button.addEventListener("click", (event) =>
      this.view.openWord(word.language_id, word.id, { beside: event.ctrlKey || event.metaKey }));
    return button;
  }

  scheduleLinks() {
    clearTimeout(this.linksTimer);
    this.linksTimer = setTimeout(() => this.refreshLinks(), LINKS_REFRESH_DELAY);
  }

  async refreshLinks() {
    try {
      const data = await this.store.loadWord(this.languageId, this.wordId, { force: true });
      if (!this.alive) return;
      this.links = { targets: data.targets, incoming: data.incoming };
      if (this.spelling) this.renderLinks();
    } catch {
      // Deleted elsewhere, or unreachable: the session reports it.
    }
  }

  // The words that changed come back from the server: everyone is told.
  publish(words) {
    for (const word of words || []) this.store.setWord(word, "server");
  }

  relationUrl(languageId, wordId) {
    return `${urls.words(this.store.worldId, languageId)}/${encodeURIComponent(wordId)}/relations`;
  }

  async removeLink(item, label) {
    // Two-way links are removed wherever they're stored; "Derives" lives on the other word.
    const body = { type: item.type, target_word_id: item.word.id, incoming: item.incoming && !SYMMETRIC.has(item.type) };
    try {
      const result = await api.delete(this.relationUrl(this.languageId, this.wordId), body);
      this.publish(result.words);
      await this.refreshLinks();
      this.addLinkButton.focus();
      this.ctx.notify(`Removed link: ${label.toLowerCase()} ${item.word.spelling}.`, {
        action: "Undo",
        run: () => this.restoreLink(item, result.words || []),
      });
    } catch (error) {
      this.ctx.notify(`Couldn't remove the link. ${error.message}`);
    }
  }

  // Put a removed link back on the word that held it.
  async restoreLink(item, changed) {
    const heldHere = changed.some((w) => w.id === this.wordId);
    const [holderLanguage, holder, target] = heldHere
      ? [this.languageId, this.wordId, item.word.id]
      : [item.word.language_id, item.word.id, this.wordId];
    try {
      const result = await api.post(this.relationUrl(holderLanguage, holder), { type: item.type, target_word_id: target });
      this.publish(result.words);
      await this.refreshLinks();
      announce("Link restored.");
    } catch (error) {
      this.ctx.notify(`Couldn't restore the link. ${error.message}`);
    }
  }

  async openLinkForm() {
    this.linkForm.hidden = false;
    this.addLinkButton.hidden = true;
    this.linkError.textContent = "";
    this.linkInput.value = "";
    this.linkChoice = null;
    this.linkInput.focus();
    this.allWords = null;
    try {
      this.allWords = await api.get(`${urls.world(this.store.worldId)}/words`);
    } catch (error) {
      this.allWords = [];
      this.linkError.textContent = `Couldn't load the words. ${error.message}`;
    }
    // Anything typed while the words were loading is matched now.
    if (this.linkInput.value.trim() && !this.linkChoice) this.renderOptions();
  }

  closeLinkForm({ refocus = true } = {}) {
    this.linkForm.hidden = true;
    this.addLinkButton.hidden = false;
    this.showOptions(false);
    if (refocus) this.addLinkButton.focus();
  }

  matches() {
    const needle = fold(this.linkInput.value.trim());
    if (!needle || !this.allWords) return [];
    const counts = new Map();
    for (const w of this.allWords) counts.set(`${w.language_id}\u0000${fold(w.spelling)}`, (counts.get(`${w.language_id}\u0000${fold(w.spelling)}`) || 0) + 1);
    return this.allWords
      .filter((w) => w.id !== this.wordId && (fold(w.spelling).includes(needle) || fold(w.gloss).includes(needle)))
      .sort((a, b) => Number(!fold(a.spelling).startsWith(needle)) - Number(!fold(b.spelling).startsWith(needle))
        || a.spelling.localeCompare(b.spelling))
      .slice(0, PICKER_LIMIT)
      .map((w) => ({ ...w, homograph: counts.get(`${w.language_id}\u0000${fold(w.spelling)}`) > 1 }));
  }

  renderOptions() {
    if (this.allWords === null) {
      this.found = [];
      this.activeOption = -1;
      this.linkOptions.replaceChildren(h("li", { class: "lx-link-option is-empty", role: "presentation" }, "Loading words…"));
      this.showOptions(Boolean(this.linkInput.value.trim()));
      this.markActive();
      return;
    }
    const found = this.matches();
    this.activeOption = found.length ? 0 : -1;
    this.linkOptions.replaceChildren(...found.map((word, index) => {
      // Same-spelled words show part of speech and first definition; words from
      // other languages show which language.
      const meta = [word.language_id !== this.languageId ? word.language : "", distinguish(word)].filter(Boolean).join(" · ");
      const option = h("li", { role: "option", id: `${this.uid}-opt-${index}`, class: "lx-link-option", "aria-selected": "false" },
        h("span", { class: "lx-link-option-spelling" }, word.spelling), h("span", { class: "lx-link-option-meta" }, meta));
      option.addEventListener("mousedown", (event) => {
        event.preventDefault();  // keep focus in the input
        this.pick(word);
      });
      return option;
    }));
    this.found = found;
    if (!found.length && this.linkInput.value.trim()) {
      this.linkOptions.replaceChildren(h("li", { class: "lx-link-option is-empty", role: "presentation" }, "No word matches."));
    }
    this.showOptions(Boolean(this.linkInput.value.trim()));
    this.markActive();
  }

  showOptions(open) {
    this.linkOptions.hidden = !open;
    this.linkInput.setAttribute("aria-expanded", String(open));
  }

  markActive() {
    [...this.linkOptions.querySelectorAll('[role="option"]')].forEach((option, index) => {
      option.setAttribute("aria-selected", String(index === this.activeOption));
    });
    const active = this.activeOption >= 0 ? `${this.uid}-opt-${this.activeOption}` : "";
    if (active) this.linkInput.setAttribute("aria-activedescendant", active);
    else this.linkInput.removeAttribute("aria-activedescendant");
  }

  onPickerKey(event) {
    const count = this.found?.length || 0;
    if (event.key === "ArrowDown" && count) {
      event.preventDefault();
      if (this.linkOptions.hidden) this.showOptions(true);
      this.activeOption = (this.activeOption + 1) % count;
      this.markActive();
    } else if (event.key === "ArrowUp" && count) {
      event.preventDefault();
      this.activeOption = (this.activeOption - 1 + count) % count;
      this.markActive();
    } else if (event.key === "Enter" && !this.linkOptions.hidden && this.activeOption >= 0 && !this.linkChoice) {
      event.preventDefault();
      this.pick(this.found[this.activeOption]);
    } else if (event.key === "Escape" && !this.linkOptions.hidden) {
      event.preventDefault();
      this.showOptions(false);
    }
  }

  pick(word) {
    this.linkChoice = word;
    this.linkInput.value = word.spelling;
    this.showOptions(false);
    this.linkError.textContent = "";
    announce(`${word.spelling} chosen. Press Enter to link.`);
  }

  async addLink() {
    const word = this.linkChoice;
    if (!word) {
      this.linkError.textContent = "Choose a word from the list first.";
      return;
    }
    const kind = LINK_KINDS.find((k) => k.value === this.linkKind.value);
    // "Derives" is stored on the other word, as its "derived from".
    const [holderLanguage, holder, target] = kind.incoming
      ? [word.language_id, word.id, this.wordId]
      : [this.languageId, this.wordId, word.id];
    try {
      const result = await api.post(this.relationUrl(holderLanguage, holder), { type: kind.type, target_word_id: target });
      if (!result.added) {
        this.linkError.textContent = `Already linked: ${kind.label.toLowerCase()} ${word.spelling}.`;
        return;
      }
      this.publish(result.words);
      await this.refreshLinks();
      this.closeLinkForm();
      announce(`Linked: ${kind.label.toLowerCase()} ${word.spelling}.`);
    } catch (error) {
      this.linkError.textContent = error.message;
    }
  }

  // --- delete ---

  buildDelete() {
    this.deleteButton = h("button", { type: "button", class: "button ghost lx-delete" }, icon("trash", "icon small"), "Delete word");
    const messageId = `${this.uid}-delete`;
    this.deleteMessage = h("p", { id: messageId, class: "lx-confirm-text" });
    const confirm = h("button", { type: "button", class: "button danger small" }, "Delete word");
    const cancel = h("button", { type: "button", class: "button ghost small" }, "Cancel");
    this.deleteConfirm = h("div", { class: "lx-confirm", role: "group", "aria-describedby": messageId, hidden: true },
      icon("alert", "icon small"), this.deleteMessage, confirm, cancel);
    this.deleteButton.addEventListener("click", () => {
      const links = this.linkItems().length;
      this.deleteMessage.textContent = `Delete “${this.word.spelling}”?${links ? ` Its ${links === 1 ? "link goes" : `${links} links go`} too.` : ""} It goes to the trash, where you can restore it for 60 days.`;
      this.deleteButton.hidden = true;
      this.deleteConfirm.hidden = false;
      cancel.focus();  // the safe choice
    });
    cancel.addEventListener("click", () => {
      this.deleteConfirm.hidden = true;
      this.deleteButton.hidden = false;
      this.deleteButton.focus();
    });
    confirm.addEventListener("click", () => this.deleteWord(confirm));
    const history = h("button", { type: "button", class: "button ghost lx-history" }, icon("restore", "icon small"), "Version history…");
    history.addEventListener("click", () => openHistory(this.ctx, { kind: "word", id: this.wordId, title: this.word?.spelling }));
    this.deleteRoot = h("div", { class: "lx-danger" }, history, this.deleteButton, this.deleteConfirm);
  }

  async deleteWord(button) {
    button.disabled = true;
    const spelling = this.word.spelling;
    try {
      const result = await api.delete(`${urls.words(this.store.worldId, this.languageId)}/${encodeURIComponent(this.wordId)}`);
      this.publish(result.words);
      this.store.removeWord(this.wordId);
      this.view.wordDeleted(this.wordId);
      announce(`Moved ${spelling} to the trash.`);
      offerUndo(this.ctx.notify, `Moved “${spelling}” to the trash.`, () => restoreFromTrash(this.ctx, result.trash)
        .catch((error) => this.ctx.notify(`Couldn't restore it. ${error.message}`)));
    } catch (error) {
      button.disabled = false;
      this.ctx.notify(`Couldn't delete the word. ${error.message}`);
    }
  }

  // --- view interface ---

  focus(mode = "spelling") {
    if (!this.spelling) {
      this.pendingFocus = mode;
      return;
    }
    this.pendingFocus = null;
    if (mode === "definition") this.focusFirstDefinition();
    else focusEnd(this.spelling);
  }

  destroy() {
    this.alive = false;
    clearTimeout(this.linksTimer);
    this.store.removeEventListener("word", this.onWord);
    if (this.session) {
      this.session.removeEventListener("change", this.onChange);
      this.session.removeEventListener("status", this.onStatus);
      this.session.flush();  // switching words never strands an edit
    }
    this.ctx.pane?.status?.replaceChildren();
    this.root.remove();
  }
}

// Keyed list reconciliation shared by senses, sub-senses and sections.
// `make(item)` builds an entry's parts ({root, …}); `refresh(parts, item, index)`
// updates one that exists. Only out-of-place nodes are moved.
function reconcile(container, entries, items, make, refresh) {
  const keep = new Set(items.map((item) => item.id));
  for (const [id, parts] of entries) {
    if (!keep.has(id)) {
      parts.root.remove();
      entries.delete(id);
    }
  }
  items.forEach((item, index) => {
    let parts = entries.get(item.id);
    if (!parts) {
      parts = make(item);
      entries.set(item.id, parts);
    }
    refresh(parts, item, index);
    if (container.children[index] !== parts.root) container.insertBefore(parts.root, container.children[index] || null);
  });
}
