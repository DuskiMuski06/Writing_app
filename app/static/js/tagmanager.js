// The tag manager (from the sidebar's filter menu): every tag with its card
// count, spellings that differ only by case or accents shown together, and
// Rename, Merge into, Delete and Tidy.
//
// Every action is one POST /tags/apply mapping exact spellings to a new one (or
// to nothing). The server changes the cards one by one under their locks and
// reports any it had to skip; asking again finishes the job. Undo puts back the
// tags of cards nobody has changed since. The dialog is modal, so its own status
// line (not a corner toast, which a modal makes unreachable) offers Undo.
import { api, urls } from "./api.js";
import { confirmDialog, dialogShell, formDialog } from "./dialogs.js";
import { announce, fold, h, icon, toneStyle, typeIcon, uid } from "./dom.js";
import { cleanTag, MAX_TAG, tagGroups, tagKey } from "./tags.js";
import { resolverFor } from "./tagrefs.js";

const cards = (n) => `${n} ${n === 1 ? "card" : "cards"}`;

export function openTagManager(ctx, { sidebar, opener } = {}) {
  const { store } = ctx;
  const dialog = dialogShell("Tags");
  dialog.classList.add("tag-manager");

  const findId = uid("tm-find-");
  const find = h("input", { id: findId, type: "search", class: "tm-find", autocomplete: "off", placeholder: "Find a tag…" });
  const summary = h("p", { class: "tm-summary" });
  const tidy = h("button", { type: "button", class: "button ghost small" }, icon("sparkle", "icon small"), "Tidy variants…");
  const list = h("ul", { class: "tm-list", role: "list", "aria-label": "Tags" });
  const statusText = h("span", {});
  const undoButton = h("button", { type: "button", class: "link-button", hidden: true }, "Undo");
  const status = h("p", { class: "tm-status", role: "status" }, statusText, " ", undoButton);
  dialog.append(h("div", { class: "dialog-body" },
    h("div", { class: "tm-tools" },
      h("label", { class: "visually-hidden", for: findId }, "Find a tag"), find, tidy),
    summary, list, status,
    h("p", { class: "tm-note" }, "Changes made here don't go to the trash: undo them here, straight after, with Undo, or later from each card's Version history.")));

  let groups = [];
  let busy = false;
  let lastUndo = null;

  // Cards (by summary) holding any of these exact spellings.
  const affected = (spellings) => {
    const wanted = new Set(spellings);
    return [...store.documents.values()].filter((doc) => doc.kind === "card" && (doc.tags || []).some((t) => wanted.has(t))).length;
  };

  function render() {
    groups = tagGroups(store);
    const needle = fold(find.value.trim());
    const shown = needle ? groups.filter((g) => g.spellings.some((s) => fold(s.tag).includes(needle))) : groups;
    const withVariants = groups.filter((g) => g.spellings.length > 1);
    const tagged = [...store.documents.values()].filter((doc) => doc.kind === "card" && doc.tags?.length).length;
    summary.textContent = groups.length
      ? `${groups.length} ${groups.length === 1 ? "tag" : "tags"} on ${cards(tagged)}.${withVariants.length ? ` ${withVariants.length} with spellings that differ only by case or accents.` : ""}`
      : "No card has a tag yet.";
    tidy.disabled = busy || !withVariants.length;

    // Keep focus on the same button of the same tag across re-renders.
    const focused = list.contains(document.activeElement) ? document.activeElement : null;
    const focusKey = focused?.closest(".tm-row")?.dataset.key;
    const focusAction = focused?.dataset.action;

    list.replaceChildren(...shown.map((group) => row(group)));
    if (!shown.length && groups.length) list.append(h("li", { class: "tm-empty" }, `No tag matches “${find.value.trim()}”.`));
    if (focusKey) {
      const again = list.querySelector(`.tm-row[data-key="${CSS.escape(focusKey)}"] [data-action="${focusAction}"]`);
      (again || find).focus();
    }
  }

  function row(group) {
    const variants = group.spellings.slice(1);
    const action = (name, label, run) => {
      const button = h("button", { type: "button", class: "button ghost small", dataset: { action: name },
        "aria-label": `${label} ${group.tag}` }, label);
      button.addEventListener("click", run);
      return button;
    };
    // The card this tag names (as other cards see it), beside the count.
    const named = resolverFor(store).resolve(group.tag).map((id) => store.getDoc("card", id)).filter(Boolean);
    let names = null;
    if (named.length === 1) {
      const type = store.cardType(named[0].type);
      names = h("span", { class: "tm-card" }, "names ",
        h("span", { class: "tone-icon", style: toneStyle(type), "aria-hidden": "true" }, typeIcon(type, "icon small")), named[0].title);
    } else if (named.length > 1) {
      names = h("span", { class: "tm-card" }, `names ${named.length} cards: ${named.map((d) => d.title).join(", ")}`);
    }
    return h("li", { class: "tm-row", dataset: { key: group.key } },
      h("div", { class: "tm-main" },
        h("span", { class: "tm-tag" }, `#${group.tag}`),
        h("span", { class: "tm-count" }, cards(group.count)),
        names,
        variants.length
          ? h("span", { class: "tm-variants" }, `Also spelled ${variants.map((s) => `${s.tag} (${s.count})`).join(", ")}`)
          : null),
      h("div", { class: "tm-actions" },
        action("rename", "Rename", () => rename(group)),
        action("merge", "Merge into", () => merge(group)),
        action("delete", "Delete", () => remove(group))));
  }

  // --- actions ---

  function checkName(value) {
    const tag = cleanTag(value);
    if (!tag) throw new Error("A tag needs a name.");
    if (tag.length > MAX_TAG) throw new Error(`A tag can be at most ${MAX_TAG} characters.`);
    return tag;
  }

  async function rename(group) {
    const values = await formDialog({
      title: `Rename #${group.tag}`,
      submitLabel: "Rename",
      fields: [{ name: "tag", label: "New name", value: group.tag, required: true }],
      onSubmit: (v) => { checkName(v.tag); },
    });
    if (!values) return;
    let target = checkName(values.tag);
    const other = groups.find((g) => g.key === tagKey(target) && g.key !== group.key);
    if (other) target = other.tag;  // the world already has it: merge, keeping its spelling
    const changes = changesFor(group, target);
    if (!Object.keys(changes).length) return;
    const n = affected(Object.keys(changes));
    await run(changes, other
      ? { title: "Merge tags?", confirmLabel: "Merge", done: `Merged #${group.tag} into #${other.tag}`,
          message: `#${other.tag} already exists, so #${group.tag} will merge into it on ${cards(n)}.` }
      : { title: "Rename tag?", confirmLabel: "Rename", done: `Renamed #${group.tag} to #${target}`,
          message: `Rename #${group.tag} to #${target} on ${cards(n)}?` }, target);
  }

  async function merge(group) {
    const others = groups.filter((g) => g.key !== group.key);
    if (!others.length) {
      setStatus("There's no other tag to merge into.");
      return;
    }
    const selectId = uid("tm-into-");
    const select = h("select", { id: selectId, name: "into", class: "tm-select" },
      others.map((g) => h("option", { value: g.key }, `#${g.tag} (${cards(g.count)})`)));
    const pending = formDialog({
      title: `Merge #${group.tag} into…`,
      submitLabel: "Continue",
      fields: [{ control: h("div", { class: "form-field" }, h("label", { for: selectId }, "Merge into"), select) }],
    });
    select.focus();
    const values = await pending;
    if (!values) return;
    const into = others.find((g) => g.key === values.into);
    if (!into) return;
    const changes = changesFor(group, into.tag);
    const n = affected(Object.keys(changes));
    await run(changes, {
      title: "Merge tags?", confirmLabel: "Merge", done: `Merged #${group.tag} into #${into.tag}`,
      message: `Merge #${group.tag} into #${into.tag} on ${cards(n)}? Cards that have both keep one.`,
    }, into.tag);
  }

  async function remove(group) {
    const changes = Object.fromEntries(group.spellings.map((s) => [s.tag, null]));
    const n = affected(Object.keys(changes));
    await run(changes, {
      title: "Delete tag?", confirmLabel: "Delete tag", danger: true, done: `Deleted #${group.tag}`,
      message: `Remove #${group.tag} from ${cards(n)}? The cards themselves stay.`,
    });
  }

  async function tidyAll() {
    const messy = groups.filter((g) => g.spellings.length > 1);
    const changes = {};
    for (const group of messy) Object.assign(changes, changesFor(group, group.tag));
    const n = affected(Object.keys(changes));
    const examples = Object.entries(changes).slice(0, 6).map(([from, to]) => `${from} → ${to}`).join(", ");
    await run(changes, {
      title: "Tidy tags?", confirmLabel: "Tidy",
      done: `Tidied ${messy.length} ${messy.length === 1 ? "tag" : "tags"}`,
      message: `Give ${messy.length} ${messy.length === 1 ? "tag" : "tags"} their most-used spelling on ${cards(n)}: ${examples}${Object.keys(changes).length > 6 ? ", …" : ""}.`,
    });
  }

  // Every spelling of a group that isn't already `target`, mapped to it.
  function changesFor(group, target) {
    return Object.fromEntries(group.spellings.filter((s) => s.tag !== target).map((s) => [s.tag, target]));
  }

  async function run(changes, { title, message, confirmLabel, danger = false, done }) {
    if (busy) return;
    const sure = await confirmDialog({ title, message, confirmLabel, danger });
    if (!sure) return;
    setBusy(true);
    let result;
    try {
      result = await api.post(`${urls.world(store.worldId)}/tags/apply`, { changes });
    } catch (error) {
      setBusy(false);
      setStatus(`Couldn't change the tags. ${error.message}`);
      return;
    }
    store.setCards(result.changed, "server");
    sidebar?.followTagChanges(changes);
    setBusy(false);
    report(result, `${done} on ${cards(result.changed.length)}.`, result.undo.length ? result.undo : null);
  }

  async function undo() {
    if (!lastUndo || busy) return;
    const entries = lastUndo;
    lastUndo = null;
    setBusy(true);
    try {
      const result = await api.post(`${urls.world(store.worldId)}/tags/undo`, { undo: entries });
      store.setCards(result.changed, "server");
      setBusy(false);
      report(result, `Undone on ${cards(result.changed.length)}.`, null, "changed since and kept their tags");
    } catch (error) {
      setBusy(false);
      setStatus(`Couldn't undo. ${error.message}`);
    }
    find.focus();
  }

  function report(result, text, undoEntries, skippedWhy = "couldn't be changed") {
    let message = text;
    if (result.skipped.length) {
      const names = result.skipped.slice(0, 3).map((s) => s.title).join(", ");
      message += ` ${cards(result.skipped.length)} ${skippedWhy}: ${names}${result.skipped.length > 3 ? ", …" : ""}.`;
      if (skippedWhy === "couldn't be changed") message += " Do the same again to finish them.";
    }
    lastUndo = undoEntries;
    setStatus(message, Boolean(undoEntries));
  }

  function setStatus(text, canUndo = false) {
    statusText.textContent = text;
    undoButton.hidden = !canUndo;
  }

  function setBusy(value) {
    busy = value;
    dialog.setAttribute("aria-busy", String(value));
    render();
  }

  find.addEventListener("input", render);
  tidy.addEventListener("click", tidyAll);
  undoButton.addEventListener("click", undo);
  const onDocuments = () => render();
  store.addEventListener("documents", onDocuments);
  dialog.addEventListener("close", () => {
    store.removeEventListener("documents", onDocuments);
    opener?.focus();
  });

  render();
  document.body.append(dialog);
  dialog.showModal();
  find.focus();
  announce(summary.textContent);
}
