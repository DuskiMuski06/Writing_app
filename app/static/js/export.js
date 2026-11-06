// Export (B5; app/export.py): worlds as Markdown in a zip (the world menu and the
// Data dialog), one card, plan or language as Markdown, and printing a card, a
// plan (its outline), a timeline (as a list) or a dictionary through the
// browser's print dialog. Unsaved typing is saved first, so what's exported or
// printed is what's on screen. Nothing here changes the data.
import { urls } from "./api.js";
import { announce, h, icon, uid } from "./dom.js";
import { dialogShell } from "./dialogs.js";

function fileName(response, fallback) {
  const header = response.headers.get("Content-Disposition") || "";
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (encoded) {
    try {
      return decodeURIComponent(encoded[1]);
    } catch {
      // Fall back to the plain name.
    }
  }
  return /filename="([^"]+)"/i.exec(header)?.[1] || fallback;
}

// Fetch a file and hand it to the browser to save. Resolves with its name and
// how many things the server couldn't include.
export async function download(url, fallback) {
  const response = await fetch(url);
  if (!response.ok) {
    let detail = "";
    try {
      detail = (await response.json()).detail;
    } catch {
      // Not JSON: the status says enough.
    }
    throw new Error(typeof detail === "string" && detail ? detail : `The server answered ${response.status}.`);
  }
  const blob = await response.blob();
  const name = fileName(response, fallback);
  const link = h("a", { href: URL.createObjectURL(blob), download: name, hidden: true });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  return { name, problems: Number(response.headers.get("X-Export-Problems") || 0) };
}

export async function exportItem(ctx, kind, id, title) {
  await ctx.store.flushAll().catch(() => {});
  try {
    const { name } = await download(`${urls.world(ctx.store.worldId)}/export/${kind}/${encodeURIComponent(id)}`, `${title}.md`);
    announce(`Exported ${title} as ${name}.`);
    ctx.notify(`Exported “${title}” as ${name}.`, { icon: "check" });
  } catch (failure) {
    ctx.notify(`Couldn't export “${title}”. ${failure.message}`);
  }
}

// The printable page (light, ink on white: print.css) in a hidden frame, then the
// browser's print dialog for it.
export function printItem(ctx, kind, id, title) {
  return printPage(ctx, `/worlds/${encodeURIComponent(ctx.store.worldId)}/print/${kind}/${encodeURIComponent(id)}`, title);
}

// Any printable page (a plan's compiled manuscript too, M5).
export async function printPage(ctx, src, title) {
  await ctx.store.flushAll().catch(() => {});
  document.querySelector("iframe.print-frame")?.remove();
  const frame = h("iframe", {
    class: "print-frame", title: `Printing ${title}`, "aria-hidden": "true", tabindex: "-1", src,
  });
  frame.addEventListener("load", async () => {
    try {
      if (!frame.contentDocument?.querySelector(".pr-page")) throw new Error("The page to print couldn't be made.");
      // A manuscript with script spans draws them on the page first (printscripts.js). Most pages have none and don't wait.
      const drawing = frame.contentWindow.prScriptsReady;
      if (drawing) {
        const drawn = await Promise.race([drawing, new Promise((done) => { setTimeout(() => done(false), 3000); })]);
        if (!drawn) ctx.notify("Some text written in a script will print in Latin letters.");
      }
      frame.contentWindow.addEventListener("afterprint", () => setTimeout(() => frame.remove(), 0));
      frame.contentWindow.focus();
      frame.contentWindow.print();
    } catch (failure) {
      frame.remove();
      ctx.notify(`Couldn't print “${title}”. ${failure.message}`);
    }
  }, { once: true });
  document.body.append(frame);
  announce(`Opening the print dialog for ${title}.`);
}

// "Export as Markdown…": which worlds, and whether cards hidden from readers go too.
export function openExportDialog(ctx) {
  const { store } = ctx;
  const intro = uid("ex-");
  const dialog = dialogShell("Export as Markdown", intro);
  dialog.classList.add("bk-dialog", "ex-dialog");
  const live = h("p", { class: "visually-hidden", role: "status", "aria-live": "polite" });
  const say = (text) => {
    live.textContent = "";
    setTimeout(() => { live.textContent = text; }, 30);
  };
  const worlds = [...(store.worlds || [])];
  const boxes = worlds.map((world) => {
    const id = uid("ex-w-");
    const box = h("input", { type: "checkbox", id, value: world.id });
    box.checked = world.id === store.worldId || worlds.length === 1;
    return h("li", {}, box, h("label", { for: id }, world.name));
  });
  const hiddenId = uid("ex-h-");
  const hidden = h("input", { type: "checkbox", id: hiddenId });
  hidden.checked = true;
  const hiddenNote = h("p", { class: "bk-note", id: uid("ex-hn-") });
  hidden.setAttribute("aria-describedby", hiddenNote.id);
  const showNote = () => {
    hiddenNote.textContent = hidden.checked
      ? "They're marked as hidden in the files."
      : "They're left out, and so is every reference to them: links, properties, scenes and timeline entries. Text you wrote that names them is kept as written.";
  };
  hidden.addEventListener("change", showNote);
  showNote();
  const go = h("button", { type: "button", class: "button primary" }, icon("download", "icon small"), "Export (.zip)");
  const cancel = h("button", { type: "button", class: "button ghost" }, "Cancel");
  cancel.addEventListener("click", () => dialog.close(""));
  const status = h("p", { class: "bk-status", "aria-hidden": "true" });
  dialog.append(h("div", { class: "dialog-body bk-body" },
    h("p", { id: intro, class: "dialog-message" },
      "A zip with a folder for each world: a file for each card, plan, timeline and dictionary, linked to one another and "
      + "organised by your folders, the cards' pictures, a reference file (calendar, card types) and a README listing everything. "
      + "Nothing in the app changes. Version history and the trash aren't included."),
    h("fieldset", { class: "ex-worlds" }, h("legend", {}, "Worlds"), h("ul", { class: "bk-worlds" }, boxes)),
    h("div", { class: "ex-option" }, hidden, h("label", { for: hiddenId }, "Include cards hidden from readers")),
    hiddenNote, status,
    h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }), cancel, go), live));

  go.addEventListener("click", async () => {
    const chosen = boxes.map((li) => li.querySelector("input")).filter((box) => box.checked).map((box) => box.value);
    if (!chosen.length) {
      status.textContent = "Choose at least one world.";
      say(status.textContent);
      return;
    }
    go.disabled = true;
    status.textContent = "Preparing the export…";
    say(status.textContent);
    try {
      await store.flushAll().catch(() => {});
      const query = new URLSearchParams([...chosen.map((id) => ["world", id]), ["hidden", hidden.checked ? "true" : "false"]]);
      const { name, problems } = await download(`/api/export/markdown?${query}`, "Markdown export.zip");
      status.textContent = `Exported ${name}.${problems ? ` ${problems === 1 ? "One thing" : `${problems} things`} couldn't be included; README.md in the zip names ${problems === 1 ? "it" : "them"}.` : ""}`;
    } catch (failure) {
      status.textContent = `Couldn't export. ${failure.message}`;
    }
    say(status.textContent);
    go.disabled = false;
  });

  document.body.append(dialog);
  dialog.showModal();
  go.focus();
}
