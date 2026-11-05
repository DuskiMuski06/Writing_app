// An edit of many places in a chapter at once (replace all, links pointed at
// another target): asked first with the count, the chapter as it was kept in its
// version history, then made as one undoable edit, with Undo offered.
import { api } from "../api.js";
import { confirmDialog } from "../dialogs.js";
import { offerUndo } from "../undo.js";
import { historyStep, insertText, readText, select } from "./text.js";

// view: { editor, session, ctx, say }. transform(text) -> the new text.
export async function bulkEdit(view, { title, message, confirmLabel, note, transform, done }) {
  const sure = await confirmDialog({
    title,
    message: `${message} The chapter as it is now is kept in its version history first, and one Undo puts it back.`,
    confirmLabel, danger: false,
  });
  if (!sure) return false;
  const { editor, session } = view;
  try {
    await session.flush();
    if (session.base?.exists) await api.post(`${session.url}/snapshot`, { note });
  } catch (failure) {
    view.say(`Nothing was changed: the chapter couldn't be kept in history first. ${failure.message}`);
    return false;
  }
  const text = readText(editor);
  const changed = transform(text);
  if (changed === text) return false;
  editor.focus({ preventScroll: true });
  select(editor, 0, text.length);
  insertText(changed);  // one undoable edit
  view.say(done);
  offerUndo(view.ctx.notify, done, () => {
    editor.focus();
    historyStep(editor, "undo");
  });
  return true;
}
