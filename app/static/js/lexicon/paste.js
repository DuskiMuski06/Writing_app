// "Paste a list": one word per line as "word = meaning", previewed before anything
// is imported. The preview is the server's own dry run of the import, so what it
// promises is exactly what Import does (spellings already in the language, or
// earlier in the paste, are skipped and counted; each new word gets one sense).
import { api, urls } from "../api.js";
import { dialogShell } from "../dialogs.js";
import { h, icon, uid } from "../dom.js";

const PREVIEW_DELAY = 300;  // ms after typing stops
const STATUS = {
  new: { label: "New", icon: "plus" },
  duplicate: { label: "Already there (skipped)", icon: "check" },
  invalid: { label: "Couldn't read", icon: "alert" },
};

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** Resolves with the import result ({counts, created}) or null if nothing was imported. */
export function pasteDialog(ctx, language) {
  return new Promise((resolve) => {
    const url = `${urls.words(ctx.store.worldId, language.id)}/import`;
    const helpId = uid("paste-help-");
    const dialog = dialogShell("Paste a list", helpId);
    dialog.classList.add("lx-paste");

    const text = h("textarea", { class: "lx-paste-text", rows: 8, spellcheck: "false",
      "aria-label": "Words to import, one per line", "aria-describedby": helpId });
    const counts = h("p", { class: "lx-paste-counts", role: "status" });
    const table = h("table", { class: "lx-paste-table" });
    const tableWrap = h("div", { class: "lx-paste-preview", tabindex: "0", "aria-label": "Preview" }, table);
    tableWrap.hidden = true;
    const error = h("p", { class: "form-error", role: "alert" });
    const importButton = h("button", { type: "button", class: "button primary", disabled: true }, "Import");
    const cancel = h("button", { type: "button", class: "button ghost" }, "Cancel");
    cancel.addEventListener("click", () => dialog.close(""));

    let result = null;
    let seq = 0;
    let timer = null;
    let preview = null;

    async function refresh() {
      const mine = (seq += 1);
      if (!text.value.trim()) {
        preview = null;
        render();
        return;
      }
      try {
        const response = await api.post(url, { text: text.value, dry_run: true });
        if (mine !== seq) return;  // a newer preview is on its way
        preview = response;
        error.textContent = "";
      } catch (failure) {
        if (mine !== seq) return;
        preview = null;
        error.textContent = failure.message;
      }
      render();
    }

    function render() {
      const rows = preview?.rows || [];
      tableWrap.hidden = !rows.length;
      const c = preview?.counts || { new: 0, duplicate: 0, invalid: 0 };
      counts.textContent = rows.length
        ? [plural(c.new, "new word"), c.duplicate ? `${c.duplicate} already there (skipped)` : "",
          c.invalid ? `${c.invalid} couldn't be read` : ""].filter(Boolean).join(" · ")
        : "";
      importButton.disabled = !c.new;
      importButton.textContent = c.new ? `Import ${plural(c.new, "word")}` : "Import";
      table.replaceChildren(
        h("thead", {}, h("tr", {}, ["Line", "Word", "Meaning", "Result"].map((t) => h("th", { scope: "col" }, t)))),
        h("tbody", {}, rows.map((row) => h("tr", { class: `is-${row.status}` },
          h("td", { class: "lx-paste-line" }, String(row.line)),
          h("td", { class: "lx-paste-word" }, row.spelling),
          h("td", {}, row.meaning),
          h("td", { class: "lx-paste-status" }, icon(STATUS[row.status].icon, "icon small"),
            h("span", {}, row.message && row.status === "invalid" ? `${STATUS.invalid.label}: ${row.message}` : STATUS[row.status].label))))));
    }

    text.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(refresh, PREVIEW_DELAY);
    });

    importButton.addEventListener("click", async () => {
      clearTimeout(timer);
      importButton.disabled = true;
      importButton.textContent = "Importing…";
      try {
        result = await api.post(url, { text: text.value, dry_run: false });
        dialog.close("ok");
      } catch (failure) {
        error.textContent = `Couldn't import. ${failure.message}`;
        render();
      }
    });

    dialog.append(h("div", { class: "dialog-body" },
      h("p", { class: "lx-paste-help", id: helpId },
        "One word per line, written as ", h("code", {}, "word = meaning"),
        `. Each becomes a word with one sense. Spellings already in ${language.title} are skipped.`),
      text, counts, tableWrap, error,
      h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }), cancel, importButton)));
    dialog.addEventListener("close", () => {
      clearTimeout(timer);
      resolve(result);
    });
    document.body.append(dialog);
    dialog.showModal();
    text.focus();
  });
}
