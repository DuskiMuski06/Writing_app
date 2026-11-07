// What a fresh "+" tab shows: a quick-open search over every document, plus
// the create buttons. Picking a document replaces this tab with it.
import { h, icon, fold } from "../dom.js";
import { allKinds, getKind, registerKind } from "./index.js";

function mount(container, _id, ctx) {
  const input = h("input", { type: "search", class: "quick-open-input", placeholder: "Open a document…",
    "aria-label": "Open a document", autocomplete: "off", spellcheck: "false" });
  const results = h("ul", { class: "quick-open-results", role: "list" });
  const creators = h("div", { class: "quick-open-create", role: "group", "aria-label": "Create" });

  for (const kind of allKinds()) {
    if (!kind.listed) continue;
    const ready = typeof kind.create === "function";
    const button = h("button", { type: "button", class: "button ghost", disabled: !ready,
      "aria-haspopup": kind.createMenu ? "menu" : null, "aria-expanded": kind.createMenu ? "false" : null },
      icon(kind.icon, "icon small"), ready ? kind.actionLabel || `New ${kind.singular.toLowerCase()}` : `${kind.singular} (later)`);
    if (ready) button.addEventListener("click", () => getKind(kind.name).create(ctx, button));
    creators.append(button);
  }

  const render = () => {
    const needle = fold(input.value.trim());
    const docs = [...ctx.store.documents.values()]
      .filter((doc) => !needle || [doc.title, ...(doc.aliases || [])].some((t) => fold(t).includes(needle)))
      .sort((a, b) => (needle ? a.title.localeCompare(b.title) : b.updated_at.localeCompare(a.updated_at)))
      .slice(0, 12);
    results.replaceChildren(...docs.map((doc) => {
      const kind = getKind(doc.kind);
      const button = h("button", { type: "button", class: "quick-open-item", style: kind?.docTone?.(doc, ctx.store) || {}, dataset: { doc: `${doc.kind}:${doc.id}` } },
        h("span", { class: "doc-thumb is-icon" }, kind?.docIcon?.(doc, ctx.store) || icon(kind?.icon || "file", "icon small")),
        h("span", { class: "doc-title" }, doc.title));
      button.addEventListener("click", (event) => ctx.open(doc.kind, doc.id, { beside: event.ctrlKey || event.metaKey, replace: true }));
      return h("li", {}, button);
    }));
    if (!docs.length) results.append(h("li", { class: "doc-empty" }, needle ? "Nothing matches." : "No documents yet."));
  };

  input.addEventListener("input", render);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") results.querySelector("button")?.click();
    if (event.key === "ArrowDown") { event.preventDefault(); results.querySelector("button")?.focus(); }
  });
  results.addEventListener("keydown", (event) => {
    const buttons = [...results.querySelectorAll("button")];
    const index = buttons.indexOf(document.activeElement);
    if (event.key === "ArrowDown") { event.preventDefault(); buttons[Math.min(index + 1, buttons.length - 1)]?.focus(); }
    if (event.key === "ArrowUp") { event.preventDefault(); (index <= 0 ? input : buttons[index - 1]).focus(); }
  });

  const root = h("div", { class: "quick-open" },
    h("h1", { class: "quick-open-title" }, "Open something"),
    h("label", { class: "search large" }, icon("search", "icon"), input),
    h("h2", { class: "quick-open-label" }, "Recent"),
    results,
    creators);
  container.append(root);
  render();
  ctx.store.addEventListener("documents", render);

  return {
    focus: () => input.focus(),
    destroy() {
      ctx.store.removeEventListener("documents", render);
      root.remove();
    },
  };
}

registerKind("newtab", { label: "New tab", singular: "New tab", icon: "file", listed: false, mount, title: () => "New tab" });
