// Add, remove and reorder field rows in the card type editor. The server reads rows
// in DOM order, so reordering only has to move elements.
document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-row-action]");
  if (!button) return;

  const list = document.getElementById("field-rows");
  const action = button.dataset.rowAction;

  if (action === "add") {
    const template = document.getElementById("field-row-template");
    const row = "n" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    list.insertAdjacentHTML("beforeend", template.innerHTML.replaceAll("__ROW__", row));
    list.lastElementChild.querySelector("input[type=text]").focus();
    return;
  }

  const item = button.closest(".field-row");
  if (action === "remove") {
    item.remove();
  } else if (action === "up" && item.previousElementSibling) {
    item.previousElementSibling.before(item);
    button.focus();
  } else if (action === "down" && item.nextElementSibling) {
    item.nextElementSibling.after(item);
    button.focus();
  }
});
