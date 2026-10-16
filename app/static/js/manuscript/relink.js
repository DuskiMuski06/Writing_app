// After a card or a chapter is renamed (manuscript, M4): links in chapters that
// reached it by its old name no longer do (they show "Missing target"). The
// writing is never rewritten on its own: this asks the server how many links the
// rename left behind and, if any, offers "Update links" in a message, off unless
// chosen (then asked once more, with the count, as tags are). Updating keeps each
// chapter in its version history first, points the
// links at the new name while keeping their words ([[Varn]] becomes
// [[Varno|Varn]], so the sentence reads the same), and offers one Undo for all.
// Open chapters (here and in other windows) follow as any save from elsewhere.
import { api, urls } from "../api.js";
import { confirmDialog } from "../dialogs.js";
import { offerUndo } from "../undo.js";

const plural = (n, one, many = `${one}s`) => `${n.toLocaleString()} ${n === 1 ? one : many}`;

// kind: "card" or "chapter"; before: { title, aliases } as they were; after: the new title.
export async function offerLinkUpdate(ctx, { kind, id, planId = "", before, after }) {
  const { store } = ctx;
  const base = `${urls.world(store.worldId)}/manuscript`;
  const body = { kind, id, plan_id: planId, before };
  let found;
  try {
    found = await api.post(`${base}/renamed`, body);
  } catch {
    return;  // the server unreachable: nothing is offered, nothing changes
  }
  if (!found.links) return;
  const names = found.names.map((name) => `“${name}”`).join(", ");
  ctx.notify(`${plural(found.links, "link")} in ${plural(found.chapters, "chapter")} still ${found.links === 1 ? "says" : "say"} ${names} and no longer `
    + `${found.links === 1 ? "reaches" : "reach"} “${after}”. Update ${found.links === 1 ? "it" : "them"}, keeping the words as written?`, {
    action: "Update links", icon: "link",
    run: async () => {
      const sure = await confirmDialog({
        title: "Update links?",
        message: `Point ${plural(found.links, "link")} in ${plural(found.chapters, "chapter")} at “${after}”, keeping their words as written? `
          + "Each chapter as it is now is kept in its version history first, and one Undo puts them all back.",
        confirmLabel: "Update links", danger: false,
      });
      if (sure) relink(ctx, body, after);
    },
  });
}

function publish(store, changed) {
  for (const chapter of changed) {
    store.emit("chapter", { planId: chapter.plan_id, chapterId: chapter.chapter_id, chapter, origin: "server" });
  }
}

async function relink(ctx, body, after) {
  const { store } = ctx;
  const base = `${urls.world(store.worldId)}/manuscript`;
  try {
    await store.flushAll();  // what's being written is saved first, so it's part of the update
    const result = await api.post(`${base}/relink`, body);
    publish(store, result.changed);
    if (!result.links) {
      ctx.notify("Nothing to update: those links changed since.");
      return;
    }
    offerUndo(ctx.notify, `Updated ${plural(result.links, "link")} in ${plural(result.chapters, "chapter")} to “${after}”. `
      + "Each chapter as it was is in its version history.", async () => {
      try {
        const undone = await api.post(`${base}/relink/undo`, { undo: result.undo });
        publish(store, undone.changed);
        ctx.notify(undone.skipped
          ? `Undone, except in ${plural(undone.skipped, "chapter")} written in since; ${undone.skipped === 1 ? "its" : "their"} earlier text is in the version history.`
          : "Undone: the links are as they were.");
      } catch (failure) {
        ctx.notify(`Couldn't undo. ${failure.message}`);
      }
    });
  } catch (failure) {
    ctx.notify(`The links weren't updated. ${failure.message}`);
  }
}
