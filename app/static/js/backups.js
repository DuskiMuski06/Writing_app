// "Data and backups…": backups of every world (app/storage/backups.py). Back up
// now (with a label), the list (date, kind, label, size, worlds and counts,
// status) with Download, Verify, Restore…, Browse… and Delete (manual backups
// only), Restore from a file…, the automatic schedule's state, and the second
// location. Restoring and recovering are in restore.js. A modal hides the page's
// live region, so the dialog has its own.
import { api } from "./api.js";
import { h, icon, uid } from "./dom.js";
import { confirmDialog, dialogShell } from "./dialogs.js";
import { openExportDialog } from "./export.js";
import { browseDialog, pickUpload, restoreDialog } from "./restore.js";

const KIND_LABELS = {
  automatic: "Automatic", manual: "Manual", "pre-restore": "Before a restore", "pre-migration": "Before a migration",
};
const POLL_MS = 400;

const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
const when = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "");

function size(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(0)} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
}

// ctx: { store, open(kind, id) } from app.js.
export function openDataDialog(ctx) {
  const intro = uid("bk-");
  const dialog = dialogShell("Data and backups", intro);
  dialog.classList.add("bk-dialog");
  const live = h("p", { class: "visually-hidden", role: "status", "aria-live": "polite" });
  const say = (text) => {
    live.textContent = "";
    setTimeout(() => { live.textContent = text; }, 30);
  };

  // Back up now.
  const labelId = uid("bk-");
  const label = h("input", { id: labelId, type: "text", maxlength: 80, autocomplete: "off", placeholder: "Optional, e.g. before a big edit" });
  const now = h("button", { type: "button", class: "button primary" }, icon("archive", "icon small"), "Back up now");
  const progressBar = h("div", { class: "bk-progress-bar" });
  const progress = h("div", { class: "bk-progress", role: "progressbar", "aria-label": "Backing up", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": "0", hidden: true }, progressBar);
  const status = h("p", { class: "bk-status", "aria-hidden": "true" });
  const fromFile = h("button", { type: "button", class: "button ghost" }, icon("upload", "icon small"), "Restore from a file…");
  fromFile.addEventListener("click", () => pickUpload(ctx, {
    onDone: () => refresh(),
    onError: (message) => {
      status.textContent = message;
      say(message);
    },
  }));
  const exportButton = h("button", { type: "button", class: "button ghost" }, icon("download", "icon small"), "Export as Markdown…");
  exportButton.addEventListener("click", () => openExportDialog(ctx));
  const automatic = h("div", { class: "bk-auto" });
  const location = h("div", { class: "bk-location" });
  const list = h("div", { class: "bk-list" });
  const folder = h("p", { class: "bk-folder" });

  dialog.append(h("div", { class: "dialog-body bk-body" },
    h("p", { id: intro, class: "dialog-message" },
      "Each backup is one file holding every world. It's checked after it's made, and you can check it again any time."),
    h("section", { class: "bk-section", "aria-labelledby": `${labelId}-h` },
      h("h3", { id: `${labelId}-h` }, "Back up now"),
      h("div", { class: "bk-now" },
        h("div", { class: "form-field" }, h("label", { for: labelId }, "Label"), label),
        now, fromFile),
      progress, status),
    h("section", { class: "bk-section" }, h("h3", {}, "Automatic backups"), automatic),
    h("section", { class: "bk-section" }, h("h3", {}, "A second copy"), location),
    h("section", { class: "bk-section" }, h("h3", {}, "Export"),
      h("p", { class: "bk-note" }, "Your worlds as Markdown files, to read or keep elsewhere. A backup is what restores; an export doesn't."),
      h("div", { class: "bk-actions" }, exportButton)),
    h("section", { class: "bk-section" }, list),
    folder, live));

  let state = null;
  let following = null;

  async function refresh() {
    state = await api.get("/api/backups");
    renderAutomatic();
    renderLocation();
    renderList();
    folder.textContent = `Backups are kept in ${state.folder}.`;
    const running = state.jobs.find((job) => job.kind === "manual") || state.jobs[0];
    if (running && !following) follow(running.id);
  }

  function renderAutomatic() {
    const a = state.automatic;
    const lines = [];
    lines.push(h("p", {}, a.latest
      ? `Last automatic backup: ${when(a.latest)}.`
      : "No automatic backup yet."));
    lines.push(h("p", { class: "bk-note" }, a.enabled
      ? `Made when the app starts and every ${a.every_hours} hours while it runs, if anything changed. All from the last 3 days are kept, then one a day for 30 days, then one a week for 6 months.`
      : "Automatic backups are off while this server runs (WORLDBUILDER_AUTOBACKUP=0)."));
    if (a.skipped) lines.push(h("p", { class: "bk-note" }, `Last check ${when(a.checked)}: ${a.skipped}`));
    if (a.failure) lines.push(h("p", { class: "bk-warning", role: "alert" }, icon("alert", "icon small"), a.failure));
    // Version history (B4): a capture that failed never stopped a save, but is said here.
    const kept = state.history;
    if (kept?.count) {
      const last = kept.last;
      lines.push(h("p", { class: "bk-warning bk-history-warning", role: "alert" }, icon("alert", "icon small"),
        `${kept.count === 1 ? "An earlier version" : `${kept.count} earlier versions`} couldn't be kept in version history since the app started`
        + (last ? ` (the last: a ${last.kind} in ${last.world}, ${when(last.when)}: ${last.error})` : "")
        + ". Your saves went ahead as usual."));
    }
    automatic.replaceChildren(...lines);
  }

  function renderLocation(editing = false, error = "") {
    const current = state.second_location;
    if (!editing) {
      const change = h("button", { type: "button", class: "button ghost small" }, current.path ? "Change…" : "Choose a folder…");
      change.addEventListener("click", () => renderLocation(true));
      location.replaceChildren(...[
        h("p", {}, current.path
          ? ["Each new backup is also copied to ", h("span", { class: "bk-path" }, current.path), "."]
          : "Optional: a folder outside OneDrive where each new backup is also copied. Nothing there is ever deleted by the app."),
        current.problem ? h("p", { class: "bk-warning" }, icon("alert", "icon small"), `That folder can't be used now: ${current.problem}`) : null,
        h("div", { class: "bk-actions" }, change),
      ].filter(Boolean));
      return;
    }
    const id = uid("bk-");
    const input = h("input", { id, type: "text", autocomplete: "off", spellcheck: "false", placeholder: "For example D:\\Backups\\Worldbuilder" });
    input.value = current.path;
    const problem = h("p", { class: "form-error", id: `${id}-e`, role: "alert" }, error);
    if (error) input.setAttribute("aria-describedby", `${id}-e`);
    const save = h("button", { type: "button", class: "button primary small" }, "Save");
    const clear = h("button", { type: "button", class: "button ghost small" }, "Stop copying");
    const cancel = h("button", { type: "button", class: "button ghost small" }, "Cancel");
    const send = async (value) => {
      try {
        const answer = await api.put("/api/backups/settings", { second_location: value });
        state.second_location = answer.second_location;
        renderLocation();
        location.querySelector("button")?.focus();
        say(value ? `New backups will also be copied to ${value}.` : "New backups are no longer copied anywhere else.");
      } catch (failure) {
        renderLocation(true, failure.message);
        location.querySelector("input")?.focus();
      }
    };
    save.addEventListener("click", () => send(input.value));
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        send(input.value);
      }
    });
    clear.addEventListener("click", () => send(""));
    cancel.addEventListener("click", () => {
      renderLocation();
      location.querySelector("button")?.focus();
    });
    location.replaceChildren(
      h("div", { class: "form-field" }, h("label", { for: id }, "Folder for a second copy"), input),
      problem,
      h("div", { class: "bk-actions" }, save, current.path ? clear : null, cancel),
    );
    input.focus();
  }

  function statusCell(record) {
    const bits = [];
    const mark = (name, text, warn = false) => h("span", { class: `bk-badge${warn ? " is-warning" : ""}` }, icon(name, "icon small"), text);
    if (record.status === "verified") bits.push(mark("check", "Verified"));
    else if (record.status === "taken during edits") bits.push(mark("alert", "Taken during edits", true));
    else if (record.status === "incomplete") bits.push(mark("alert", `Incomplete: ${plural(record.missing.length, "file")} couldn't be read`, true));
    else if (record.status === "folder copy") bits.push(mark("folder", "Folder copy, read-only"));
    else bits.push(mark("alert", "Damaged: not a readable backup", true));
    if (record.status === "taken during edits") {
      const changed = record.worlds.filter((w) => w.consistent === false).map((w) => w.name);
      bits.push(h("span", { class: "bk-note" }, `Edits kept arriving in ${changed.join(", ")} while it was copied; each file in it is whole.`));
    }
    if (record.missing.length) {
      bits.push(h("details", { class: "bk-missing" }, h("summary", {}, "Which files"),
        h("ul", {}, record.missing.map((m) => h("li", {}, h("span", { class: "bk-path" }, m.path), `: ${m.error}`)))));
    }
    if (record.verify) {
      bits.push(record.verify.ok
        ? h("span", { class: "bk-note" }, `Checked ${when(record.verify.checked)}: every file matches.`)
        : h("details", { class: "bk-missing", open: true }, h("summary", {}, icon("alert", "icon small"), `Checked ${when(record.verify.checked)}: damaged`),
          h("ul", {}, record.verify.problems.slice(0, 20).map((p) => h("li", {}, p)))));
    }
    if (record.copy_warning) bits.push(h("span", { class: "bk-warning" }, icon("alert", "icon small"), record.copy_warning));
    return bits;
  }

  function renderList() {
    const rows = state.backups.map((record) => {
      const actions = [];
      if (!record.folder) {
        actions.push(h("a", { class: "button ghost small", href: `/api/backups/${encodeURIComponent(record.name)}/download`, download: record.name,
          "aria-label": `Download the backup from ${when(record.created)}` }, icon("download", "icon small"), "Download"));
        const check = h("button", { type: "button", class: "button ghost small", "aria-label": `Verify the backup from ${when(record.created)}` },
          icon("check", "icon small"), "Verify");
        check.addEventListener("click", () => verify(record, check));
        actions.push(check);
      }
      if (record.status !== "damaged") {
        const back = h("button", { type: "button", class: "button ghost small", "aria-label": `Restore from the backup from ${when(record.created)}` },
          icon("retry", "icon small"), "Restore…");
        back.addEventListener("click", () => restoreDialog(record.name, ctx, { onDone: () => refresh() })
          .catch((failure) => say(`Couldn't open it. ${failure.message}`)));
        const browse = h("button", { type: "button", class: "button ghost small", "aria-label": `Browse the backup from ${when(record.created)} to recover items` },
          icon("search", "icon small"), "Browse…");
        browse.addEventListener("click", () => browseDialog(record, ctx).catch((failure) => say(`Couldn't open it. ${failure.message}`)));
        actions.push(back, browse);
      }
      if (record.deletable) {
        const del = h("button", { type: "button", class: "button ghost small", "aria-label": `Delete the manual backup from ${when(record.created)}` },
          icon("trash", "icon small"), "Delete");
        del.addEventListener("click", () => remove(record));
        actions.push(del);
      }
      const worlds = record.worlds.map((w) => h("li", {}, h("strong", {}, w.name), `: ${plural(w.cards, "card")}, ${plural(w.documents, "document")}, ${plural(w.words, "word")}${w.maps ? `, ${plural(w.maps, "map")}` : ""}`));
      return h("tr", { dataset: { name: record.name } },
        h("th", { scope: "row" }, when(record.created)),
        h("td", {}, KIND_LABELS[record.kind] || record.kind),
        h("td", {}, record.label || h("span", { class: "bk-none" }, "—")),
        h("td", { class: "bk-size" }, size(record.size)),
        h("td", {}, worlds.length ? h("ul", { class: "bk-worlds" }, worlds) : "No worlds"),
        h("td", { class: "bk-state" }, statusCell(record)),
        h("td", { class: "bk-row-actions" }, actions));
    });
    list.replaceChildren(state.backups.length
      ? h("table", { class: "bk-table" },
        h("caption", {}, `Backups (${state.backups.length})`),
        h("thead", {}, h("tr", {}, ["Made", "Kind", "Label", "Size", "Worlds", "Status", "Actions"].map((t) => h("th", { scope: "col" }, t)))),
        h("tbody", {}, rows))
      : h("p", { class: "bk-note" }, "No backups yet."));
  }

  async function verify(record, button) {
    button.disabled = true;
    say(`Checking the backup from ${when(record.created)}…`);
    try {
      const result = await api.post(`/api/backups/${encodeURIComponent(record.name)}/verify`);
      say(result.ok ? "Every file in it matches." : `It's damaged: ${plural(result.problems.length, "problem")}. ${result.problems[0]}`);
    } catch (failure) {
      say(`Couldn't check it. ${failure.message}`);
    }
    await refresh();
    dialog.querySelector(`tr[data-name="${CSS.escape(record.name)}"] button`)?.focus();
  }

  async function remove(record) {
    const ok = await confirmDialog({
      title: "Delete a manual backup",
      message: `Delete the manual backup from ${when(record.created)}${record.label ? ` (“${record.label}”)` : ""}? Its file is removed for good. Your worlds aren't touched.`,
    });
    if (!ok) return;
    try {
      await api.delete(`/api/backups/${encodeURIComponent(record.name)}`);
      say("The backup was deleted.");
    } catch (failure) {
      say(`Couldn't delete it. ${failure.message}`);
    }
    await refresh();
    now.focus();
  }

  function showProgress(job) {
    const share = job.total ? Math.min(100, Math.floor((job.done / job.total) * 100)) : 0;
    progress.hidden = false;
    progressBar.style.width = `${share}%`;
    progress.setAttribute("aria-valuenow", String(share));
    status.textContent = job.state === "queued" ? "Waiting for the backup that's running…"
      : `Backing up… ${job.done.toLocaleString()} of ${job.total.toLocaleString()} files`;
  }

  async function follow(jobId) {
    following = jobId;
    now.disabled = true;
    try {
      for (;;) {
        const job = await api.get(`/api/backups/jobs/${jobId}`);
        if (job.state === "queued" || job.state === "running") {
          showProgress(job);
          await new Promise((resolve) => setTimeout(resolve, POLL_MS));
          if (!dialog.isConnected) return;
          continue;
        }
        progress.hidden = true;
        if (job.state === "done") {
          const r = job.record;
          const text = r.status === "verified" ? `Backup made and verified: ${when(r.created)}.`
            : r.status === "incomplete" ? `Backup made, but incomplete: ${plural(r.missing.length, "file")} couldn't be read. They're listed with it.`
              : `Backup made and verified, but taken during edits: ${r.worlds.filter((w) => w.consistent === false).map((w) => w.name).join(", ")} kept changing while it was copied.`;
          status.textContent = r.copy_warning ? `${text} ${r.copy_warning}` : text;
          say(status.textContent);
          label.value = "";
        } else {
          status.textContent = job.error;
          say(job.error);
        }
        break;
      }
    } catch (failure) {
      status.textContent = `Couldn't follow the backup. ${failure.message}`;
      say(status.textContent);
    } finally {
      following = null;
      now.disabled = false;
    }
    await refresh();
  }

  now.addEventListener("click", async () => {
    now.disabled = true;
    try {
      const answer = await api.post("/api/backups", { label: label.value });
      if (answer.joined) say("A backup is already on its way; this joins it.");
      else say("Backing up every world…");
      follow(answer.job.id);
    } catch (failure) {
      now.disabled = false;
      status.textContent = failure.message;
      say(failure.message);
    }
  });
  label.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      now.click();
    }
  });

  document.body.append(dialog);
  dialog.showModal();
  now.focus();
  refresh().catch((failure) => {
    list.replaceChildren(h("p", { class: "bk-warning", role: "alert" }, icon("alert", "icon small"), `Couldn't read the backups. ${failure.message}`));
  });
}
