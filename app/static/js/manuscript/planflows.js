// A story plan's manuscript in the plan's own actions (manuscript, M5):
// duplicating a plan asks whether its written text goes too; deleting one says
// how much text goes to the trash with it; and "Compile manuscript…" puts the
// chapters' text together, in the plan's order, as one Markdown file or one
// printable page (app/compile.py). Nothing here changes the text.
import { api, urls } from "../api.js";
import { dialogShell, formDialog } from "../dialogs.js";
import { announce, h, icon, uid } from "../dom.js";
import { download, printPage } from "../export.js";

const plural = (n, one, many = `${one}s`) => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const planUrl = (ctx, id) => `${urls.world(ctx.store.worldId)}/documents/${encodeURIComponent(id)}`;

// { chapters: n with text, words } of a plan's manuscript, or null if unreachable.
export async function writtenSummary(ctx, planId) {
  try {
    const answer = await api.get(`${planUrl(ctx, planId)}/manuscript`);
    const rows = Object.values(answer.chapters || {}).filter((row) => row.words > 0 || row.characters > 0);
    return { chapters: rows.length, words: rows.reduce((sum, row) => sum + (row.words || 0), 0) };
  } catch {
    return null;
  }
}

// The sentence a plan's delete confirmation adds about its text.
export async function planDeleteNote(ctx, planId) {
  const written = await writtenSummary(ctx, planId);
  if (!written?.chapters) return "";
  return `Its written text (${plural(written.words, "word")} in ${plural(written.chapters, "chapter")}) goes to the trash with it, and comes back with it.`;
}

// Duplicate a plan; when it has written text, ask whether the copy gets it too
// (the plan only, by default: two copies of the same prose would drift apart).
export async function duplicatePlan(ctx, id) {
  const written = await writtenSummary(ctx, id);
  let copyText = false;
  if (written?.chapters) {
    const name = uid("dup-");
    const radio = (value, label, checked) => {
      const input = h("input", { type: "radio", name: "copy", value, id: `${name}-${value}` });
      input.checked = checked;
      return h("div", { class: "ex-option" }, input, h("label", { for: input.id }, label));
    };
    const control = h("fieldset", { class: "ex-worlds" }, h("legend", {}, "The copy"),
      radio("plan", "The plan only: chapters, scenes and notes", true),
      radio("text", `The plan and its written text (${plural(written.words, "word")} in ${plural(written.chapters, "chapter")})`, false));
    const answer = await formDialog({ title: "Duplicate story plan", submitLabel: "Duplicate", fields: [{ control }] });
    if (!answer) return;
    copyText = answer.copy === "text";
  }
  try {
    const copy = await api.post(`${planUrl(ctx, id)}/duplicate${copyText ? "?copy_text=true" : ""}`);
    await ctx.store.refreshDocuments();
    ctx.open("plan", copy.id, { beside: true });
    announce(`Created ${copy.title}${copyText ? ", with its written text" : ""}.`);
  } catch (error) {
    ctx.notify(`Couldn't duplicate the story plan. ${error.message}`);
  }
}

// "Compile manuscript…": options, then Export (.md) or Print.
export async function openCompileDialog(ctx, planId) {
  const { store } = ctx;
  const title = store.getDoc("plan", planId)?.title || "this plan";
  const base = `${urls.world(store.worldId)}/export/manuscript/${encodeURIComponent(planId)}`;
  const intro = uid("cp-");
  const dialog = dialogShell("Compile manuscript", intro);
  dialog.classList.add("bk-dialog", "ex-dialog");
  const live = h("p", { class: "visually-hidden", role: "status", "aria-live": "polite" });
  const say = (text) => {
    live.textContent = "";
    setTimeout(() => { live.textContent = text; }, 30);
  };
  const message = h("p", { id: intro, class: "dialog-message" }, `${title}: counting the written chapters…`);
  const field = (input, label, note) => {
    input.id = uid("cp-o-");
    return h("div", { class: "ex-option" }, input, h("label", { for: input.id }, label), note || null);
  };
  const titles = h("input", { type: "checkbox" });
  titles.checked = true;
  const empty = h("input", { type: "checkbox" });
  const ornament = h("input", { type: "checkbox" });
  ornament.checked = true;
  const ornamentRow = h("div", { hidden: true });
  const markerId = uid("cp-m-");
  const marker = h("input", { type: "text", id: markerId, class: "link-input", value: "* * *", maxlength: 20, autocomplete: "off", spellcheck: "false" });
  const exportButton = h("button", { type: "button", class: "button primary" }, icon("download", "icon small"), "Export (.md)");
  const printButton = h("button", { type: "button", class: "button ghost" }, icon("file", "icon small"), "Print…");
  const cancel = h("button", { type: "button", class: "button ghost" }, "Cancel");
  cancel.addEventListener("click", () => dialog.close(""));
  const status = h("p", { class: "bk-status", "aria-hidden": "true" });
  dialog.append(h("div", { class: "dialog-body bk-body" },
    message,
    field(titles, "Chapter titles"),
    h("div", { class: "form-field" }, h("label", { for: markerId }, "Scene break (a line of --- or *** is written as)"), marker),
    ornamentRow,
    field(empty, "Include chapters with no text (their titles only)"),
    h("p", { class: "bk-note" }, "Links are written as their words. The printed page starts each chapter on a new page. Nothing in the app changes."),
    status,
    h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }), cancel, printButton, exportButton), live));

  const query = () => new URLSearchParams({ titles: String(titles.checked), scene_break: marker.value.trim() || "* * *", empty: String(empty.checked), ornament: String(ornament.checked) });
  exportButton.addEventListener("click", async () => {
    exportButton.disabled = true;
    status.textContent = "Compiling…";
    say(status.textContent);
    try {
      await store.flushAll().catch(() => {});
      const { name } = await download(`${base}?${query()}`, `${title} manuscript.md`);
      status.textContent = `Exported ${name}.`;
    } catch (failure) {
      status.textContent = `Couldn't compile it. ${failure.message}`;
    }
    say(status.textContent);
    exportButton.disabled = false;
  });
  printButton.addEventListener("click", () => {
    dialog.close("");
    printPage(ctx, `/worlds/${encodeURIComponent(store.worldId)}/print/manuscript/${encodeURIComponent(planId)}?${query()}`, `${title}: manuscript`);
  });

  document.body.append(dialog);
  dialog.showModal();
  exportButton.focus();
  try {
    const counted = await api.get(`${base}/summary`);
    message.textContent = counted.chapters
      ? `${title}: ${plural(counted.chapters, "chapter")} of ${counted.total} ${counted.chapters === 1 ? "has" : "have"} written text `
        + `(${plural(counted.words, "word")}), put together in the plan's order.`
      : `${title}: no chapter has written text yet.`;
    exportButton.disabled = !counted.chapters;  // nothing written: nothing to put together
    if (counted.ornament?.set) {
      ornamentRow.hidden = false;
      ornamentRow.replaceChildren(counted.ornament.found
        ? field(ornament, "Print the scene-break ornament", h("p", { class: "bk-note" }, "An exported .md file is one file with no pictures, so it uses the text marker above."))
        : h("p", { class: "bk-note" }, "This plan's scene-break ornament isn't there any more (its picture or card was removed), so the text marker above is used."));
    }
  } catch (failure) {
    message.textContent = `${title}: couldn't count the written chapters. ${failure.message}`;
  }
}
