"""F5: where a card name and a dictionary word overlap in the text, which mark
shows (static/js/overlap.js, run under Node)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

OVERLAP_JS = (Path(__file__).resolve().parents[1] / "app" / "static" / "js" / "overlap.js").as_uri()


def shown(names, words):
    """Which marks show: names and words as (start, end) pairs."""
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    data = {"names": [{"start": s, "end": e, "kind": "name"} for s, e in names],
            "words": [{"start": s, "end": e, "kind": "word"} for s, e in words]}
    code = (f"import {{ hidden }} from {json.dumps(OVERLAP_JS)};\n"
            f"const d = {json.dumps(data)};\n"
            "const lost = hidden(d.names, d.words);\n"
            "console.log(JSON.stringify({ names: d.names.filter((m) => !lost.has(m)).map((m) => [m.start, m.end]),"
            " words: d.words.filter((m) => !lost.has(m)).map((m) => [m.start, m.end]) }));")
    out = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    result = json.loads(out.stdout)
    return [tuple(x) for x in result["names"]], [tuple(x) for x in result["words"]]


def test_identical_spans_the_card_name_wins():
    assert shown([(4, 7)], [(4, 7)]) == ([(4, 7)], [])


def test_contained_the_outer_span_wins_whichever_kind():
    # "Zub River" (a card) around "zub" (a word): the card name.
    assert shown([(0, 9)], [(0, 3)]) == ([(0, 9)], [])
    # "taln ar" (a word) around "Taln" (a card): the word.
    assert shown([(0, 4)], [(0, 7)]) == ([], [(0, 7)])
    # Sharing an end only still counts as inside.
    assert shown([(2, 9)], [(5, 9)]) == ([(2, 9)], [])


def test_partly_overlapping_the_longer_wins_then_the_card_name():
    # "Old Varn" (0-8) and "varn hold" (4-13): the word is longer.
    assert shown([(0, 8)], [(4, 13)]) == ([], [(4, 13)])
    # Longer card name.
    assert shown([(0, 10)], [(6, 12)]) == ([(0, 10)], [])
    # Equal lengths: the card name.
    assert shown([(0, 6)], [(3, 9)]) == ([(0, 6)], [])
    assert shown([(3, 9)], [(0, 6)]) == ([(3, 9)], [])


def test_no_overlap_both_show_and_several_at_once():
    assert shown([(0, 4)], [(5, 9)]) == ([(0, 4)], [(5, 9)])
    assert shown([(0, 4)], [(4, 8)]) == ([(0, 4)], [(4, 8)])  # touching isn't overlapping
    names = [(0, 4), (10, 20), (30, 33)]
    words = [(0, 4), (12, 15), (31, 40), (50, 55)]
    assert shown(names, words) == ([(0, 4), (10, 20)], [(31, 40), (50, 55)])
