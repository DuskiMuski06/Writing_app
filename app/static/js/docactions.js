// Actions every saved document (relation tree, timeline…) shares: create with a
// name, rename, duplicate, move to a folder, delete. Each kind passes its own
// wording; the requests all go to /api/worlds/{w}/documents.
import { api, urls } from "./api.js";
import { confirmDialog, formDialog } from "./dialogs.js";
import { announce } from "./dom.js";
import { moveToFolderMenu } from "./folders.js";
import { exportItem, printItem } from "./export.js";
import { openHistory } from "./history.js";
import { restoreFromTrash } from "./trash.js";
import { offerUndo } from "./undo.js";

export const docUrl = (ctx, id) => `${urls.world(ctx.store.worldId)}/documents/${encodeURIComponent(id)}`;

export const docTitle = (ctx, kind, id) => ctx.store.getDoc(kind, id)?.title || "this document";

// Ask for a name, create the document with `data`, and open it.
export async function createDoc(ctx, kind, { dialogTitle, suggested = "", placeholder = "", data = {}, open = {} }) {
  let doc = null;
  await formDialog({
    title: dialogTitle,
    submitLabel: "Save",
    fields: [{ name: "title", label: "Name", required: true, value: suggested, placeholder }],
    onSubmit: async ({ title }) => {
      doc = await api.post(`${urls.world(ctx.store.worldId)}/documents`, { kind, title, data });
    },
  });
  if (!doc) return null;
  await ctx.store.refreshDocuments();
  ctx.open(kind, doc.id, { focus: true, ...open });
  return doc;
}

export async function renameDoc(ctx, kind, id, noun) {
  await formDialog({
    title: `Rename ${noun}`,
    submitLabel: "Rename",
    fields: [{ name: "title", label: "Name", required: true, value: ctx.store.getDoc(kind, id)?.title || "" }],
    onSubmit: async ({ title }) => {
      ctx.store.setDocument(await api.patch(docUrl(ctx, id), { title }));
      announce(`Renamed to ${title.trim()}.`);
    },
  });
}

export async function duplicateDoc(ctx, kind, id, noun) {
  try {
    const copy = await api.post(`${docUrl(ctx, id)}/duplicate`);
    await ctx.store.refreshDocuments();
    ctx.open(kind, copy.id, { beside: true });
    announce(`Created ${copy.title}.`);
  } catch (error) {
    ctx.notify(`Couldn't duplicate the ${noun}. ${error.message}`);
  }
}

// `note` (optional, async): a sentence more, worked out when asked (a plan's written text).
export async function deleteDoc(ctx, kind, id, { noun, message, note = null }) {
  const extra = note ? await note().catch(() => "") : "";
  const sure = await confirmDialog({
    title: `Delete ${noun}?`,
    message: `Delete “${docTitle(ctx, kind, id)}”? ${message}${extra ? ` ${extra}` : ""} ${"It goes to the trash, where you can restore it for 60 days."}`,
    confirmLabel: `Delete ${noun}`,
  });
  if (!sure) return;
  const title = docTitle(ctx, kind, id);
  try {
    const result = await api.delete(docUrl(ctx, id));
    await ctx.store.refreshDocuments();  // closes its tabs here and, via sync, elsewhere
    announce(`Moved the ${noun} to the trash.`);
    offerUndo(ctx.notify, `Moved “${title}” to the trash.`, () => restoreFromTrash(ctx, result.trash)
      .catch((error) => ctx.notify(`Couldn't restore it. ${error.message}`)));
  } catch (error) {
    ctx.notify(`Couldn't delete the ${noun}. ${error.message}`);
  }
}

// The pane ⋯ menu (and sidebar Menu key) items for a saved document. A kind may
// bring its own duplicate (`duplicate`), a sentence more for its delete
// (`deleteNote`, async) and items of its own (`extra`, before the delete).
export function docMenuItems(kind, id, ctx, { noun, deleteMessage, duplicate = null, deleteNote = null, extra = [] }) {
  return [
    { label: "Rename…", icon: "file", hint: "F2", onSelect: () => renameDoc(ctx, kind, id, noun) },
    { label: `Duplicate ${noun}${duplicate ? "…" : ""}`, icon: "copy", onSelect: () => (duplicate ? duplicate() : duplicateDoc(ctx, kind, id, noun)) },
    { label: "Move to folder…", icon: "folder", onSelect: () => moveToFolderMenu(kind, id, ctx) },
    { label: "Version history…", icon: "restore", onSelect: () => openHistory(ctx, { kind: "document", id, title: docTitle(ctx, kind, id) }) },
    // B5: a plan exports and prints (as its outline), a timeline prints (as a list).
    ...(kind === "plan" ? [{ label: "Export as Markdown", icon: "download", onSelect: () => exportItem(ctx, kind, id, docTitle(ctx, kind, id)) }] : []),
    ...(kind === "plan" || kind === "timeline" ? [{ label: "Print…", icon: "file", onSelect: () => printItem(ctx, kind, id, docTitle(ctx, kind, id)) }] : []),
    ...extra,
    { separator: true },
    { label: `Delete ${noun}…`, icon: "trash", danger: true, onSelect: () => deleteDoc(ctx, kind, id, { noun, message: deleteMessage, note: deleteNote }) },
  ];
}
