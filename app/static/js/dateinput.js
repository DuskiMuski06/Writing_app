// An input for a date in the world's own calendar, laid out as it reads:
// [c.] day · month · year · era. Day and month only appear when the calendar has
// months, the era list only when there's more than one era. An empty year means
// "no date". Used by card properties (World date fields) and timeline entries.
import { formatDate } from "./calendar.js";
import { h } from "./dom.js";

export function worldDateInput(calendar, label, { onInput, onChange, inputClass = "prop-input" } = {}) {
  calendar ||= { eras: [], months: [] };
  const months = calendar.months || [];
  const approx = h("input", { type: "checkbox", class: "prop-check" });
  approx.setAttribute("aria-label", `${label}: approximate`);
  const approxLabel = h("label", { class: "prop-boolean wd-approx", title: "Approximate (circa)" }, approx, h("span", {}, "c."));
  const day = h("input", { type: "number", min: 1, step: 1, class: `${inputClass} wd-day`, placeholder: "day", "aria-label": `${label}: day` });
  const month = h("select", { class: `${inputClass} wd-month`, "aria-label": `${label}: month` },
    h("option", { value: "" }, "month"), months.map((m, i) => h("option", { value: String(i + 1) }, m.name)));
  const year = h("input", { type: "number", min: 1, step: 1, class: `${inputClass} wd-year`, placeholder: "year", "aria-label": `${label}: year` });
  const era = h("select", { class: `${inputClass} wd-era`, "aria-label": `${label}: era` },
    calendar.eras.map((e) => h("option", { value: e.id }, e.short || e.name)));
  const latest = calendar.eras.at(-1)?.id || "";
  era.value = latest;  // a new date starts in the latest era
  const shown = h("span", { class: "visually-hidden", "aria-live": "polite" });
  const el = h("div", { class: "prop-world-date", role: "group", "aria-label": label },
    approxLabel, months.length ? [day, month] : null, year, calendar.eras.length > 1 ? era : null, shown);

  const value = () => {
    if (year.value === "") return null;
    const date = { era: era.value, year: Number(year.value) };
    if (months.length && month.value) {
      date.month = Number(month.value);
      if (day.value !== "") date.day = Number(day.value);
    }
    if (approx.checked) date.approx = true;
    return date;
  };
  const announce = () => {
    const date = value();
    shown.textContent = date ? formatDate(calendar, date) : "";
  };
  for (const input of [year, day]) input.addEventListener("input", () => { announce(); onInput?.(); });
  for (const control of [month, era, approx]) control.addEventListener("change", () => { announce(); onChange?.(); });

  return {
    el,
    value,
    badInput: () => year.validity.badInput || day.validity.badInput,
    set(date) {
      year.value = date?.year ?? "";
      day.value = date?.day ?? "";
      month.value = date?.month ? String(date.month) : "";
      approx.checked = Boolean(date?.approx);
      if (date?.era) {
        // A date whose era was removed from the calendar stays visible as such.
        if (![...era.options].some((o) => o.value === date.era)) era.append(h("option", { value: date.era }, "unknown era"));
        era.value = date.era;
      } else {
        era.value = latest;
      }
      el.title = date ? formatDate(calendar, date) : "";
    },
    focus: () => (months.length ? day : year).focus(),
  };
}
