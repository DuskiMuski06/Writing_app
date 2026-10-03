// Add, remove and reorder era and month rows on the calendar page. The server
// reads rows in page order, so moving a row only has to move its element.
document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-row-action]");
  if (!button) return;
  const action = button.dataset.rowAction;

  if (action === "add") {
    const list = document.getElementById(button.dataset.list);
    const template = document.getElementById(button.dataset.template);
    const row = "n" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    list.insertAdjacentHTML("beforeend", template.innerHTML.replaceAll("__ROW__", row));
    list.lastElementChild.querySelector("input[type=text]").focus();
    return;
  }

  const item = button.closest(".cal-row");
  if (action === "remove") {
    const next = item.nextElementSibling || item.previousElementSibling;
    const add = item.closest("section").querySelector("[data-row-action=add]");
    item.remove();
    (next?.querySelector("input[type=text]") || add).focus();
  } else if (action === "up" && item.previousElementSibling) {
    item.previousElementSibling.before(item);
    button.focus();
  } else if (action === "down" && item.nextElementSibling) {
    item.nextElementSibling.after(item);
    button.focus();
  }
});
