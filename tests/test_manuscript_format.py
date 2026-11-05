"""A chapter's formatting markers (expression, section 18): one table of cases,
checked against app/manuscript_format.py, the printable page (app/compile.py) and,
under Node, static/js/manuscript/format.js, so Reading mode and print can't drift
apart. tests/browser/e1_format.py checks the same table against what Reading mode
draws. Synthetic text only."""

import json
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

from app import compile as compile_text, manuscript_format as fmt, manuscript_links, textmatch

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "tests/fixtures/format_cases.json").read_text(encoding="utf-8"))
FORMAT_JS = (ROOT / "app/static/js/manuscript/format.js").as_uri()
words = lambda raw: manuscript_links.flatten(raw)  # noqa: E731


def run_node(code):
    if not shutil.which("node"):
        pytest.skip("node isn't installed")
    out = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def inline_shape(nodes):
    out = []
    for node in nodes:
        if isinstance(node, str):
            out.append(node)
        elif node["k"] == "link":
            out.append(words(node["raw"]))
        else:
            out.append([node["k"], *inline_shape(node["kids"])])
    return out


def shape(blocks):
    out = []
    for block in blocks:
        if block["k"] == "break":
            out.append(["break"])
        elif block["k"] == "h":
            out.append(["h", block["level"], *inline_shape(block["kids"])])
        elif block["k"] == "list":
            out.append(["ol" if block["ordered"] else "ul", *[["li", *inline_shape(kids)] for kids in block["items"]]])
        else:
            out.append([block["k"], *inline_shape(block["kids"])])
    return out


def merged(blocks):
    """Neighbouring strings as one, after a node's name: a link next to text reads as one run of text."""
    def node(item):
        head = 2 if item[0] == "h" else 1
        out = list(item[:head])
        for part in item[head:]:
            if isinstance(part, str) and len(out) > head and isinstance(out[-1], str):
                out[-1] += part
            else:
                out.append(node(part) if isinstance(part, list) else part)
        return out
    return [node(block) for block in blocks]


class Printed(HTMLParser):
    """The printable page's HTML as the same shape."""
    NAMES = {"strong": "b", "em": "i", "u": "u", "blockquote": "quote", "p": "p", "ul": "ul", "ol": "ol", "li": "li"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = []
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        if tag == "p" and dict(attrs).get("class") == "pr-break":
            node = ["break"]
            self.skip = True
        elif tag[0] == "h" and tag[1:].isdigit():
            node = ["h", int(tag[1:]) - 2]
        else:
            node = [self.NAMES[tag]]
        self.stack[-1].append(node)
        self.stack.append(node)

    def handle_endtag(self, tag):
        self.stack.pop()

    def handle_data(self, data):
        if self.stack[-1][:1] != ["break"]:
            self.stack[-1].append(data)


@pytest.mark.parametrize("text,expected", CASES, ids=[c[0][:30] or "empty" for c in CASES])
def test_the_table(text, expected):
    assert merged(shape(fmt.parse_blocks(text))) == merged(expected)


@pytest.mark.parametrize("text,expected", CASES, ids=[c[0][:30] or "empty" for c in CASES])
def test_print_draws_the_table(text, expected):
    printed = Printed()
    printed.feed(compile_text._body(text, "* * *"))
    # Print starts two levels lower than Reading mode, and both stop at <h6>.
    clamped = [["h", min(4, b[1]), *b[2:]] if b[0] == "h" else b for b in expected]
    assert merged(printed.root) == merged(clamped)


def test_the_page_reads_every_case_exactly_as_the_server():
    code = f"""
      import {{ parseBlocks }} from {json.dumps(FORMAT_JS)};
      const cases = {json.dumps([c[0] for c in CASES])};
      console.log(JSON.stringify(cases.map((text) => parseBlocks(text))));"""
    assert run_node(code) == [fmt.parse_blocks(c[0]) for c in CASES]


def test_the_link_pattern_is_the_one_links_use():
    assert fmt._LINK.pattern == manuscript_links.LINK.pattern


# The three places Reading mode and print disagreed, and the fourth change: named,
# because they're the only changes to how existing text is shown.
@pytest.mark.parametrize("text,expected", [
    ("2*3*4", "<p>2*3*4</p>"),
    ("snake_case_word", "<p>snake_case_word</p>"),
    ("***word***", "<p><strong><em>word</em></strong></p>"),
    ("**[[Name]]**", "<p><strong>Name</strong></p>"),
    ("**a *b* c**", "<p><strong>a <em>b</em> c</strong></p>"),
])
def test_the_changes_to_existing_display(text, expected):
    assert compile_text._body(text, "* * *") == expected


COUNTS = [
    ("", 0), ("one two", 2), ("**one** *two* ++three++ _four_", 4), ("** one **", 1),
    ("---", 0), ("***", 0), (" --- ", 0), ("# Title here", 2), ("###### x", 1), ("#hash", 1),
    ("> quoted words", 2), (">quoted", 1), (">", 0), ("- a b", 2), ("* a b", 2), ("1. a b", 2), ("2) a", 1),
    ("-", 1), ("1.", 1), ("- ", 1),
    ("::: center", 0), (":::", 0), ("::: justify first", 0), ("::: indent 2", 0), ("::: other", 2),
    ("{center} a b", 2), ("{justify first} a", 1), ("{indent 2} a", 1), ("{other} a", 2), ("{center}", 0), ("x {center} a", 3),
    ("{pagebreak}", 0), (" {pagebreak} ", 0), ("{pagebreak} a", 2),
    ("****", 0), ("++++", 0), ("a **** b", 2), ("*", 1),
    ("[[Name|two words]]", 2), ("¿sí? «no»", 2), ("a b", 2),
    ("one\n---\n# two\n\n> three\n- four\n::: verse\nfive six\n:::", 6),
]


def test_the_word_count_in_both():
    code = f"""
      import {{ countWords }} from {json.dumps(FORMAT_JS)};
      console.log(JSON.stringify({json.dumps([c[0] for c in COUNTS])}.map(countWords)));"""
    from_js = run_node(code)
    for (text, expected), js in zip(COUNTS, from_js):
        assert fmt.count_words(text) == expected, text
        assert js == expected, text


def test_chapters_count_with_the_same_rule(client=None):
    from app.storage import history, manuscript
    assert manuscript.words("# One\n---\ntwo **three**") == 3
    assert history.count_words("# One\n---\ntwo **three**") == 3


# text, from, to, kind -> text, from, to (the selection on the same letters)
TOGGLES = [
    ("one two three", 4, 7, "b", "one **two** three", 6, 9),
    ("one **two** three", 6, 9, "b", "one two three", 4, 7),
    ("one **two** three", 4, 11, "b", "one two three", 4, 7),
    ("one two three", 3, 8, "b", "one **two** three", 3, 12),
    ("one two three", 4, 7, "i", "one *two* three", 5, 8),
    ("one two three", 4, 7, "u", "one ++two++ three", 6, 9),
    ("one *two* three", 5, 8, "i", "one two three", 4, 7),
    ("one _two_ three", 5, 8, "i", "one two three", 4, 7),
    ("one *two* three", 5, 8, "b", "one ***two*** three", 7, 10),
    ("one **two** three", 6, 9, "i", "one ***two*** three", 7, 10),
    ("***two***", 3, 6, "b", "*two*", 1, 4),
    ("***two***", 3, 6, "i", "**two**", 2, 5),
    ("**one** two", 2, 11, "b", "**one two**", 2, 9),
    ("**one** two **three**", 2, 16, "b", "**one two three**", 2, 12),
    ("*a b* c", 3, 7, "b", "***a b* c**", 5, 9),
    ("**a b** c", 4, 9, "i", "***a b** c*", 5, 10),
    ("two words", 1, 2, "i", "*two* words", 2, 3),
    ("two words", 1, 2, "b", "t**w**o words", 3, 4),
    ("two", 1, 1, "b", "**two**", 3, 3),
    ("**two**", 3, 3, "b", "two", 1, 1),
    ("two words", 3, 3, "b", "two**** words", 5, 5),
    ("two**** words", 5, 5, "b", "two words", 3, 3),
    ("", 0, 0, "i", "**", 1, 1),
    ("**", 1, 1, "i", "", 0, 0),
    ("a [[Name]] b", 5, 5, "b", "a **[[Name]]** b", 7, 7),
    ("a [[Name]] b", 4, 7, "i", "a *[[Name]]* b", 5, 8),
    ("# Title", 0, 7, "b", "# **Title**", 0, 9),
    ("- item", 0, 6, "i", "- *item*", 0, 7),
    ("one\ntwo", 1, 5, "b", "o**ne**\n**t**wo", 3, 11),
    ("one\n\ntwo", 0, 8, "i", "*one*\n\n*two*", 1, 11),
    ("*one*\n\n*two*", 1, 11, "i", "one\n\ntwo", 0, 8),
    ("*one*\ntwo", 0, 9, "i", "*one*\n*two*", 1, 10),
    ("ñandú sí", 2, 2, "b", "**ñandú** sí", 4, 4),
]


def test_a_button_only_adds_or_removes_markers_and_keeps_the_selection():
    code = f"""
      import {{ toggleText }} from {json.dumps(FORMAT_JS)};
      const out = {json.dumps([list(t[:4]) for t in TOGGLES])}.map(([text, from, to, kind]) => {{
        const change = toggleText(text, from, to, kind);
        if (!change) return null;
        const lines = text.split("\\n");
        return [[...lines.slice(0, change.first), ...change.lines, ...lines.slice(change.last + 1)].join("\\n"), change.from, change.to];
      }});
      console.log(JSON.stringify(out));"""
    wrong = [(case, got) for case, got in zip(TOGGLES, run_node(code)) if got != list(case[4:])]
    assert not wrong


def test_nothing_to_format_changes_nothing():
    code = f"""
      import {{ toggleText }} from {json.dumps(FORMAT_JS)};
      console.log(JSON.stringify([toggleText("a   b", 2, 3, "b"), toggleText("---", 0, 3, "b"), toggleText("\\n\\n", 0, 2, "i")]));"""
    assert run_node(code) == [None, None, None]


def test_markdown_writes_underline_as_html_and_leaves_the_rest():
    assert fmt.markdown_line("**b** *i* _i_ ++u++", words) == "**b** *i* _i_ <u>u</u>"
    assert fmt.markdown_line("++a **b** c++", words) == "<u>a **b** c</u>"
    assert fmt.markdown_line("++[[Name|shown]]++ [[Other]]", words) == "<u>shown</u> Other"
    assert fmt.markdown_line("C++ and C++ 2*3*4", words) == "C++ and C++ 2*3*4"
    assert fmt.markdown_line("# *x*", words) == "# *x*"


def test_a_snippet_leaves_out_complete_markers_with_its_ranges_on_the_same_words():
    text = "the **bold word** and *more* here"
    start = text.index("word")
    piece = fmt.plain_snippet(textmatch.snippet(text, start, start + 4), textmatch.utf16)
    assert piece["text"] == "the bold word and more here"
    a, b = piece["ranges"][0]
    assert piece["text"][a:b] == "word"
    half = {"text": "**cut off", "ranges": [[2, 5]]}
    assert fmt.plain_snippet(half, textmatch.utf16) == half
    plain = {"text": "no markers", "ranges": [[0, 2]]}
    assert fmt.plain_snippet(plain, textmatch.utf16) == plain
