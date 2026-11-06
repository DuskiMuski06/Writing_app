// A chapter's written text (manuscript, M2): the writing page. Opened from the
// planner ("Write" on a chapter), it's a pane like any other, so it can sit beside
// a card, the planner or a timeline. The tab's id is "<plan id>~<chapter id>".
//
// The text is plain Markdown-style text, stored exactly as typed (text.js).
// Writing mode shows it as typed; Reading mode shows it formatted (reading.js).
// Saving, the local copy and conflicts are session.js; find and replace find.js.
// Display settings (text size, line width, line spacing, focus mode, the side
// panel) are this viewer's own, remembered in localStorage.
//
// M3: card names and dictionary words are marked as in card text (marks.js), card
// names only as spelled on their card; [[links]] are marked by what they reach
// (linkmarks.js, linking.js), typing "[[" lists what to link (picker.js), and the
// side panel lists the chapter's links, problems first.
//
// Formatting (expression, §18): markers in the text, shown formatted with the markers
// faded (format.js, text.js), put there by the formatting row or its shortcuts
// (formatbar.js). The stored text is still exactly what's on the page.
import { api, urls } from "../api.js";
import { watch } from "../detect.js";
import { formDialog } from "../dialogs.js";
import { announce, h, icon, iconButton, uid } from "../dom.js";
import { openHistory } from "../history.js";
import { openMenu } from "../menu.js";
import { LinkedFrom, MentionsHere } from "../manuscript/backlinks.js";
import { FindBar } from "../manuscript/find.js";
import { maskLayout } from "../manuscript/format.js";
import { FormatBar } from "../manuscript/formatbar.js";
import { ChapterLinks } from "../manuscript/linking.js";
import { openOrnamentDialog } from "../manuscript/ornament.js";
import { languagesOf } from "../manuscript/scriptlanguages.js";
import { drawScriptSpans } from "../manuscript/scriptwords.js";
import "../manuscript/scriptmarks.js";
import { LinkPicker } from "../manuscript/picker.js";
import { renderReading } from "../manuscript/reading.js";
import { ChapterSession, clearDraft, readDraft } from "../manuscript/session.js";
import { applyText, caretRect, countWords, formatBusy, historyStep, insertText, rangeFor, readText, setLines, syncLines } from "../manuscript/text.js";
import { registerKind } from "./index.js";

export const chapterKey = (planId, chapterId) => `${planId}~${chapterId}`;
const split = (id) => {
  const at = id.indexOf("~");
  return [id.slice(0, at), id.slice(at + 1)];
};

const PREFS_KEY = "worldbuilder:writing";
const SIZES = { s: ["Small", 16], m: ["Medium", 18], l: ["Large", 20], xl: ["Extra large", 23] };
const WIDTHS = { narrow: ["Narrow", "32em"], medium: ["Medium", "38em"], wide: ["Wide", "46em"], full: ["Full width", "none"] };
const SPACINGS = { "1.4": "Tight", "1.6": "Normal", "1.8": "Relaxed", "2": "Double" };
// The faces in static/fonts/styles, and what each lacks: the browser fakes a missing bold or
// italic, except Syncopate, whose only face is bold already, so bold doesn't show in it.
const FONTS = {
  "": ["The style's own", ""],
  crimson: ["Crimson Pro", "\"Crimson Pro\", Georgia, serif"],
  spectral: ["Spectral", "\"Spectral\", Georgia, serif"],
  garamond: ["EB Garamond", "\"EB Garamond\", Georgia, serif"],
  fell: ["IM Fell English", "\"IM Fell English\", Georgia, serif", "no real bold"],
  fellsc: ["IM Fell English SC", "\"IM Fell English SC\", Georgia, serif", "no bold, italic"],
  barlow: ["Barlow", "\"Barlow\", \"Segoe UI\", sans-serif", "no real italic"],
  syncopate: ["Syncopate", "\"Syncopate\", \"Arial Black\", sans-serif", "bold doesn't show"],
};
const LANGUAGES = ["en", "en-GB", "en-US", "es", "es-ES", "es-MX", "ca", "fr", "de", "it", "pt", "pt-BR", "nl"];
const COUNT_DELAY = 400;  // ms after typing before the word count is redone
const FLASH_MS = 1600;   // the outline around a line opened from a backlink or a search

function loadPrefs() {
  const defaults = { size: "m", width: "medium", spacing: "1.6", scenes: true, focus: false, font: "", typewriter: false };
  try {
    return { ...defaults, ...JSON.parse(localStorage.getItem(PREFS_KEY) || "{}") };
  } catch {
    return defaults;
  }
}

function savePrefs(prefs) {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
  } catch {
    // Remembered for this page only.
  }
}

export function languageName(tag) {
  if (!tag) return "";
  try {
    return new Intl.DisplayNames([navigator.language || "en"], { type: "language" }).of(tag) || tag;
  } catch {
    return tag;
  }
}

const timeOf = (date) => date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
const chapterLabel = (chapter, c) => (chapter.title ? `Chapter ${c + 1}: ${chapter.title}` : `Chapter ${c + 1}`);

class ChapterView {
  constructor(container, id, ctx) {
    this.ctx = ctx;
    this.id = id;
    [this.planId, this.chapterId] = split(id);
    this.prefs = loadPrefs();
    this.plan = null;
    this.alive = true;
    ctx.tab.state ??= {};
    this.uid = uid("ms-");

    // --- header ---
    this.crumb = h("button", { type: "button", class: "ms-crumb" }, icon("plan", "icon small"), h("span", {}, "Story plan"));
    this.crumb.addEventListener("click", () => this.openInPlanner());
    this.heading = h("h2", { class: "ms-title", id: `${this.uid}-title` }, ctx.tab.state.title || "Chapter");
    this.prevButton = h("button", { type: "button", class: "button ghost small ms-prev" }, icon("arrow-left", "icon small"), h("span", {}, "Previous"));
    this.nextButton = h("button", { type: "button", class: "button ghost small ms-next" }, h("span", {}, "Next"), icon("chevron-right", "icon small"));
    this.prevButton.addEventListener("click", () => this.openNeighbour(-1));
    this.nextButton.addEventListener("click", () => this.openNeighbour(1));

    // --- toolbar ---
    const mode = (value, label, iconName) => {
      const button = h("button", { type: "button", class: "rel-mode", "aria-pressed": "false", dataset: { mode: value } }, icon(iconName, "icon small"), label);
      button.addEventListener("click", () => this.setMode(value));
      return button;
    };
    this.modeButtons = [mode("write", "Write", "pen"), mode("read", "Read", "eye")];
    this.findButton = h("button", { type: "button", class: "button ghost small", title: "Find and replace (Ctrl+F)" }, icon("search", "icon small"), "Find");
    this.findButton.addEventListener("click", () => this.openFind());
    this.displayButton = h("button", { type: "button", class: "button ghost small", "aria-haspopup": "menu", "aria-expanded": "false" }, icon("settings", "icon small"), "Display");
    this.displayButton.addEventListener("click", () => openMenu(this.displayButton, this.displayItems(), { label: "Display", rebuild: () => this.displayItems() }));
    this.languageButton = h("button", { type: "button", class: "button ghost small", "aria-haspopup": "menu", "aria-expanded": "false" }, icon("language", "icon small"), h("span", {}, "Language"));
    this.languageButton.addEventListener("click", () => openMenu(this.languageButton, this.languageItems(), { label: "Language of this chapter" }));
    this.targetButton = h("button", { type: "button", class: "button ghost small" }, icon("flag", "icon small"), "Word target…");
    this.targetButton.addEventListener("click", () => this.editTarget());
    this.scenesButton = h("button", { type: "button", class: "button ghost small", "aria-pressed": "false", title: "Side panel: links and planned scenes" },
      icon("panel-left", "icon small"), "Panel");
    this.scenesButton.addEventListener("click", () => this.setPref("scenes", !this.prefs.scenes));
    this.focusButton = h("button", { type: "button", class: "button ghost small", "aria-pressed": "false" }, icon("maximize", "icon small"), "Focus");
    this.focusButton.addEventListener("click", () => this.setPref("focus", !this.prefs.focus));

    // --- the text ---
    this.banner = h("div", { class: "ms-banner", hidden: true });
    this.editor = h("div", {
      class: "ms-text", contenteditable: "true", role: "textbox", "aria-multiline": "true", "aria-labelledby": `${this.uid}-title`,
      spellcheck: "true", autocorrect: "off", autocapitalize: "off", translate: "no", "data-gramm": "false",
    });
    this.reading = h("article", { class: "ms-read", hidden: true, tabindex: "0", "aria-labelledby": `${this.uid}-title` });
    this.sideList = h("ol", { class: "ms-scenes" });
    this.links = new ChapterLinks(this);
    this.mentions = new MentionsHere(this, this.links);
    this.linkedFrom = new LinkedFrom(this);
    this.side = h("aside", { class: "ms-side", "aria-label": "Side panel" },
      this.mentions.el, this.links.el, this.linkedFrom.el,
      h("section", { class: "ms-side-scenes", "aria-labelledby": `${this.uid}-scenes` },
        h("h3", { class: "ms-side-title", id: `${this.uid}-scenes` }, "Planned scenes"), this.sideList));
    this.message = h("p", { class: "pane-message", hidden: true });

    // --- footer ---
    this.count = h("span", { class: "ms-count" });
    this.targetFill = h("span", { class: "ms-target-fill" });
    this.targetBar = h("span", { class: "ms-target", role: "img", hidden: true }, this.targetFill);
    this.targetDone = h("span", { class: "ms-target-done", hidden: true }, icon("check", "icon small"), "Target reached");
    this.statusText = h("span", { class: "ms-status" });
    this.retryButton = h("button", { type: "button", class: "button ghost small", hidden: true }, icon("retry", "icon small"), "Retry now");
    this.retryButton.addEventListener("click", () => this.session.retryNow());
    this.live = h("p", { class: "visually-hidden", role: "status", "aria-live": "polite" });

    this.session = new ChapterSession(ctx.store, this.planId, this.chapterId, () => readText(this.editor));
    this.find = new FindBar(this);
    this.picker = new LinkPicker(this, this.links);
    this.formatBar = new FormatBar(this);

    this.root = h("div", { class: "ms-view" },
      h("div", { class: "ms-head" },
        h("div", { class: "ms-head-main" }, this.crumb, this.heading),
        h("nav", { class: "ms-nav", "aria-label": "Chapters" }, this.prevButton, this.nextButton)),
      h("div", { class: "rel-toolbar ms-toolbar" },
        h("div", { class: "rel-modes", role: "group", "aria-label": "Mode" }, this.modeButtons),
        this.findButton, this.displayButton, this.languageButton, this.targetButton, this.scenesButton, this.focusButton),
      this.formatBar.el, this.find.el, this.banner, this.message,
      h("div", { class: "ms-body" }, h("div", { class: "ms-page" }, this.editor, this.reading), this.side),
      h("div", { class: "ms-foot" }, this.count, this.targetBar, this.targetDone, h("span", { class: "ms-spacer" }), this.statusText, this.retryButton),
      this.live);
    container.append(this.root);

    this.bindEditor();
    this.session.addEventListener("status", () => this.renderStatus());
    this.session.addEventListener("remote", (event) => {
      applyText(this.editor, event.detail.text);  // one undoable edit; the caret is kept
      this.countSoon(0);
      this.say("Updated with a save from another window.");
    });
    this.session.addEventListener("conflict", () => this.showConflict());
    const view = this;
    this.flusher = { flush: () => this.session.flush(), get pending() { return view.session.hasUnsaved; } };
    ctx.store.flushers.add(this.flusher);
    this.onHidden = () => { if (document.visibilityState === "hidden") this.session.flush(); };
    this.onPageHide = () => this.session.leave();
    document.addEventListener("visibilitychange", this.onHidden);
    window.addEventListener("pagehide", this.onPageHide);
    this.onDocument = (event) => {
      const { doc } = event.detail;
      if (doc?.id === this.planId && doc.data) {
        this.plan = doc;
        this.renderPlan();
        this.loadOrnament();
      }
    };
    ctx.store.addEventListener("document", this.onDocument);
    this.ticker = setInterval(() => { if (this.session.status === "error") this.renderStatus(); }, 1000);

    this.applyPrefs();
    this.load();
  }

  // --- loading ---

  async load() {
    try {
      const [text, plan] = await Promise.all([this.session.load(), api.get(`${urls.world(this.ctx.store.worldId)}/documents/${encodeURIComponent(this.planId)}`)]);
      if (!this.alive) return;
      this.plan = plan;
      setLines(this.editor, text.text);
      this.applyLanguage();
      this.renderPlan();
      this.loadOrnament();
      // Marks: card names as spelled, dictionary words, and links by what they reach.
      this.unwatchMarks = watch(this.editor, { exactCase: true, links: true, linkContext: this.links.context, scripts: true });
      this.linkedFrom.fetch();
      this.setMode(this.ctx.tab.state.mode || "write", { quiet: true });
      this.countSoon(0);
      this.renderStatus();
      this.offerDraft();
      if (this.wantFocus) this.focus();
    } catch (error) {
      if (!this.alive) return;
      this.message.hidden = false;
      this.message.textContent = error.status === 404
        ? "This chapter isn't in its plan any more. If it was deleted, its text is in the trash (world menu → Trash…)."
        : `Couldn't open this chapter. ${error.message}`;
      this.editor.contentEditable = "false";
    }
  }

  // `target` ({ at, length } in the text, from a backlink or a search hit): that
  // place selected and shown, once the text is here.
  focus(target) {
    if (target?.at !== undefined) this.pendingReveal = target;
    this.wantFocus = !this.session.base;
    if (!this.session.base) return;
    if (this.pendingReveal) {
      const { at, length = 0 } = this.pendingReveal;
      this.pendingReveal = null;
      const size = readText(this.editor).length;
      const from = Math.max(0, Math.min(at, size));
      this.revealRange(rangeFor(this.editor, from, Math.min(size, from + length)));
      return;
    }
    (this.mode === "read" ? this.reading : this.editor).focus({ preventScroll: true });
  }

  // Select a place in the text, bring its line into view and outline it for a
  // moment (still, when the system asks for less motion).
  revealRange(range) {
    if (this.mode === "read") this.setMode("write", { quiet: true });
    this.editor.focus({ preventScroll: true });
    const selection = getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    let line = range.startContainer.nodeType === Node.TEXT_NODE ? range.startContainer.parentElement : range.startContainer;
    while (line && line.parentElement !== this.editor) line = line.parentElement;
    if (!line) return;
    line.scrollIntoView({ block: "center" });
    // Drawn over the page, never inside the text: the editor's content stays the user's.
    const page = this.editor.parentElement;
    const box = line.getBoundingClientRect();
    const frame = page.getBoundingClientRect();
    this.flash?.remove();
    this.flash = h("div", { class: "ms-flash", "aria-hidden": "true" });
    this.flash.style.setProperty("top", `${box.top - frame.top + page.scrollTop - 4}px`);
    this.flash.style.setProperty("left", `${box.left - frame.left + page.scrollLeft - 8}px`);
    this.flash.style.setProperty("width", `${box.width + 16}px`);
    this.flash.style.setProperty("height", `${box.height + 8}px`);
    page.append(this.flash);
    clearTimeout(this.flashTimer);
    this.flashTimer = setTimeout(() => { this.flash?.remove(); this.flash = null; }, FLASH_MS);
  }

  // --- the editor's events: only text goes in ---

  bindEditor() {
    const editor = this.editor;
    editor.addEventListener("beforeinput", (event) => {
      if ((event.inputType === "historyUndo" || event.inputType === "historyRedo") && !this.session.composing) {
        event.preventDefault();  // one press, one change of text: see text.js historyStep
        historyStep(editor, event.inputType === "historyUndo" ? "undo" : "redo");
      } else if (/^format/.test(event.inputType) || event.inputType === "insertFromDrop" || event.inputType === "deleteByDrag") {
        event.preventDefault();  // no bold, links or dragged markup: the text stays text
      } else if (event.inputType === "insertLineBreak") {
        event.preventDefault();  // Shift+Enter: a new line is a new block, as Enter
        document.execCommand("insertParagraph");
      }
    });
    editor.addEventListener("paste", (event) => {
      event.preventDefault();
      // Exact, one undoable edit, or nothing at all.
      if (!insertText(event.clipboardData?.getData("text/plain") || "")) this.say("That paste couldn't go in exactly, so nothing was changed.");
    });
    editor.addEventListener("dragstart", (event) => event.preventDefault());
    editor.addEventListener("drop", (event) => {
      event.preventDefault();
      const text = event.dataTransfer?.getData("text/plain");
      if (!text) return;
      const range = document.caretRangeFromPoint?.(event.clientX, event.clientY);
      if (range) {
        getSelection().removeAllRanges();
        getSelection().addRange(range);
      }
      insertText(text);
    });
    editor.addEventListener("input", (event) => {
      this.session.touched();
      this.countSoon();
      this.picker.onInput(event);
      // After the edit's command has returned (the browser refuses a command inside
      // another), and never in a composition or after undo, which would wipe redo.
      if (!formatBusy() && !event.isComposing && !this.session.composing && !/^history/.test(event.inputType || "")) queueMicrotask(() => this.syncFormat());
      this.followCaret();
    });
    editor.addEventListener("compositionstart", () => { this.session.composing = true; });
    editor.addEventListener("compositionend", () => {
      this.session.composing = false;
      this.session.touched();
      queueMicrotask(() => this.syncFormat());
    });
    editor.addEventListener("blur", () => {
      this.picker.close();
      this.session.flush();
    });
    editor.addEventListener("keydown", (event) => {
      if (this.picker.onKey(event)) return;
      if (this.formatBar.onEditorKey(event)) return;
      const mod = event.ctrlKey || event.metaKey;
      if (mod && !event.altKey && event.key.toLowerCase() === "s") {
        event.preventDefault();
        this.saveNow();
      } else if (mod && !event.altKey && !event.shiftKey && event.key.toLowerCase() === "f") {
        event.preventDefault();
        this.openFind();
      }
    });
    // Typewriter scrolling follows keyboard caret moves, never the mouse.
    editor.addEventListener("keyup", (event) => {
      if (/^(Arrow|Home$|End$|Page)/.test(event.key)) this.followCaret();
    });
    this.reading.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") event.preventDefault();
    });
  }

  // --- what's set per chapter or per plan (P3) ---

  get dropCap() {
    return Boolean(this.session.base?.drop_cap);
  }

  setDropCap(on) {
    this.session.base = { ...this.session.base, drop_cap: on };
    this.session.setMeta({ drop_cap: on });
  }

  // The plan's scene-break ornament, as Reading mode draws it. If its card or picture is
  // gone, the rule: never an error.
  async loadOrnament() {
    const chosen = this.plan?.data?.ornament || null;
    const key = JSON.stringify(chosen);
    if (key === this.ornamentKey) return;
    this.ornamentKey = key;
    this.ornament = null;
    if (chosen) {
      try {
        const { card } = await api.get(urls.card(this.ctx.store.worldId, chosen.card_id));
        const image = card.images?.find((item) => item.id === chosen.image_id);
        if (image) {
          const scale = chosen.scale || 1;
          const w = encodeURIComponent(this.ctx.store.worldId);
          this.ornament = {
            url: `/worlds/${w}/cards/${encodeURIComponent(card.id)}/images/${encodeURIComponent(image.id)}`,
            width: image.width * scale, height: image.height * scale,
          };
        }
      } catch {
        // The card isn't there: the rule.
      }
    }
    if (this.alive && this.mode === "read") this.drawReading();
  }

  openOrnament(done) {
    openOrnamentDialog(this.ctx, this.planId, this.plan, () => {
      done();
    }, (text) => this.say(text));
  }

  drawReading() {
    this.reading.replaceChildren(...renderReading(readText(this.editor), (kind, id) => this.links.labelOf(kind, id), {
      dropCap: this.dropCap, ornament: this.ornament, smart: this.smartPunctuation,
      language: this.session.base?.language || this.ctx.store.world?.manuscript_language || "",
    }));
    this.drawScripts();
  }

  // Latin letters first, glyphs as soon as the languages are here.
  async drawScripts() {
    if (!this.reading.querySelector(".ms-script-word")) return;
    const languages = await languagesOf(this.ctx.store).all();
    if (this.alive) drawScriptSpans(this.reading, languages, this.ctx.store.worldId, ".ms-script-word");
  }

  // Typewriter scrolling: the caret's line at the middle of the pane. Only reads positions and
  // scrolls. Not with a selection, nor under the open link list, which doesn't follow a scroll.
  followCaret() {
    if (!this.prefs.typewriter || this.typewriterFrame) return;
    this.typewriterFrame = requestAnimationFrame(() => {
      this.typewriterFrame = 0;
      if (!this.alive || this.mode === "read" || document.activeElement !== this.editor || this.picker.open) return;
      const rect = caretRect(this.editor);
      if (!rect) return;
      const page = this.editor.parentElement;
      const box = page.getBoundingClientRect();
      const by = rect.top + rect.height / 2 - (box.top + page.clientHeight / 2);
      if (Math.abs(by) > 2) page.scrollTop += by;
    });
  }

  get smartPunctuation() {
    return Boolean(this.session.base?.smart_punctuation);
  }

  setSmartPunctuation(on) {
    this.session.base = { ...this.session.base, smart_punctuation: on };
    this.session.setMeta({ smart_punctuation: on });
    if (this.mode === "read") this.drawReading();
    this.say(`Smart punctuation ${on ? "on" : "off"} for this chapter.`);
  }

  syncFormat() {
    if (this.alive && !this.session.composing) syncLines(this.editor);
  }

  async saveNow() {
    await this.session.flush();
    if (this.session.status === "saved") this.say(`Saved at ${timeOf(this.session.savedAt || new Date())}.`);
  }

  say(text) {
    this.live.textContent = "";
    setTimeout(() => { this.live.textContent = text; }, 30);
  }

  // --- counts and the target ---

  countSoon(delay = COUNT_DELAY) {
    clearTimeout(this.countTimer);
    this.countTimer = setTimeout(() => {
      const run = () => this.renderCount(readText(this.editor));
      if (delay && window.requestIdleCallback) requestIdleCallback(run, { timeout: 1000 });
      else run();
    }, delay);
  }

  renderCount(text) {
    const words = countWords(text);
    this.words = words;
    this.count.textContent = `${words.toLocaleString()} ${words === 1 ? "word" : "words"} · ${text.length.toLocaleString()} characters`;
    const target = this.session.base?.target;
    this.targetBar.hidden = !target;
    this.targetDone.hidden = !target || words < target;
    this.targetButton.lastChild.textContent = target ? `Target: ${target.toLocaleString()}…` : "Word target…";
    if (target) {
      const share = Math.min(1, words / target);
      this.targetFill.style.setProperty("width", `${Math.round(share * 100)}%`);
      this.targetBar.setAttribute("aria-label", `${words.toLocaleString()} of ${target.toLocaleString()} words (${Math.round((words / target) * 100)}%)`);
      this.count.textContent = `${words.toLocaleString()} / ${target.toLocaleString()} words · ${text.length.toLocaleString()} characters`;
    }
    this.links.render(text);
    this.mentions.render(maskLayout(text));
  }

  async editTarget() {
    const current = this.session.base?.target;
    await formDialog({
      title: "Word target",
      submitLabel: "Save",
      fields: [{ name: "target", label: "Words for this chapter (leave empty for none)", value: current ? String(current) : "" }],
      onSubmit: async ({ target }) => {
        const value = String(target || "").replace(/[\s,.]/g, "");
        if (value && !/^\d+$/.test(value)) throw new Error("A word target is a whole number of words.");
        const number = value ? Number(value) : null;
        if (number !== null && (number < 1 || number > 10_000_000)) throw new Error("A word target is between 1 and 10,000,000.");
        this.session.setMeta({ target: number });
        await this.session.flush();
        this.countSoon(0);
        this.say(number ? `Word target ${number.toLocaleString()}.` : "No word target.");
      },
    });
  }

  // --- saving, in words ---

  renderStatus() {
    const { status, error, savedAt, base } = this.session;
    let text = "";
    this.retryButton.hidden = true;
    if (status === "saving") text = "Saving…";
    else if (status === "dirty") text = "Not saved yet";
    else if (status === "error") {
      const seconds = Math.max(0, Math.ceil(((this.session.retryAt || Date.now()) - Date.now()) / 1000));
      text = `Not saved, retrying${seconds ? ` in ${seconds} s` : ""}. ${error} Your text is still here.`;
      this.retryButton.hidden = false;
    } else if (status === "conflict") text = "Not saved: changed in another window.";
    else if (status === "too-long") {
      text = `Not saved. ${error}`;
      this.retryButton.hidden = false;
    } else if (savedAt) text = `Saved ${timeOf(savedAt)}`;
    else text = base?.exists ? `Saved ${base.updated_at ? timeOf(new Date(base.updated_at)) : ""}`.trim() : "Nothing written yet";
    this.statusText.textContent = text;
    // Said aloud only when it matters: a problem, and its end.
    if (status !== this.lastSaid && ["error", "conflict", "too-long"].includes(status)) this.say(text);
    if (status === "saved" && ["error", "too-long"].includes(this.lastSaid)) this.say("Saved again.");
    this.lastSaid = status;
  }

  // --- the local copy, offered back ---

  offerDraft() {
    const { worldId } = this.ctx.store;
    const draft = readDraft(worldId, this.planId, this.chapterId);
    const base = this.session.base;
    if (!draft || draft.text === base.text) {
      clearDraft(worldId, this.planId, this.chapterId);
      return;
    }
    const newer = draft.base_revision !== base.revision;
    const when = draft.at ? new Date(draft.at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "earlier";
    const recover = h("button", { type: "button", class: "button primary small" }, "Recover it");
    const discard = h("button", { type: "button", class: "button ghost small" }, "Discard it");
    this.showBanner("alert",
      h("p", {}, `Text from ${when} that wasn't saved was kept on this computer (${countWords(draft.text).toLocaleString()} words).`
        + (newer ? " The chapter was saved elsewhere since; recovering keeps that version in its history first." : "")
        + " Discarding keeps it in the chapter's version history."),
      recover, discard);
    recover.addEventListener("click", async () => {
      this.hideBanner();
      setLines(this.editor, draft.text);
      this.countSoon(0);
      this.session.dirty = true;
      await this.session.save({ replacing: newer });
      this.say("Recovered the text kept on this computer.");
      this.editor.focus();
    });
    discard.addEventListener("click", async () => {
      try {
        await api.post(`${this.session.url}/set-aside`, { text: draft.text, note: "Unsaved text kept on this computer, set aside when the chapter was opened again" });
        clearDraft(worldId, this.planId, this.chapterId);
        this.hideBanner();
        this.say("Discarded. It's kept in the chapter's version history.");
      } catch (failure) {
        this.say(`Not discarded: it couldn't be kept in history first. ${failure.message}`);
      }
    });
    recover.focus();
  }

  // --- a conflict: never overwrite, ask ---

  showConflict() {
    const keep = h("button", { type: "button", class: "button primary small" }, "Keep mine");
    const theirs = h("button", { type: "button", class: "button ghost small" }, "Use theirs");
    const compare = h("button", { type: "button", class: "button ghost small" }, "Compare…");
    this.showBanner("alert",
      h("p", {}, "This chapter was changed in another window. Your text is kept in its version history either way. "
        + "Keep mine saves it on top (theirs stays in history); Use theirs shows theirs here."),
      keep, theirs, compare);
    keep.addEventListener("click", async () => {
      this.hideBanner();
      await this.session.keepMine();
      this.say("Kept your text; the other version is in the chapter's history.");
    });
    theirs.addEventListener("click", () => {
      const text = this.session.useTheirs();
      this.hideBanner();
      if (text !== null) applyText(this.editor, text);
      this.session.keepDraft();
      this.countSoon(0);
      this.say("Showing the other window's text; yours is in the chapter's history.");
    });
    compare.addEventListener("click", () => this.openHistory());
  }

  showBanner(role, ...children) {
    this.banner.replaceChildren(icon("alert", "icon small"), ...children);
    this.banner.setAttribute("role", role);
    this.banner.hidden = false;
  }

  hideBanner() {
    this.banner.hidden = true;
    this.banner.replaceChildren();
  }

  // --- the plan: titles, neighbours, scenes ---

  get position() {
    const chapters = this.plan?.data?.chapters || [];
    const c = chapters.findIndex((chapter) => chapter.id === this.chapterId);
    return { chapters, c, chapter: chapters[c] };
  }

  renderPlan() {
    const { chapters, c, chapter } = this.position;
    this.crumb.lastChild.textContent = this.plan?.title || "Story plan";
    this.crumb.setAttribute("aria-label", `Open ${this.plan?.title || "the plan"} in the planner`);
    if (!chapter) {
      this.message.hidden = false;
      this.message.textContent = "This chapter isn't in its plan any more. Its text is safe: in the trash if the chapter was deleted, or listed under Trash… → Chapter text without a chapter.";
      this.editor.contentEditable = "false";
      return;
    }
    const label = chapterLabel(chapter, c);
    this.heading.textContent = label;
    this.links.rebuild();  // chapter titles are link targets
    if (this.ctx.tab.state.title !== label) {
      this.ctx.tab.state = { ...this.ctx.tab.state, title: label };
      this.ctx.workspace.tabStateChanged(this.ctx.tab.key);
    }
    const prev = chapters[c - 1];
    const next = chapters[c + 1];
    this.prevButton.disabled = !prev;
    this.nextButton.disabled = !next;
    this.prevButton.setAttribute("aria-label", prev ? `Previous chapter: ${chapterLabel(prev, c - 1)}` : "No previous chapter");
    this.nextButton.setAttribute("aria-label", next ? `Next chapter: ${chapterLabel(next, c + 1)}` : "No next chapter");
    this.prevButton.title = this.prevButton.getAttribute("aria-label");
    this.nextButton.title = this.nextButton.getAttribute("aria-label");
    const name = (cardId) => this.ctx.store.getDoc("card", cardId)?.title;
    this.sideList.replaceChildren(...(chapter.scenes.length ? chapter.scenes.map((scene, s) => {
      const open = h("button", { type: "button", class: "ms-scene-open" }, `${c + 1}.${s + 1} ${scene.title || "Untitled scene"}`);
      open.addEventListener("click", () => this.openInPlanner({ kind: "scene", id: scene.id }));
      const cards = [
        scene.pov && name(scene.pov) ? `Point of view: ${name(scene.pov)}` : "",
        scene.place && name(scene.place) ? `Place: ${name(scene.place)}` : "",
        (scene.cards || []).map(name).filter(Boolean).length ? `Present: ${(scene.cards || []).map(name).filter(Boolean).join(", ")}` : "",
      ].filter(Boolean);
      return h("li", { class: "ms-scene" }, open,
        scene.status ? h("span", { class: "ms-scene-status" }, scene.status) : null,
        cards.length ? h("p", { class: "ms-scene-cards" }, cards.join(" · ")) : null,
        scene.note ? h("p", { class: "ms-scene-note" }, scene.note) : null);
    }) : [h("li", { class: "ms-scene-none" }, "No scenes planned for this chapter.")]));
  }

  openNeighbour(by) {
    const { chapters, c } = this.position;
    const target = chapters[c + by];
    if (!target) return;
    this.ctx.open("chapter", chapterKey(this.planId, target.id), { focus: true, state: { title: chapterLabel(target, c + by) } });
  }

  openInPlanner(select = { kind: "chapter", id: this.chapterId }) {
    const pane = this.ctx.open("plan", this.planId, { focus: true, state: { select } });
    pane?.view?.select?.(select);
  }

  openHistory() {
    openHistory(this.ctx, { kind: "chapter", id: this.id, title: this.heading.textContent });
  }

  openFind() {
    if (this.mode === "read") this.setMode("write");
    this.find.show();
  }

  // --- language ---

  applyLanguage() {
    const own = this.session.base?.language || "";
    const fallback = this.ctx.store.world?.manuscript_language || "";
    const tag = own || fallback;
    if (tag) {
      this.editor.setAttribute("lang", tag);
      this.reading.setAttribute("lang", tag);
    } else {
      this.editor.removeAttribute("lang");
      this.reading.removeAttribute("lang");
    }
    this.languageButton.lastChild.textContent = tag ? languageName(tag) : "Language";
    this.languageButton.setAttribute("aria-label", `Language of this chapter: ${tag ? languageName(tag) : "the browser's"}${own ? "" : " (the world's default)"}`);
  }

  languageItems() {
    const own = this.session.base?.language || "";
    const fallback = this.ctx.store.world?.manuscript_language || "";
    const set = (tag) => {
      this.session.base = { ...this.session.base, language: tag };
      this.session.setMeta({ language: tag });
      this.applyLanguage();
      this.say(tag ? `Language: ${languageName(tag)}.` : "Language: the world's default.");
    };
    return [
      { heading: "Spellcheck and quote marks in" },
      { label: fallback ? `The world's default (${languageName(fallback)})` : "The world's default (the browser's)", checked: !own, onSelect: () => set("") },
      ...LANGUAGES.map((tag) => ({ label: `${languageName(tag)} (${tag})`, checked: own === tag, onSelect: () => set(tag) })),
      { separator: true },
      {
        label: "Other…", icon: "language",
        onSelect: () => formDialog({
          title: "Language of this chapter",
          fields: [{ name: "tag", label: "Language tag (for example es-AR)", value: own, required: true }],
          onSubmit: ({ tag }) => {
            const value = String(tag).trim();
            if (!/^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$/.test(value)) throw new Error("A language tag looks like es, en-GB or pt-BR.");
            set(value);
          },
        }),
      },
    ];
  }

  // --- display: this viewer's own ---

  setPref(key, value) {
    this.prefs = { ...loadPrefs(), [key]: value };
    savePrefs(this.prefs);
    this.applyPrefs();
    if (key === "focus") this.say(value ? "Focus mode: the side panels are hidden." : "Focus mode off.");
    if (key === "scenes") this.say(value ? "Side panel shown." : "Side panel hidden.");
  }

  applyPrefs() {
    const { size, width, spacing, scenes, focus, font, typewriter } = this.prefs;
    const face = FONTS[font]?.[1];
    if (face) this.root.style.setProperty("--ms-font", face);
    else this.root.style.removeProperty("--ms-font");
    this.root.classList.toggle("is-typewriter", Boolean(typewriter));
    if (typewriter) this.followCaret();
    this.root.style.setProperty("--ms-size", `${(SIZES[size] || SIZES.m)[1]}px`);
    this.root.style.setProperty("--ms-width", (WIDTHS[width] || WIDTHS.medium)[1]);
    this.root.style.setProperty("--ms-spacing", SPACINGS[spacing] ? spacing : "1.6");
    this.side.hidden = !scenes || focus;
    this.scenesButton.setAttribute("aria-pressed", String(Boolean(scenes) && !focus));
    this.scenesButton.disabled = Boolean(focus);
    this.focusButton.setAttribute("aria-pressed", String(Boolean(focus)));
    this.root.classList.toggle("is-focus", Boolean(focus));
    if (focus) {
      document.body.classList.add("ms-focus");
      if (this.ctx.workspace.maximized !== this.ctx.pane) this.ctx.workspace.setMaximized(this.ctx.pane);
      this.focusing = true;
    } else if (this.focusing) {
      this.leaveFocus();
    }
  }

  leaveFocus() {
    document.body.classList.remove("ms-focus");
    if (this.ctx.workspace.maximized === this.ctx.pane) this.ctx.workspace.setMaximized(null);
    this.focusing = false;
  }

  displayItems() {
    const radio = (key, options, label) => [{ heading: label },
      ...Object.entries(options).map(([value, text]) => ({
        label: Array.isArray(text) ? text[0] : text, checked: String(this.prefs[key]) === value, keepOpen: true,
        onSelect: () => this.setPref(key, value),
      }))];
    return [...radio("size", SIZES, "Text size"), { separator: true }, ...radio("width", WIDTHS, "Line width"),
      { separator: true }, ...radio("spacing", SPACINGS, "Line spacing"),
      { separator: true }, { heading: "Font (on this screen)" },
      ...Object.entries(FONTS).map(([value, [label, , lacks]]) => ({
        label, hint: lacks || undefined, checked: (this.prefs.font || "") === value, keepOpen: true,
        onSelect: () => this.setPref("font", value),
      })),
      { separator: true },
      { label: "Typewriter scrolling", checked: Boolean(this.prefs.typewriter), checkbox: true, keepOpen: true, onSelect: () => {
        this.setPref("typewriter", !this.prefs.typewriter);
        this.say(this.prefs.typewriter ? "Typewriter scrolling on." : "Typewriter scrolling off.");
      } },
      { label: "Smart punctuation (this chapter)", checked: this.smartPunctuation, checkbox: true, keepOpen: true, onSelect: () => this.setSmartPunctuation(!this.smartPunctuation) }];
  }

  // --- writing and reading ---

  setMode(mode, { quiet = false } = {}) {
    this.mode = mode;
    for (const button of this.modeButtons) button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
    const reading = mode === "read";
    if (reading) {
      this.session.flush();
      this.drawReading();
      if (this.find.open) this.find.close();
    }
    this.editor.hidden = reading;
    this.formatBar.setHidden(reading);
    this.reading.hidden = !reading;
    this.findButton.disabled = reading;
    if (this.ctx.tab.state.mode !== mode) {
      this.ctx.tab.state = { ...this.ctx.tab.state, mode };
      this.ctx.workspace.tabStateChanged(this.ctx.tab.key);
    }
    if (!quiet) {
      this.say(reading ? "Reading mode." : "Writing mode.");
      (reading ? this.reading : this.editor).focus({ preventScroll: true });
    }
  }

  destroy() {
    this.alive = false;
    this.session.flush();
    if (this.focusing) this.leaveFocus();
    this.find.destroy();
    this.picker.destroy();
    this.formatBar.destroy();
    this.links.destroy();
    this.linkedFrom.destroy();
    clearTimeout(this.flashTimer);
    this.unwatchMarks?.();
    clearInterval(this.ticker);
    clearTimeout(this.countTimer);
    this.ctx.store.flushers.delete(this.flusher);
    this.ctx.store.removeEventListener("document", this.onDocument);
    document.removeEventListener("visibilitychange", this.onHidden);
    window.removeEventListener("pagehide", this.onPageHide);
    // The session's own listener goes once its last save has been answered.
    Promise.resolve(this.session.inflight).finally(() => this.session.dispose());
    this.root.remove();
  }
}

registerKind("chapter", {
  label: "Chapter",
  fullBleed: true,
  icon: "pen",
  listed: false,
  documents: false,
  exists: (id, store) => Boolean(store.getDoc("plan", split(id)[0])),
  title: (id, store, state) => state?.title || "Chapter",
  mount: (container, id, ctx) => new ChapterView(container, id, ctx),
  menuItems: (id, ctx) => [
    { label: "Version history…", icon: "restore", onSelect: () => openHistory(ctx, { kind: "chapter", id, title: ctx.tab?.state?.title || "Chapter" }) },
    { label: "Open in the planner", icon: "plan", onSelect: () => {
      const [planId, chapterId] = split(id);
      const pane = ctx.open("plan", planId, { focus: true, state: { select: { kind: "chapter", id: chapterId } } });
      pane?.view?.select?.({ kind: "chapter", id: chapterId });
    } },
  ],
});
