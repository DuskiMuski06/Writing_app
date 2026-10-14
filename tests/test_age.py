"""S5: ages in a world's calendar. One table of cases (tests/age_cases.json) run
through app/world_calendar.age_at and static/js/calendar.js ageAt (under Node):
both must give the expected answer, so the two stay the same."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import world_calendar
from app.models import Calendar

ROOT = Path(__file__).resolve().parents[1]
TABLE = json.loads((ROOT / "tests" / "age_cases.json").read_text(encoding="utf-8"))
CALENDAR_JS = (ROOT / "app" / "static" / "js" / "calendar.js").as_uri()


@pytest.mark.parametrize("case", TABLE["cases"], ids=[c["why"] for c in TABLE["cases"]])
def test_age_in_python(case):
    calendar = Calendar.model_validate(TABLE["calendars"][case["calendar"]])
    assert world_calendar.age_at(calendar, case["birth"], case["death"], case["at"]) == case["expect"]


def test_age_in_javascript_is_the_same():
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    # The calendars as the browser gets them (the model's defaults filled in).
    calendars = {name: Calendar.model_validate(c).model_dump(mode="json") for name, c in TABLE["calendars"].items()}
    code = (f"import {{ ageAt, ageText }} from {json.dumps(CALENDAR_JS)};\n"
            f"const calendars = {json.dumps(calendars)};\n"
            f"const cases = {json.dumps(TABLE['cases'])};\n"
            "console.log(JSON.stringify(cases.map((c) => { const age = ageAt(calendars[c.calendar], c.birth, c.death, c.at);"
            " return { age, text: ageText(age) }; })));")
    out = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    for case, got in zip(TABLE["cases"], json.loads(out.stdout)):
        assert got["age"] == case["expect"], case["why"]
        assert got["text"] == case["text"], case["why"]
