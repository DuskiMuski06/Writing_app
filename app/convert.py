"""Converting a property's values when its kind changes (spec 2). Its twin is
static/js/convert.js; both run tests/fixtures/convert_cases.json.

convert(value, from_kind, to_kind, options=[], calendar=None) -> (outcome, value):
  "kept"     the value converts exactly (an empty value always does)
  "confirm"  it converts by keeping part of it (a list becomes its first item):
             done only after the person confirms
  "lost"     it can't be converted and will be removed (counted and said first;
             undo restores it)

The rules, from the spec's table:
  text <-> longtext                kept
  number -> text, longtext         kept, as text
  text, longtext -> number         kept when it parses as a number
  select -> multiselect            a one-item list
  multiselect -> select            its only item; its first item after confirmation
  card_ref -> card_refs            a one-card list
  card_refs -> card_ref            its only card; its first card after confirmation
  date <-> world_date              only where an exact conversion exists: the world's
                                   calendar is the Gregorian preset and the date has
                                   a day (world dates have no leap days, so 29 Feb
                                   doesn't convert)
And the plainly exact ones the table implies: select -> text or longtext (the
option's text); text or longtext -> select or multiselect when the text is one of
the options. Anything else is lost.
"""

import re
from typing import Any

from app import schema_upgrade

EMPTY = {"multiselect": [], "card_refs": [], "boolean": False, "number": None, "world_date": None}


def empty(kind: str) -> Any:
    value = EMPTY.get(kind, "")
    return list(value) if isinstance(value, list) else value


def is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value is False or value == {}


def _number_text(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


_NUMBER = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")


def _parse_number(text: str) -> int | float | None:
    text = text.strip()
    if not _NUMBER.match(text):
        return None
    number = float(text)
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return int(number) if number.is_integer() and abs(number) < 2 ** 53 else number


def is_gregorian(calendar: Any) -> bool:
    if calendar is None:
        return False
    data = calendar.model_dump(mode="json") if hasattr(calendar, "model_dump") else calendar
    preset = schema_upgrade.GREGORIAN_CALENDAR
    eras = [{k: e.get(k) for k in ("id", "length", "counts")} for e in data.get("eras", [])]
    want = [{k: e.get(k) for k in ("id", "length", "counts")} for e in preset["eras"]]
    months = [m.get("days") for m in data.get("months", [])]
    return eras == want and months == [m["days"] for m in preset["months"]]


_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_DAYS = [m["days"] for m in schema_upgrade.GREGORIAN_CALENDAR["months"]]


def _date_to_world(value: Any) -> dict | None:
    match = _ISO.match(value) if isinstance(value, str) else None
    if not match:
        return None
    year, month, day = (int(g) for g in match.groups())
    if year < 1 or not 1 <= month <= 12 or not 1 <= day <= _DAYS[month - 1]:
        return None
    return {"era": "ce", "year": year, "month": month, "day": day}


def _world_to_date(value: Any) -> str | None:
    if not isinstance(value, dict) or value.get("approx") or value.get("era") != "ce":
        return None
    year, month, day = value.get("year"), value.get("month"), value.get("day")
    if not all(isinstance(n, int) and not isinstance(n, bool) for n in (year, month, day)) or year > 9999:
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


def convert(value: Any, from_kind: str, to_kind: str, options: list[str] | None = None,
            calendar: Any = None) -> tuple[str, Any]:
    from_kind, to_kind = str(getattr(from_kind, "value", from_kind)), str(getattr(to_kind, "value", to_kind))
    options = options or []
    if from_kind == to_kind:
        return "kept", value
    if is_empty(value):
        return "kept", empty(to_kind)
    texts = ("text", "longtext")
    if from_kind in texts and to_kind in texts:
        return "kept", value
    if from_kind == "number" and to_kind in texts and isinstance(value, (int, float)) and not isinstance(value, bool):
        return "kept", _number_text(value)
    if from_kind in texts and to_kind == "number" and isinstance(value, str):
        number = _parse_number(value)
        return ("kept", number) if number is not None else ("lost", None)
    if from_kind == "select" and to_kind == "multiselect" and isinstance(value, str):
        return "kept", [value]
    if from_kind == "multiselect" and to_kind == "select" and isinstance(value, list):
        return ("kept" if len(value) == 1 else "confirm"), value[0]
    if from_kind == "card_ref" and to_kind == "card_refs" and isinstance(value, str):
        return "kept", [value]
    if from_kind == "card_refs" and to_kind == "card_ref" and isinstance(value, list):
        return ("kept" if len(value) == 1 else "confirm"), value[0]
    if from_kind == "select" and to_kind in texts and isinstance(value, str):
        return "kept", value
    if from_kind in texts and to_kind in ("select", "multiselect") and isinstance(value, str) and value in options:
        return "kept", value if to_kind == "select" else [value]
    if {from_kind, to_kind} == {"date", "world_date"} and is_gregorian(calendar):
        converted = _date_to_world(value) if from_kind == "date" else _world_to_date(value)
        return ("kept", converted) if converted is not None else ("lost", None)
    return "lost", None


def tally(values: list[Any], from_kind: str, to_kind: str, options: list[str] | None = None,
          calendar: Any = None) -> dict[str, int]:
    """How many values would be kept, kept in part (confirm) and lost. Empty values
    aren't counted at all: nothing is lost with them."""
    counts = {"kept": 0, "confirm": 0, "lost": 0}
    for value in values:
        if is_empty(value):
            continue
        counts[convert(value, from_kind, to_kind, options, calendar)[0]] += 1
    return counts
