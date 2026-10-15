// "Move to folder…" for any document: a menu of the world's folders, plus a new
// one. Opened from a pane's ⋯ menu (anchored to its ⋯ button) or from a sidebar
// item's actions (anchored to the item, passed as ctx.anchor).
import { api, urls } from "./api.js";
import { formDialog } from "./dialogs.js";
import { announce } from "./dom.js";
import { openMenu } from "./menu.js";
import { offerUndo } from "./undo.js";

// After a move to a folder: Undo puts it back where it was.
export function undoMove(notify, store, kind, id, previous, text) {
  offerUndo(notify, text, () => store.moveDoc(kind, id, previous)
    .then(() => announce(previous ? "Moved back to its folder." : "Moved back out of the folder."))
    .catch((error) => notify(`Couldn't move it back. ${error.message}`)));
}

export function moveToFolderMenu(kind, id, ctx) {
  const { store } = ctx;
  const anchor = ctx.anchor || ctx.pane?.moreButton;
  if (!anchor) return;
  const current = store.getDoc(kind, id)?.folder_id || "";
  const move = (folderId) => store.moveDoc(kind, id, folderId)
    .then(() => {
      const text = folderId ? `Moved to ${store.world.folders.find((f) => f.id === folderId)?.name}.` : "Moved out of the folder.";
      announce(text);
      if (folderId !== current) undoMove(ctx.notify, store, kind, id, current, text);
    })
    .catch((error) => ctx.notify(`Couldn't move it. ${error.message}`));
  openMenu(anchor, [
    { heading: "Move to folder" },
    { label: "No folder", checked: current === "", onSelect: () => move("") },
    ...store.folders().map((folder) => ({ label: folder.name, checked: current === folder.id, onSelect: () => move(folder.id) })),
    { separator: true },
    {
      label: "New folder…", icon: "folder-plus",
      onSelect: () => formDialog({
        title: "New folder",
        submitLabel: "Create and move",
        fields: [{ name: "name", label: "Folder name", required: true, placeholder: "Great Houses" }],
        onSubmit: async ({ name }) => {
          const folder = await api.post(`${urls.world(store.worldId)}/folders`, { name });
          await store.refreshWorld();
          await move(folder.id);
        },
      }),
    },
  ], { label: "Move to folder", align: "end" });
}
