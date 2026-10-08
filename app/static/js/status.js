// The save status in a pane's header, for any autosaving session (session.js):
// Saving, Unsaved, Saved, an error with Retry, or a conflict with Keep mine and
// Load theirs.
import { h, icon } from "./dom.js";

export function renderStatus(target, session) {
  if (!target) return;
  const { status } = session;
  target.dataset.status = status;
  if (status === "saving") target.replaceChildren(icon("cloud", "icon small"), "Saving…");
  else if (status === "dirty") target.replaceChildren(h("span", { class: "status-dot" }), session.recovered ? "Restoring unsaved edits…" : "Unsaved");
  else if (status === "saved") target.replaceChildren(icon("check", "icon small"), "Saved");
  else if (status === "error") {
    const retry = h("button", { type: "button", class: "status-action" }, icon("retry", "icon small"), "Retry");
    retry.addEventListener("click", () => session.retry());
    target.replaceChildren(icon("alert", "icon small"), h("span", { class: "status-text", title: session.error }, session.error || "Couldn't save."), retry);
  } else if (status === "conflict") {
    const mine = h("button", { type: "button", class: "status-action" }, "Keep mine");
    const theirs = h("button", { type: "button", class: "status-action" }, "Load theirs");
    mine.addEventListener("click", () => session.keepMine());
    theirs.addEventListener("click", () => session.loadTheirs());
    target.replaceChildren(icon("alert", "icon small"), h("span", { class: "status-text" }, "Changed elsewhere."), mine, theirs);
  } else target.replaceChildren();
  if (status !== "saving" && status !== "dirty") session.recovered = false;
}
