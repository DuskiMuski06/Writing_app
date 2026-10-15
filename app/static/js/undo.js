// One Undo at a time, offered for about 10 s after a delete (to the trash) or a
// move to a folder: a toast with an Undo button, and Alt+Z from anywhere while
// it shows (the toast says so, and it's announced). Alt+Z isn't used by the
// browser or by the editors (Ctrl+Z still undoes typing).
let latest = null;  // { run, until, toast }

export const UNDO_SHORTCUT = "Alt+Z";

export function offerUndo(notify, message, run) {
  let done = false;
  const once = () => {
    if (done) return;
    done = true;
    if (latest?.run === once) latest = null;
    run();
  };
  const toast = notify(`${message} ${UNDO_SHORTCUT} undoes it.`, { action: "Undo", run: once, icon: "check" });
  latest = { run: once, until: Date.now() + 10000, toast };
}

document.addEventListener("keydown", (event) => {
  if (!latest || !event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || event.key.toLowerCase() !== "z") return;
  if (Date.now() > latest.until) {
    latest = null;
    return;
  }
  event.preventDefault();
  const { run, toast } = latest;
  toast?.remove?.();
  run();
}, true);
