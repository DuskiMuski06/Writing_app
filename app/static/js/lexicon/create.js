// Making a language: the first-run intro (only while the world has none) and the
// create form, shown in a temporary "New language" tab that the new language
// replaces. Everything chosen here can be changed later in the language's settings.
//
// The form sends one multipart request (POST /languages), which checks the name,
// script, icon and font together, so every problem shows at once under its field
// and nothing is created until all of them pass.
import { api, urls } from "../api.js";
import { announce, h, icon, uid } from "../dom.js";
import { registerKind } from "../kinds/index.js";
import { loadFontData } from "../scripts/font.js";
import { allScripts, writeWord } from "../scripts/index.js";
import { defaultFontMap, defaultGlyphMap, mapToText } from "../scripts/tokenize.js";

const ICON_TYPES = "image/png,image/jpeg,image/webp,image/gif";
const FONT_TYPES = ".ttf,.otf,.woff,.woff2";

const STEPS = [
  { icon: "pen", title: "Name it", text: "Whatever its speakers call it." },
  { icon: "letter", title: "Choose a script",
    text: "Every word is written in it automatically, through a letter map you can edit. Or upload a font of your own." },
  { icon: "book", title: "Add words", text: "Each one gets senses with examples, a pronunciation and sections of your own." },
  { icon: "sparkle", title: "Turn on detection",
    text: "Its words are then marked wherever you write them, with their meaning a hover away." },
];

// A preview language: default maps, no fused pairs, in the given script.
const sample = (script) => ({ id: "preview", data: { script, letter_maps: { glyph: defaultGlyphMap(), font: defaultFontMap() }, fused_pairs: [] } });

let fontPicks = 0;

function mount(container, _id, ctx) {
  const { store } = ctx;
  const root = h("div", { class: "lx-page" });
  container.append(root);
  let focusTarget = null;

  const close = () => ctx.workspace.closeTab(ctx.tab.key);

  function showIntro() {
    const start = h("button", { type: "button", class: "button primary lx-start" }, "Start");
    start.addEventListener("click", () => {
      showForm({ fromIntro: true });
      focusTarget.focus();
    });
    // The heading, drawn in Vellum, purely as decoration.
    const flourish = writeWord(sample("vellum"), "a language of your own");
    flourish.removeAttribute("role");
    flourish.removeAttribute("aria-label");
    flourish.setAttribute("aria-hidden", "true");
    root.replaceChildren(h("section", { class: "lx-intro", "aria-labelledby": "lx-intro-title" },
      h("div", { class: "lx-flourish" }, flourish),
      h("h1", { class: "lx-intro-title", id: "lx-intro-title" }, "A language of your own"),
      h("p", { class: "lx-intro-lead" }, "Four steps. You can change any of them later."),
      h("ol", { class: "lx-steps" }, STEPS.map((step) => h("li", { class: "lx-step" },
        h("span", { class: "lx-step-icon", "aria-hidden": "true" }, icon(step.icon)),
        h("span", { class: "lx-step-text" }, h("strong", {}, step.title), h("span", {}, step.text))))),
      h("div", { class: "lx-intro-foot" }, start)));
    focusTarget = start;
  }

  function showForm({ fromIntro = false } = {}) {
    const ids = { name: uid("lxn-"), icon: uid("lxi-"), script: uid("lxs-"), font: uid("lxf-"), general: uid("lxg-") };
    const errors = {};
    const errorEl = (key) => {
      errors[key] = h("p", { class: "form-error lx-field-error", id: `${ids[key]}-error`, role: "alert" });
      return errors[key];
    };
    let iconFile = null;
    let iconUrl = "";
    let fontFile = null;
    let fontEntry = null;

    // Back to the intro if that's where the form was opened from, else Cancel.
    const back = h("button", { type: "button", class: "button ghost small lx-back" },
      icon(fromIntro ? "arrow-left" : "x", "icon small"), fromIntro ? "Back" : "Cancel");
    back.addEventListener("click", () => (fromIntro ? (showIntro(), focusTarget.focus()) : close()));

    // --- icon ---
    const iconInput = h("input", { type: "file", accept: ICON_TYPES, hidden: true });
    const iconPreview = h("span", { class: "lx-icon-preview" });
    const iconButton = h("button", { type: "button", class: "lx-icon-pick", id: ids.icon,
      "aria-describedby": `${ids.icon}-hint ${ids.icon}-error` }, iconPreview);
    const iconRemove = h("button", { type: "button", class: "button ghost small", hidden: true }, icon("x", "icon small"), "Remove");
    const renderIcon = () => {
      if (iconUrl) URL.revokeObjectURL(iconUrl);
      iconUrl = iconFile ? URL.createObjectURL(iconFile) : "";
      iconPreview.replaceChildren(iconFile
        ? h("img", { src: iconUrl, alt: "" })
        : h("span", { class: "lx-icon-empty" }, icon("image"), h("span", {}, "Add")));
      iconButton.setAttribute("aria-label", iconFile ? `Change the icon (${iconFile.name})` : "Choose an icon");
      iconRemove.hidden = !iconFile;
    };
    iconButton.addEventListener("click", () => iconInput.click());
    iconInput.addEventListener("change", () => {
      if (iconInput.files[0]) iconFile = iconInput.files[0];
      iconInput.value = "";
      errors.icon.textContent = "";
      renderIcon();
    });
    iconRemove.addEventListener("click", () => {
      iconFile = null;
      renderIcon();
      iconButton.focus();
    });
    renderIcon();

    // --- name ---
    const nameInput = h("input", { type: "text", id: ids.name, class: "lx-name-input", autocomplete: "off",
      spellcheck: "false", required: true, "aria-describedby": `${ids.name}-error` });

    // --- script ---
    const group = `script-${ids.script}`;
    const options = h("div", { class: "lx-script-options", role: "radiogroup", "aria-labelledby": ids.script,
      "aria-describedby": `${ids.script}-error` });
    const choices = [
      ...allScripts().map((script) => ({ id: script.id, label: script.label, note: script.note })),
      { id: "none", label: "Latin letters only", note: "no script yet" },
    ];
    const option = (choice) => {
      const radio = h("input", { type: "radio", name: group, value: choice.id, class: "lx-script-radio" });
      const preview = h("span", { class: "lx-script-preview", "aria-hidden": "true" });
      const label = h("label", { class: "lx-script-option", dataset: { script: choice.id } }, radio, preview,
        h("span", { class: "lx-script-name" }, choice.label),
        h("span", { class: "lx-script-note" }, choice.note));
      radio.addEventListener("change", () => {
        errors.script.textContent = "";
        markChosen();
      });
      return { id: choice.id, title: choice.label, radio, preview, label };
    };
    const rendered = choices.map(option);
    const fontChoice = option({ id: "font", label: "Your font", note: "" });
    fontChoice.label.hidden = true;
    const fontRemove = h("button", { type: "button", class: "icon-button lx-font-remove", "aria-label": "Don't use this font" }, icon("x", "icon small"));
    fontChoice.label.append(fontRemove);
    options.append(...rendered.map((c) => c.label), fontChoice.label);
    rendered[0].radio.checked = true;

    const all = () => [...rendered, fontChoice];
    const chosen = () => all().find((c) => c.radio.checked)?.id || "none";
    const markChosen = () => {
      for (const c of all()) c.label.classList.toggle("is-chosen", c.radio.checked);
    };

    const fontInput = h("input", { type: "file", accept: FONT_TYPES, hidden: true });
    const fontLink = h("button", { type: "button", class: "lx-link", id: ids.font, "aria-describedby": `${ids.font}-error` },
      "Or upload a font of your own…");
    fontLink.addEventListener("click", () => fontInput.click());
    fontInput.addEventListener("change", async () => {
      const file = fontInput.files[0];
      fontInput.value = "";
      if (!file) return;
      fontFile = file;
      errors.font.textContent = "";
      fontChoice.label.hidden = false;
      fontChoice.label.querySelector(".lx-script-note").textContent = file.name;
      fontChoice.radio.checked = true;
      fontLink.textContent = "Choose another font…";
      markChosen();
      // Preview from the file itself, before anything is uploaded.
      fontEntry = loadFontData(`${(fontPicks += 1)}`, await file.arrayBuffer());
      renderPreviews();
      await fontEntry.ready;
      if (fontFile === file) {
        if (fontEntry.state === "error") {
          errors.font.textContent = "This browser couldn't read that font, so its words would show in Latin letters. The server checks it again when you create the language.";
        }
        renderPreviews();
      }
    });
    fontRemove.addEventListener("click", () => {
      fontFile = null;
      fontEntry = null;
      fontChoice.label.hidden = true;
      errors.font.textContent = "";
      fontLink.textContent = "Or upload a font of your own…";
      if (fontChoice.radio.checked) rendered[0].radio.checked = true;
      markChosen();
      fontLink.focus();
    });

    function renderPreviews() {
      const name = nameInput.value.trim();
      for (const c of rendered) {
        const text = name || c.title;
        const word = c.id === "none" ? h("span", { class: "lx-latin" }, text) : writeWord(sample(c.id), text);
        c.preview.replaceChildren(word || "");
      }
      if (fontFile) {
        const text = name || "Your font";
        fontChoice.preview.replaceChildren(fontEntry?.state === "ready"
          ? h("span", { class: "script-font", style: { "font-family": `"${fontEntry.family}"` } }, mapToText(text, defaultFontMap()))
          : h("span", { class: "lx-latin" }, text));
      }
    }
    nameInput.addEventListener("input", () => {
      errors.name.textContent = "";
      renderPreviews();
    });

    // --- create ---
    const create = h("button", { type: "submit", class: "button primary" }, "Create");
    const form = h("form", { class: "lx-form", novalidate: true },
      h("div", { class: "lx-form-top" }, back),
      h("h1", { class: "lx-form-title" }, "New language"),
      h("div", { class: "lx-field" },
        h("span", { class: "lx-label", id: `${ids.icon}-label` }, "Icon"),
        h("div", { class: "lx-icon-row" }, iconButton, iconRemove, iconInput),
        h("p", { class: "lx-hint", id: `${ids.icon}-hint` }, "A picture, like a card's. Optional."),
        errorEl("icon")),
      h("div", { class: "lx-field" },
        h("label", { class: "lx-label", for: ids.name }, "Name of the language"),
        nameInput, errorEl("name")),
      h("div", { class: "lx-field" },
        h("span", { class: "lx-label", id: ids.script }, "Script"),
        options, errorEl("script"),
        h("div", { class: "lx-font-row" }, fontLink, fontInput), errorEl("font")),
      errorEl("general"),
      h("div", { class: "lx-form-foot" }, create));

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      for (const el of Object.values(errors)) el.textContent = "";
      const script = chosen();
      const body = new FormData();
      body.append("name", nameInput.value);
      body.append("script", script);
      if (iconFile) body.append("icon", iconFile, iconFile.name);
      if (fontFile && script === "font") body.append("font", fontFile, fontFile.name);
      create.disabled = true;
      create.textContent = "Creating…";
      try {
        const doc = await api.post(urls.languages(store.worldId), body);
        await store.refreshDocuments();
        // Opening it here uses up this temporary tab.
        ctx.open("language", doc.id, { focus: true });
        announce(`Created ${doc.title}.`);
      } catch (error) {
        create.disabled = false;
        create.textContent = "Create";
        const found = error.detail?.errors || {};
        const fields = { name: nameInput, icon: iconButton, script: rendered[0].radio, font: fontLink };
        let first = null;
        for (const [key, message] of Object.entries(found)) {
          const target = errors[key] || errors.general;
          target.textContent = message;
          first ??= fields[key] || null;
        }
        if (!Object.keys(found).length) errors.general.textContent = `Couldn't create the language. ${error.message}`;
        nameInput.setAttribute("aria-invalid", String(Boolean(found.name)));
        (first || create).focus();
      }
    });

    root.replaceChildren(form);
    markChosen();
    renderPreviews();
    focusTarget = nameInput;
  }

  if ([...store.documents.values()].some((doc) => doc.kind === "language")) showForm();
  else showIntro();

  return {
    focus: () => focusTarget?.focus(),
    destroy: () => root.remove(),
  };
}

registerKind("language-new", {
  label: "New language",
  singular: "New language",
  icon: "language",
  listed: false,
  documents: false,
  transient: true,     // used up by the language it creates; never saved with the layout
  exists: () => false,
  title: () => "New language",
  mount,
});

/** Open the intro or create form, or bring forward one that's already open. */
export function newLanguage(ctx) {
  const open = ctx.workspace.tabs.find((tab) => tab.kind === "language-new");
  if (open) {
    ctx.workspace.activateTab(open.key);
    ctx.workspace.paneShowing(open.key)?.view?.focus?.();
    return;
  }
  ctx.open("language-new", uid("new-"), { focus: true });
}
