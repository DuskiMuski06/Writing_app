// Modal dialogs on the native <dialog> element, which already traps focus,
// closes on Escape and restores focus to whatever opened it.
import { h, iconButton, uid } from "./dom.js";

// A titled <dialog> with a close button, for dialogs that build their own body.
export function dialogShell(title, describedBy) {
  const id = uid("dlg-");
  const dialog = h("dialog", { class: "dialog", "aria-labelledby": id, "aria-describedby": describedBy || null });
  const close = iconButton("x", "Close", { class: "icon-button dialog-close" });
  close.addEventListener("click", () => dialog.close(""));
  dialog.append(h("div", { class: "dialog-head" }, h("h2", { id }, title), close));
  dialog.addEventListener("close", () => setTimeout(() => dialog.remove(), 0));
  return dialog;
}

/**
 * fields: [{ name, label, value, required, multiline, placeholder }], or { control }:
 *   a ready-made node (with its own labels) whose named inputs submit with the rest.
 * extras: nodes placed in the footer's left side (links, destructive buttons).
 * Resolves with { name: value } on submit, or null if dismissed.
 */
export function formDialog({ title, fields, submitLabel = "Save", extras = [], onSubmit }) {
  return new Promise((resolve) => {
    const dialog = dialogShell(title);
    const form = h("form", { class: "dialog-body", method: "dialog" });
    for (const field of fields) {
      if (field.control) {
        form.append(field.control);
        continue;
      }
      const id = uid("f-");
      const control = field.multiline
        ? h("textarea", { id, name: field.name, rows: 4, placeholder: field.placeholder, required: field.required })
        : h("input", { id, name: field.name, type: "text", placeholder: field.placeholder, required: field.required, autocomplete: "off" });
      control.value = field.value ?? "";
      form.append(h("div", { class: "form-field" }, h("label", { for: id }, field.label), control));
    }
    const error = h("p", { class: "form-error", role: "alert" });
    const submit = h("button", { type: "submit", class: "button primary" }, submitLabel);
    const cancel = h("button", { type: "button", class: "button ghost" }, "Cancel");
    cancel.addEventListener("click", () => dialog.close(""));
    form.append(error, h("div", { class: "dialog-foot" },
      h("div", { class: "dialog-extras" }, extras), cancel, submit));

    let result = null;
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const values = Object.fromEntries(new FormData(form).entries());
      if (onSubmit) {
        submit.disabled = true;
        error.textContent = "";
        try {
          await onSubmit(values);
        } catch (failure) {
          error.textContent = failure.message || "Something went wrong.";
          submit.disabled = false;
          return;
        }
      }
      result = values;
      dialog.close("ok");
    });
    dialog.addEventListener("close", () => resolve(result));
    dialog.append(form);
    document.body.append(dialog);
    dialog.showModal();
    // The browser would focus the first control, the close button; start in the
    // first field instead, with its text selected so typing replaces a suggestion.
    const first = form.querySelector("input, textarea");
    first?.focus();
    first?.select?.();
  });
}

export function confirmDialog({ title, message, confirmLabel = "Delete", danger = true }) {
  return new Promise((resolve) => {
    const messageId = uid("msg-");
    const dialog = dialogShell(title, messageId);
    const ok = h("button", { type: "button", class: `button ${danger ? "danger" : "primary"}` }, confirmLabel);
    const cancel = h("button", { type: "button", class: "button ghost" }, "Cancel");
    ok.addEventListener("click", () => dialog.close("ok"));
    cancel.addEventListener("click", () => dialog.close(""));
    dialog.append(h("div", { class: "dialog-body" },
      h("p", { id: messageId, class: "dialog-message" }, message),
      h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }), cancel, ok)));
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok"));
    document.body.append(dialog);
    dialog.showModal();
    cancel.focus();  // the safe choice gets focus
  });
}
