// Add and remove rows in the relation types editor. A two-way relation reads the
// same from both ends, so its "read from the other card" box is switched off.
document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-row-action]");
  if (!button) return;
  const list = document.getElementById("relation-rows");

  if (button.dataset.rowAction === "add") {
    const template = document.getElementById("relation-row-template");
    const row = "n" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    list.insertAdjacentHTML("beforeend", template.innerHTML.replaceAll("__ROW__", row));
    list.lastElementChild.querySelector("input[type=text]").focus();
  } else if (button.dataset.rowAction === "remove") {
    const item = button.closest(".relation-row");
    // Keep keyboard focus nearby instead of dropping it to the page.
    const next = item.nextElementSibling || item.previousElementSibling;
    item.remove();
    (next?.querySelector("input[type=text]") || document.querySelector("[data-row-action=add]")).focus();
  }
});

document.addEventListener("change", (event) => {
  if (!event.target.matches("[data-symmetric]")) return;
  const inverse = event.target.closest(".relation-row").querySelector("[data-inverse]");
  inverse.disabled = event.target.checked;
});
