"""app/convert.py and its twin static/js/convert.js on the shared case table
(fixtures/convert_cases.json), plus tally and seed_options. Placeholder strings only."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import convert, schema_upgrade
from app.storage import props

HERE = Path(__file__).resolve().parent
CASES = json.loads((HERE / "fixtures" / "convert_cases.json").read_text(encoding="utf-8"))
SCRIPT = HERE / "js" / "convert_test.mjs"
CALENDARS = {"gregorian": schema_upgrade.GREGORIAN_CALENDAR, "default": schema_upgrade.DEFAULT_CALENDAR, None: None}

TALLIES = [
    {"values": ["1", "", "abc", None, "2.5", "x y"], "from": "text", "to": "number"},
    {"values": [["a"], ["a", "b"], [], ["c", "d", "e"]], "from": "multiselect", "to": "select"},
    {"values": ["zub", "", "plok", "vend"], "from": "text", "to": "select", "options": ["zub", "vend"]},
    {"values": [False, True, False], "from": "boolean", "to": "text"},
    {"values": [[], [], None], "from": "multiselect", "to": "text"},
    {"values": ["2024-03-05", "2024-02-29", ""], "from": "date", "to": "world_date", "calendar": "gregorian"},
    {"values": ["2024-03-05"], "from": "date", "to": "world_date", "calendar": "default"},
]
EXPECT_TALLIES = [
    {"kept": 2, "confirm": 0, "lost": 2},
    {"kept": 1, "confirm": 2, "lost": 0},
    {"kept": 2, "confirm": 0, "lost": 1},
    {"kept": 0, "confirm": 0, "lost": 1},
    {"kept": 0, "confirm": 0, "lost": 0},
    {"kept": 1, "confirm": 0, "lost": 1},
    {"kept": 0, "confirm": 0, "lost": 1},
]
SEEDS = [
    ["zub", "plok", "zub", "", None, "vend"],
    [" zub", "plok ", "a\nb", "ok", 3, ["x"], {"a": 1}],
    ["x" * 120, "y" * 121],
    [f"o{n}" for n in range(250)],
    [],
]


def resolved(case):
    return {**case, "calendar": CALENDARS[case.get("calendar")]}


def same(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    return a == b


def need_node():
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")


@pytest.fixture(scope="module")
def js():
    need_node()
    import tempfile
    cases = [resolved(c) for c in CASES]
    tallies = [{**t, "calendar": CALENDARS[t.get("calendar")]} for t in TALLIES]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "in.json"
        path.write_text(json.dumps({"cases": cases, "tallies": tallies, "seeds": SEEDS}), encoding="utf-8")
        out = subprocess.run(["node", str(SCRIPT), str(path)], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_table_covers_every_outcome():
    assert {c["outcome"] for c in CASES} == {"kept", "confirm", "lost"}
    assert len(CASES) > 100


@pytest.mark.parametrize("index", range(len(CASES)), ids=lambda i: f"{i}-{CASES[i]['name']}")
def test_python_case(index):
    case = resolved(CASES[index])
    outcome, value = convert.convert(case["value"], case["from"], case["to"], case.get("options"), case["calendar"])
    assert outcome == case["outcome"], case
    assert same(value, case["result"]), (case, value)


def test_js_cases(js):
    assert len(js["cases"]) == len(CASES)
    bad = []
    for case, (outcome, value) in zip(CASES, js["cases"]):
        if outcome != case["outcome"] or not same(value, case["result"]):
            bad.append((case["name"], case["value"], case["from"], case["to"], case["outcome"], case["result"], outcome, value))
    assert not bad, bad


def test_the_twins_agree_with_each_other(js):
    for case, got in zip(CASES, js["cases"]):
        c = resolved(case)
        py = convert.convert(c["value"], c["from"], c["to"], c.get("options"), c["calendar"])
        assert py[0] == got[0] and same(py[1], got[1]), (case["name"], py, got)


def test_a_model_calendar_is_read_like_a_dict():
    from app.models import Calendar
    model = Calendar.model_validate(schema_upgrade.GREGORIAN_CALENDAR)
    assert convert.convert("2024-03-05", "date", "world_date", None, model)[0] == "kept"


def test_empty_values_are_fresh_lists():
    a = convert.convert([], "multiselect", "card_refs")[1]
    a.append("zub")
    assert convert.empty("card_refs") == []


def test_tally_python(js):
    for t, expect in zip(TALLIES, EXPECT_TALLIES):
        got = convert.tally(t["values"], t["from"], t["to"], t.get("options"), CALENDARS[t.get("calendar")])
        assert got == expect, t


def test_tally_js(js):
    assert js["tallies"] == EXPECT_TALLIES


def test_seed_options_twins_agree(js):
    for values, got in zip(SEEDS, js["seeds"]):
        assert props.seed_options(values) == got, values


def test_seed_options_rules():
    assert props.seed_options(SEEDS[0]) == ["zub", "plok", "vend"]
    assert props.seed_options(SEEDS[1]) == ["ok"]
    assert props.seed_options(SEEDS[2]) == ["x" * 120]
    assert len(props.seed_options(SEEDS[3])) == 200
    assert props.seed_options(SEEDS[4]) == []
