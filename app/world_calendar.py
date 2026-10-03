"""A world's own calendar, and dates written in it.

A calendar is an ordered list of eras plus optional months. Each era has a length
in years (only the last may run on), and counts either up from its start or down
towards its end, like BC. Without months, dates are whole years.

Dates are stored as written, {era, year, month, day, approx}, never as a number:
`position()` places them on one line only when something needs sorting or
drawing. So editing the calendar later (say the First Age turns out to last 1500
years) moves every date with it instead of leaving stale numbers in files.

static/js/calendar.js mirrors position() and format_date() for the browser.
"""

from typing import Any

from app.models import Calendar, Card, Era, FieldKind, World, slugify

MAX_ERAS = 50
MAX_MONTHS = 100
MAX_NAME = 60
MAX_SHORT = 12


class InvalidCalendar(ValueError):
    def __init__(self, errors: dict[str, str]):
        super().__init__("invalid calendar")
        self.errors = errors


def find_era(calendar: Calendar, era_id: str) -> tuple[int, Era] | tuple[None, None]:
    for index, era in enumerate(calendar.eras):
        if era.id == era_id:
            return index, era
    return None, None


def _days_in_year(calendar: Calendar) -> int:
    return sum(month.days for month in calendar.months)


def position(calendar: Calendar, date: dict[str, Any] | None) -> float | None:
    """Where a date falls on the world's single time line, in years from the start
    of the first era. None if it can't be placed (no date, or its era is gone)."""
    if not date:
        return None
    index, era = find_era(calendar, str(date.get("era", "")))
    if era is None:
        return None
    start = sum(e.length or 0 for e in calendar.eras[:index])
    year = int(date.get("year") or 1)
    if era.counts == "down" and era.length:
        offset = era.length - year
    else:
        offset = year - 1
    fraction = 0.0
    month = date.get("month")
    total = _days_in_year(calendar)
    if month and total and 1 <= month <= len(calendar.months):
        before = sum(m.days for m in calendar.months[: month - 1])
        fraction = (before + max(int(date.get("day") or 1), 1) - 1) / total
    return start + offset + fraction


def format_date(calendar: Calendar, date: dict[str, Any] | None) -> str:
    """"12 Thawmonth 340 SA", "c. 340, Second Age", "Year 340"."""
    if not date:
        return ""
    _, era = find_era(calendar, str(date.get("era", "")))
    year = date.get("year")
    if era is None:
        text = f"{year} (unknown era)"
    elif era.short:
        text = f"{year} {era.short}"
    elif len(calendar.eras) == 1:
        text = f"Year {year}"
    else:
        text = f"{year}, {era.name}"
    month = date.get("month")
    if month and 1 <= month <= len(calendar.months):
        name = calendar.months[month - 1].name
        text = f"{date['day']} {name} {text}" if date.get("day") else f"{name} {text}"
    return f"c. {text}" if date.get("approx") else text


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else None


def clean_date(calendar: Calendar, raw: Any, label: str = "Date") -> tuple[dict | None, str | None]:
    """(stored value or None for "no date", error message or None)."""
    if raw in (None, "", {}):
        return None, None
    if not isinstance(raw, dict):
        return None, f"{label} must be a date."
    _, era = find_era(calendar, str(raw.get("era", "")))
    if era is None:
        return raw, f"{label}: that era isn't in this world's calendar."
    year = _int(raw.get("year"))
    if year is None or year < 1:
        return raw, f"{label}: the year must be a whole number from 1."
    if era.length and year > era.length:
        return raw, f"{label}: the {era.name} only lasts {era.length} years."
    value: dict[str, Any] = {"era": era.id, "year": year}
    month = _int(raw.get("month"))
    day = _int(raw.get("day"))
    if month is not None:
        if not 1 <= month <= len(calendar.months):
            return raw, f"{label}: there's no month {month} in this calendar."
        value["month"] = month
        if day is not None:
            days = calendar.months[month - 1].days
            if not 1 <= day <= days:
                return raw, f"{label}: {calendar.months[month - 1].name} has {days} days."
            value["day"] = day
    elif day is not None:
        return raw, f"{label}: a day needs a month."
    if raw.get("approx"):
        value["approx"] = True
    return value, None


def clean_calendar(world: World, raw: dict[str, Any]) -> Calendar:
    """Validate an edited calendar; raise InvalidCalendar with errors keyed
    "eras.<i>.<field>" / "months.<i>.<field>". Existing era ids are kept, so a
    renamed era keeps its dates; a new era's id comes from its name."""
    errors: dict[str, str] = {}
    existing = {era.id for era in world.calendar.eras}
    raw_eras = raw.get("eras") if isinstance(raw.get("eras"), list) else []
    raw_months = raw.get("months") if isinstance(raw.get("months"), list) else []
    if not raw_eras:
        errors["eras"] = "A calendar needs at least one era."
    if len(raw_eras) > MAX_ERAS:
        errors["eras"] = f"At most {MAX_ERAS} eras."
    if len(raw_months) > MAX_MONTHS:
        errors["months"] = f"At most {MAX_MONTHS} months."

    eras: list[dict[str, Any]] = []
    taken: set[str] = set()
    for index, item in enumerate(raw_eras[:MAX_ERAS]):
        where = f"eras.{index}"
        item = item if isinstance(item, dict) else {}
        name = " ".join(str(item.get("name") or "").split())
        short = " ".join(str(item.get("short") or "").split())
        length = _int(item.get("length"))
        counts = "down" if item.get("counts") == "down" else "up"
        last = index == len(raw_eras) - 1
        if not name:
            errors[f"{where}.name"] = "An era needs a name."
        elif len(name) > MAX_NAME or len(short) > MAX_SHORT:
            errors[f"{where}.name"] = f"Names can be at most {MAX_NAME} characters, abbreviations {MAX_SHORT}."
        if item.get("length") not in (None, "") and (length is None or length < 1):
            errors[f"{where}.length"] = "The length must be a whole number of years."
        elif length is None and not last:
            errors[f"{where}.length"] = "Only the last era can run on without a length."
        elif length is None and counts == "down":
            errors[f"{where}.length"] = "An era that counts down needs a length."
        given = str(item.get("id") or "")
        era_id = given if given in existing and given not in taken else slugify(name or "era", max_length=30)
        base, n = era_id, 2
        while era_id in taken:
            era_id = f"{base}-{n}"
            n += 1
        taken.add(era_id)
        eras.append({"id": era_id, "name": name, "short": short, "length": length, "counts": counts})

    months: list[dict[str, Any]] = []
    for index, item in enumerate(raw_months[:MAX_MONTHS]):
        where = f"months.{index}"
        item = item if isinstance(item, dict) else {}
        name = " ".join(str(item.get("name") or "").split())
        days = _int(item.get("days"))
        if not name or len(name) > MAX_NAME:
            errors[f"{where}.name"] = "A month needs a name." if not name else f"Names can be at most {MAX_NAME} characters."
        if days is None or not 1 <= days <= 1000:
            errors[f"{where}.days"] = "Days must be a whole number from 1 to 1000."
        months.append({"name": name, "days": days or 1})

    if errors:
        raise InvalidCalendar(errors)
    return Calendar.model_validate({"eras": eras, "months": months})


def date_fields(world: World, card: Card):
    """(field, stored value) for every world-date field with a value on the card."""
    card_type = world.card_type(card.type)
    for field in card_type.fields if card_type else []:
        value = card.fields.get(field.key)
        if field.kind is FieldKind.WORLD_DATE and value:
            yield field, value


def usage(world: World, cards: list[Card]) -> dict[str, int]:
    """How many stored dates use each era."""
    counts: dict[str, int] = {}
    for card in cards:
        for _, value in date_fields(world, card):
            era = str(value.get("era", "")) if isinstance(value, dict) else ""
            counts[era] = counts.get(era, 0) + 1
    return counts


def broken_dates(calendar: Calendar, world: World, cards: list[Card]) -> list[str]:
    """Stored dates that wouldn't fit `calendar`, described for a warning."""
    found = []
    for card in cards:
        for field, value in date_fields(world, card):
            _, error = clean_date(calendar, value, field.label)
            if error:
                found.append(f"{card.title} · {error}")
    return found
