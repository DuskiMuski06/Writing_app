// Card type pages (list and editor): readable icon colours for each type, and the
// editor's Custom colour popover.
import { HEX, variants } from "./tones.js";

// Each type row carries its colour (a tone variable or a custom hex); its icon
// takes the readable variant for this style (app.css falls back to the old mix).
for (const el of document.querySelectorAll("[data-type-color]")) {
  el.style.setProperty("--type-ui", variants(el.dataset.typeColor).ui);
}

const custom = document.getElementById("tone-custom");
if (custom) customColour(custom);

function customColour(radio) {
  const form = radio.form;
  const swatch = radio.closest(".swatch");
  const pop = document.getElementById("custom-colour");
  const value = document.getElementById("custom-value");
  const wheel = document.getElementById("colour-wheel");
  const hex = document.getElementById("colour-hex");
  const error = document.getElementById("colour-error");
  const done = document.getElementById("colour-done");
  const nameInput = form.elements.namedItem("name");
  const iconInput = form.elements.namedItem("icon");

  const open = () => {
    pop.hidden = false;
    radio.setAttribute("aria-expanded", "true");
    if (!hex.value) {
      hex.value = wheel.value;
      update();
    }
  };
  const close = ({ focus = false } = {}) => {
    pop.hidden = true;
    radio.setAttribute("aria-expanded", "false");
    if (focus) radio.focus();
  };

  // A valid hex is applied everywhere at once; anything else only shows the error.
  const apply = (colour) => {
    value.value = colour;
    swatch.classList.add("has-colour");
    swatch.style.setProperty("--type", colour);
    const { ui, text } = variants(colour);
    pop.style.setProperty("--type", colour);
    pop.style.setProperty("--type-ui", ui);
    pop.style.setProperty("--type-text", text);
  };
  const update = () => {
    const typed = hex.value.trim();
    if (HEX.test(typed)) {
      error.textContent = "";
      hex.removeAttribute("aria-invalid");
      wheel.value = typed.toLowerCase();
      apply(typed.toLowerCase());
    } else {
      value.value = typed;
      error.textContent = typed ? "Enter the colour as # and six hex digits (0–9, a–f)." : "Enter a colour.";
      hex.setAttribute("aria-invalid", "true");
    }
  };

  // The preview chip: this type's icon and name, as the sidebar and panes show it.
  const renderChips = () => {
    const iconName = iconInput.value.trim();
    for (const chip of pop.querySelectorAll(".colour-chip")) {
      const icon = chip.querySelector(".colour-chip-icon");
      if (document.getElementById(`i-${iconName}`)) {
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("class", "icon");
        svg.setAttribute("aria-hidden", "true");
        const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
        use.setAttribute("href", `#i-${iconName}`);
        svg.append(use);
        icon.replaceChildren(svg);
      } else {
        icon.textContent = iconName || nameInput.value.trim().slice(0, 1);
      }
      chip.querySelector(".colour-chip-name").textContent = nameInput.value.trim() || "Card type";
    }
  };

  radio.addEventListener("click", open);
  radio.addEventListener("change", () => { if (radio.checked) open(); });
  for (const other of form.querySelectorAll('input[name="tone"]:not(#tone-custom)')) {
    other.addEventListener("change", () => close());
  }
  wheel.addEventListener("input", () => {
    hex.value = wheel.value;
    update();
  });
  hex.addEventListener("input", update);
  done.addEventListener("click", () => close({ focus: true }));
  // Escape closes it from inside, or from the Custom circle itself (arrow keys
  // open it while focus stays on the circle).
  for (const el of [pop, radio]) {
    el.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !pop.hidden) {
        event.preventDefault();
        close({ focus: true });
      }
    });
  }
  nameInput.addEventListener("input", renderChips);
  // The icon is a group of radios (its RadioNodeList's value is the chosen one).
  form.addEventListener("change", (event) => { if (event.target.name === "icon") renderChips(); });

  // Never saved silently: an invalid custom colour stops the form here.
  form.addEventListener("submit", (event) => {
    if (!radio.checked) return;
    update();
    if (!HEX.test(hex.value.trim())) {
      event.preventDefault();
      open();
      hex.focus();
    }
  });

  renderChips();
  if (HEX.test(hex.value.trim())) apply(hex.value.trim().toLowerCase());
  else if (!pop.hidden) update();
}
