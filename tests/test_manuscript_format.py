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


def laid(layout):
    return [layout] if layout else []


def inline_shape(nodes):
    out = []
    for node in nodes:
        if isinstance(node, str):
            out.append(node)
        elif node["k"] == "link":
            out.append(words(node["raw"]))
        elif node["k"] == "script":
            out.append(["script", node["language"], node["letters"]])
        else:
            out.append([node["k"], *inline_shape(node["kids"])])
    return out


def shape(blocks):
    out = []
    for block in blocks:
        if block["k"] in ("break", "pagebreak"):
            out.append([block["k"]])
        elif block["k"] == "passage" and "lines" in block:
            out.append(["passage", block["layout"], *[[line["k"]] if line.get("k") else ["line", *laid(line.get("layout")), *inline_shape(line["kids"])] for line in block["lines"]]])
        elif block["k"] == "passage":
            out.append(["passage", block["layout"], *shape(block["blocks"]), *([["by", "— ", *inline_shape(block["by"])]] if "by" in block else [])])
        elif block["k"] == "h":
            out.append(["h", block["level"], *laid(block.get("layout")), *inline_shape(block["kids"])])
        elif block["k"] == "list":
            out.append(["ol" if block["ordered"] else "ul", *[["li", *laid(item.get("layout")), *inline_shape(item["kids"])] for item in block["items"]]])
        else:
            out.append([block["k"], *laid(block.get("layout")), *inline_shape(block["kids"])])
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
    NAMES = {"strong": "b", "em": "i", "u": "u", "blockquote": "quote", "p": "p", "ul": "ul", "ol": "ol", "li": "li", "div": "passage"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = []
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        classes = (dict(attrs).get("class") or "").split()
        layout = {}
        for name in classes:
            if name in ("pr-verse", "pr-epigraph", "pr-document"):
                layout["block"] = name[3:]
            elif name.startswith("pr-align-"):
                layout["align"] = name[9:]
            elif name == "pr-first":
                layout["first"] = True
            elif name.startswith("pr-indent-"):
                layout["indent"] = int(name[10:])
        if "pr-script" in classes:
            node = ["script", dict(attrs)["data-language"]]
        elif "pr-break" in classes:
            node = ["break"]
        elif "pr-pagebreak" in classes:
            node = ["pagebreak"]
        elif "pr-by" in classes:
            node = ["by"]
        elif "pr-verse-line" in classes:
            node = ["line", *laid(layout)]
        elif tag[0] == "h" and tag[1:].isdigit():
            node = ["h", int(tag[1:]) - 2, *laid(layout)]
        else:
            node = [self.NAMES[tag], *laid(layout)]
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
    def clamp(b):
        return ["h", min(4, b[1]), *b[2:]] if b[0] == "h" else b
    clamped = [clamp(b) for b in expected]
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
    ("::: center", 0), (":::", 0), ("::: justify first", 0), ("::: indent 2", 0), ("::: other", 2), ("::: verse", 0), ("::: indent 7", 3), ("::: verse epigraph", 3), ("::: verse center", 0),
    ("::: epigraph\nOne two.\n-- A Name\n:::", 4), ("::: epigraph\n— ¿Quién?\n:::", 2), ("— ¿Quién?", 2),
    ("{center} a b", 2), ("{justify first} a", 1), ("{indent 2} a", 1), ("{other} a", 2), ("{center}", 0), ("x {center} a", 3),
    ("{verse} a", 2), ("{indent 7} a", 3), ("{center} # Title here", 2), ("{right} - a b", 2),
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


# --- line markers and passages (P2) ---

C, R, J, L = {"align": "center"}, {"align": "right"}, {"align": "justify"}, {"align": "left"}
F, MORE, LESS = {"first": True}, {"indent": 1}, {"indent": -1}
# text, from, to, action -> text, from, to; or None when nothing would change
LAYOUTS = [
    ("one two", 1, 1, C, "{center} one two", 10, 10),
    ("{center} one", 10, 10, C, "one", 1, 1),
    ("{center} one", 10, 10, L, "one", 1, 1),
    ("{center} one", 10, 10, R, "{right} one", 9, 9),
    ("{center} one", 3, 3, R, "{right} one", 8, 8),
    ("one", 0, 0, F, "{first} one", 8, 8),
    ("{first} one", 8, 8, F, "one", 0, 0),
    ("one", 1, 1, MORE, "{indent} one", 10, 10),
    ("{indent} one", 10, 10, MORE, "{indent 2} one", 12, 12),
    ("{indent 2} one", 12, 12, LESS, "{indent} one", 10, 10),
    ("{indent} a", 9, 9, LESS, "a", 0, 0),
    ("{indent 4} a", 11, 11, MORE, None),
    ("a", 0, 0, LESS, None),
    ("a", 0, 0, L, None),
    ("{justify first} a", 16, 16, MORE, "{justify first indent} a", 23, 23),
    ("", 0, 0, C, "{center} ", 9, 9),
    ("# T", 2, 2, C, "{center} # T", 11, 11),
    ("---", 0, 0, C, None),
    ("::: center", 3, 3, R, None),  # never closed: it isn't a passage, and it isn't text to mark
    ("one two", 1, 3, C, "{center} one two", 10, 12),
    ("one\ntwo", 5, 5, C, "one\n{center} two", 14, 14),
    ("a\nb", 0, 3, C, "::: center\na\nb\n:::", 11, 14),
    ("\na\nb\n\n", 0, 6, C, "\n::: center\na\nb\n:::\n\n", 0, 21),
    ("a\nb\nc", 0, 4, C, "::: center\na\nb\n:::\nc", 11, 19),
    ("a\nb", 0, 3, L, None),
    ("a\nb", 0, 3, LESS, None),
    ("{center} a\nb", 0, 12, R, "::: right\na\nb\n:::", 10, 13),
    ("{center} a\nb", 0, 12, L, "a\nb", 0, 3),
    ("{center} a\nb", 0, 12, F, "::: first\n{center} a\nb\n:::", 19, 22),
    ("::: center\na\nb\n:::", 11, 11, R, "::: right\na\nb\n:::", 10, 10),
    ("::: center\na\n:::", 11, 11, C, "a", 0, 0),
    ("::: center\na\n:::", 11, 11, L, "a", 0, 0),
    ("::: center\na\n:::", 11, 11, F, "::: center first\na\n:::", 17, 17),
    ("::: indent\na\n:::", 11, 11, MORE, "::: indent 2\na\n:::", 13, 13),
    ("::: indent\na\n:::", 11, 11, LESS, "a", 0, 0),
    ("::: center\na\n:::", 3, 3, R, "::: right\na\n:::", 3, 3),
    ("::: center\n{right} a\nb\n:::", 19, 19, J, "::: justify\na\nb\n:::", 12, 12),
    ("::: center\n{right} a\nb\n:::", 21, 21, J, "::: justify\n{right} a\nb\n:::", 22, 22),
    ("a\n::: center\nb\n:::\nc", 0, 14, R, "::: right\na\nb\n:::\nc", 10, 13),
    ("::: center\na\n:::\nb\n::: right\nc\n:::", 11, 30, J, "::: justify\na\nb\nc\n:::", 12, 17),
    ("::: center\n:::", 3, 3, C, "", 0, 0),
    ("one", 1, 1, {"block": "verse"}, "::: verse\none\n:::", 11, 11),
    ("", 0, 0, {"block": "verse"}, "::: verse\n\n:::", 10, 10),
    ("a\nb", 0, 3, {"block": "document"}, "::: document\na\nb\n:::", 13, 16),
    ("::: verse\na\n:::", 10, 10, {"block": "verse"}, "a", 0, 0),
    ("::: verse\na\n:::", 10, 10, {"block": "epigraph"}, "::: epigraph\na\n:::", 13, 13),
    ("::: center\na\n:::", 11, 11, {"block": "verse"}, "::: verse center\na\n:::", 17, 17),
    ("::: verse center\na\n:::", 17, 17, L, "::: verse\na\n:::", 10, 10),
    ("::: verse\na\n:::", 10, 10, C, "::: verse center\na\n:::", 17, 17),
    ("::: verse\na\n:::\n::: document\nb\n:::", 10, 30, C, None),
    ("::: verse\na\n:::\n::: document\nb\n:::", 10, 30, {"block": "epigraph"}, "::: epigraph\na\nb\n:::", 13, 16),
    ("---", 1, 1, {"block": "verse"}, None),
    ("{pagebreak}", 1, 1, C, None),
]


def test_an_alignment_or_indent_action_only_changes_markers():
    code = f"""
      import {{ toggleLayout }} from {json.dumps(FORMAT_JS)};
      const out = {json.dumps([list(t[:4]) for t in LAYOUTS])}.map(([text, from, to, action]) => {{
        const change = toggleLayout(text, from, to, action);
        if (!change) return null;
        const lines = text.split("\\n");
        return [[...lines.slice(0, change.first), ...change.lines, ...lines.slice(change.last + 1)].join("\\n"), change.from, change.to];
      }});
      console.log(JSON.stringify(out));"""
    wrong = [(case, got) for case, got in zip(LAYOUTS, run_node(code)) if got != (None if case[4] is None else list(case[4:]))]
    assert not wrong


def test_what_a_caret_or_selection_has():
    cases = [
        ("one", 0, 0, ["left", False, 0]),
        ("{center first indent 2} a", 25, 25, ["center", True, 2]),
        ("::: right\na\nb\n:::", 10, 10, ["right", False, 0]),
        ("::: right\na\nb\n:::", 3, 3, ["right", False, 0]),
        ("::: right indent\n{center indent} a\n:::", 34, 34, ["center", False, 2]),
        ("{center} a\n\n{center} b", 0, 22, ["center", False, 0]),
        ("{center} a\nb", 0, 12, [None, False, 0]),
        ("{first} a\n{first} b", 0, 19, ["left", True, 0]),
    ]
    code = f"""
      import {{ layoutState }} from {json.dumps(FORMAT_JS)};
      console.log(JSON.stringify({json.dumps([list(c[:3]) for c in cases])}.map(([t, a, b]) => {{ const s = layoutState(t, a, b); return [s.align, Boolean(s.first), s.indent]; }})));"""
    assert run_node(code) == [c[3] for c in cases]


def test_a_markers_words_are_blanked_with_every_offset_kept_in_both():
    texts = ["{right} a right", "::: center\nb\n:::\nc", "x {first} y", "{other} z", "::: other", "  ::: verse  \n{indent 2}", "ñ\n{center} é"]
    code = f"""
      import {{ maskLayout, layoutRanges }} from {json.dumps(FORMAT_JS)};
      console.log(JSON.stringify({json.dumps(texts, ensure_ascii=False)}.map(maskLayout)));"""
    assert run_node(code) == [fmt.mask_layout(t) for t in texts]
    assert fmt.mask_layout("{right} a right") == "        a right"
    assert fmt.mask_layout("::: center\nb\n:::\nc") == "          \nb\n   \nc"
    assert fmt.mask_layout("x {first} y") == "x {first} y"
    for text in texts:
        assert len(fmt.mask_layout(text)) == len(text)


def md(text):
    return "\n".join(fmt.markdown_text(text, words, "* * *")).strip("\n")


def test_markdown_for_lines_and_passages():
    assert md("a\n\nb\n# T\n- x\n> q\n---\n**b** ++u++") == "a\n\nb\n# T\n- x\n> q\n* * *\n**b** <u>u</u>"  # unmarked: as typed
    assert md("x\n{center} y\nz") == 'x\n\n<p align="center">y</p>\n\nz'
    assert md("{center} **b** and *i* _i_ ++u++ [[N|s]]") == '<p align="center"><strong>b</strong> and <em>i</em> <em>i</em> <u>u</u> s</p>'
    assert md("{right} a<b & c") == '<p align="right">a&lt;b &amp; c</p>'
    assert md("{justify first} a") == '<p align="justify">&emsp;a</p>'
    assert md("{first} **a**") == "&emsp;**a**"
    assert md("{indent 2} **a**") == '<div style="margin-left:4em">\n\n**a**\n\n</div>'
    assert md("{center} # T") == '<h1 align="center">T</h1>'
    assert md("{indent} # T") == '<div style="margin-left:2em">\n\n# T\n\n</div>'
    assert md("{center} - x\n{right} > q") == "- x\n\n> q"  # can't be carried
    assert md("{center} ---") == "* * *"
    assert md("::: center\n**b**\nc\n:::") == '<div align="center">\n\n**b**\n\nc\n\n</div>'
    assert md("x\n::: right indent 2\ny\n:::\nz") == 'x\n\n<div align="right" style="margin-left:4em">\n\ny\n\n</div>\n\nz'
    assert md("::: first\n**a**\nb\n:::") == "&emsp;**a**\n\n&emsp;b"
    assert md("::: center first\na\n:::") == '<div align="center">\n\n&emsp;a\n\n</div>'
    assert md("::: center\n{right} a\n:::") == '<div align="center">\n\n<p align="right">a</p>\n\n</div>'
    assert md("::: center\n---\n:::") == '<div align="center">\n\n* * *\n\n</div>'
    assert md("::: center\nnever closed") == "::: center\nnever closed"


def test_bold_really_comes_out_bold_through_a_commonmark_parser():
    markdown_it = pytest.importorskip("markdown_it", reason="markdown-it-py isn't installed: pip install -r requirements-dev.txt")
    render = markdown_it.MarkdownIt("commonmark", {"html": True}).render
    for text in ("{center} a **bold** word", "::: center\na **bold** word\n:::", "::: right indent 2\na **bold** word\n:::", "{indent 2} a **bold** word",
                 "::: first\na **bold** word\n:::", "{first} a **bold** word", "::: center\n{right} a **bold** word\n:::"):
        out = render(md(text))
        assert "<strong>bold</strong>" in out and "**" not in out, (text, out)
    out = render(md("x **y**\n{center} a\nz **w**"))
    assert out.count("<strong>") == 2 and "**" not in out, out


# --- blocks (P3) ---

def test_a_line_of_its_own_goes_where_the_caret_stays_put():
    cases = [
        ("one", 1, 1, "---", "one\n---", 1, 1),
        ("one\ntwo", 1, 5, "---", "one\ntwo\n---", 1, 5),
        ("", 0, 0, "---", "---\n", 4, 4),
        ("a\n\nb", 2, 2, "{pagebreak}", "a\n{pagebreak}\n\nb", 14, 14),
        ("::: center\na\n:::", 3, 3, "---", "---\n::: center\na\n:::", 7, 7),
        ("::: center\na\n:::", 11, 11, "---", "::: center\na\n---\n:::", 11, 11),
        ("::: center\na\n:::", 14, 14, "---", "::: center\na\n:::\n---", 14, 14),
        ("one\ntwo\nthree", 0, 4, "---", "one\n---\ntwo\nthree", 0, 4),
    ]
    code = f"""
      import {{ insertBlockLine }} from {json.dumps(FORMAT_JS)};
      const out = {json.dumps([list(c[:4]) for c in cases])}.map(([text, from, to, added]) => {{
        const c = insertBlockLine(text, from, to, added);
        const lines = text.split("\\n");
        return [[...lines.slice(0, c.first), ...c.lines, ...lines.slice(c.last + 1)].join("\\n"), c.from, c.to];
      }});
      console.log(JSON.stringify(out));"""
    wrong = [(case, got) for case, got in zip(cases, run_node(code)) if got != [case[4], case[5], case[6]]]
    assert not wrong


def test_the_first_paragraph_for_a_drop_cap_in_both():
    cases = [
        ("# T\n> q\n- l\nfirst\nsecond", "first"),
        ("::: epigraph\nquote\n-- A\n:::\nfirst", "first"),
        ("::: verse\nv\n:::\n::: document\nd\n:::\nfirst", "first"),
        ("::: center\nfirst\n:::\nsecond", "first"),
        ("{right} **first** x", ["first"]),
        ("# only a heading", None),
    ]
    code = f"""
      import {{ firstParagraph, parseBlocks }} from {json.dumps(FORMAT_JS)};
      console.log(JSON.stringify({json.dumps([c[0] for c in cases])}.map((t) => firstParagraph(parseBlocks(t)))));"""
    from_js = run_node(code)
    for (text, _), js in zip(cases, from_js):
        assert js == fmt.first_paragraph(fmt.parse_blocks(text)), text
    page = compile_text._body("# T\nfirst\nsecond", "*", drop_cap=True)
    assert '<p class="pr-dropcap">first</p><p>second</p>' in page
    assert "pr-dropcap" not in compile_text._body("# T\nfirst", "*")
    assert '<p class="pr-align-center pr-dropcap">' in compile_text._body("{center} first", "*", drop_cap=True).replace('class="pr-dropcap pr-align-center"', 'class="pr-align-center pr-dropcap"')


def test_a_last_page_break_prints_no_blank_page():
    assert "pr-pagebreak" not in compile_text._body("a\n{pagebreak}", "*")
    assert "pr-pagebreak" in compile_text._body("a\n{pagebreak}\nb", "*")


def test_markdown_for_blocks():
    assert md("para\n{pagebreak}\nnext **b**") == 'para\n\n<div style="break-after: page"></div>\n\nnext **b**'
    assert md("::: epigraph\nThe *quote*.\n-- A **Name**\n:::") == "> The *quote*.\n>\n> — A **Name**"
    assert md("::: epigraph\n— ¿Quién?\n:::") == "> — ¿Quién?"
    assert md("::: document\nA **letter**.\n:::") == '<div style="border:1px solid;padding:1em">\n\nA **letter**.\n\n</div>'
    assert md("::: verse\n  two\n\n- list\n:::") == "&nbsp;&nbsp;two\\\n&nbsp;\\\n\\- list"
    assert md("::: verse\n* a\n+ b\n1) c\n1. d\n# e\n> f\n===\n\tg\n:::") == "\\* a\\\n\\+ b\\\n1\\) c\\\n1\\. d\\\n\\# e\\\n\\> f\\\n\\===\\\n&nbsp;&nbsp;&nbsp;&nbsp;g"
    assert md("::: verse\n*a* b\n:::") == "*a* b"
    assert "".join(fmt.markdown_text("x\n---\ny", words, "<img src=a>", True)) == "x<img src=a>y"
    assert fmt.markdown_text("x\n---\ny", words, "<img src=a>", True) == ["x", "", "<img src=a>", "", "y"]


def test_verse_really_keeps_its_lines_through_a_commonmark_parser():
    markdown_it = pytest.importorskip("markdown_it", reason="markdown-it-py isn't installed: pip install -r requirements-dev.txt")
    render = markdown_it.MarkdownIt("commonmark", {"html": True}).render
    out = render(md("::: verse\n  two\n\n\n- list\n# head\n1. num\n**b**\n:::"))
    assert out.count("<br") == 6 and "<li>" not in out and "<h1>" not in out and "<ol>" not in out and "<strong>b</strong>" in out, out
    assert out.count(" ") == 4, out  # two leading spaces, two blank lines
    out = render(md("para\n{pagebreak}\nnext **b**"))
    assert "<strong>b</strong>" in out and "**" not in out, out
    out = render(md("::: epigraph\nThe *q*.\n-- A **N**\n:::"))
    assert "<blockquote>" in out and "<em>q</em>" in out and "<strong>N</strong>" in out and out.count("<p>") == 2, out
    out = render(md("::: document\nA **b**.\n:::"))
    assert "<strong>b</strong>" in out, out


# --- script spans (P4) ---

S = "{{script:elv|"
# text, from, to, language -> text, from, to; a string: refused, with these words in the reason; None: nothing to do
SCRIPTS = [
    ("one two three", 4, 7, "elv", f"one {S}two}}}} three", 17, 20),
    ("one two", 3, 7, "elv", f"one {S}two}}}}", 3, 20),
    ("two", 1, 1, "elv", f"{S}two}}}}", 14, 14),
    ("two", 3, 3, "elv", f"{S}two}}}}", 16, 16),
    ("two ", 4, 4, "elv", "letters"),
    ("", 0, 0, "elv", "letters"),
    (f"{S}two}}}}", 14, 14, "orc", "{{script:orc|two}}", 14, 14),
    (f"{S}two}}}}", 13, 16, "orc", "{{script:orc|two}}", 13, 16),
    (f"{S}two}}}}", 14, 14, None, "two", 1, 1),
    (f"{S}two}}}}", 13, 16, None, "two", 0, 3),
    (f"a {S}b}}}} c {S}d}}}} e", 0, 39, None, "a b c d e", 0, 9),
    ("two", 1, 1, None, None),
    ("# Title", 0, 7, "elv", f"# {S}Title}}}}", 0, 20),
    ("- item", 0, 6, "elv", f"- {S}item}}}}", 0, 19),
    ("{center} a b", 9, 12, "elv", f"{{center}} {S}a b}}}}", 22, 25),
    ("{center} a", 3, 3, "elv", "letters"),
    ("[[Name]]", 4, 4, "elv", "letters"),
    ("a [[Name]] b", 0, 12, "elv", "link"),
    ("a **b** c", 0, 9, "elv", "formatting"),
    ("**a** b", 3, 7, "elv", "formatting"),
    ("**abc**", 2, 5, "elv", f"**{S}abc}}}}**", 15, 18),
    ("a{b", 0, 3, "elv", "can't hold"),
    ("a]b", 0, 3, "elv", "can't hold"),
    ("a|b", 0, 3, "elv", "can't hold"),
    (f"x {S}y}}}} z", 0, 20, "elv", "link"),
    ("one\ntwo", 0, 7, "elv", f"{S}one}}}}\n{S}two}}}}", 13, 35),
    (f"{S}one}}}}\n{S}two}}}}", 13, 35, "orc", "{{script:orc|one}}\n{{script:orc|two}}", 13, 35),
    (f"{S}one}}}}\n{S}two}}}}", 13, 35, None, "one\ntwo", 0, 7),
    ("::: verse\none\n:::", 0, 17, "elv", f"::: verse\n{S}one}}}}\n:::", 0, 32),
    ("one\n---\n\ntwo", 0, 12, "elv", f"{S}one}}}}\n---\n\n{S}two}}}}", 13, 40),
    ("---", 0, 3, "elv", None),
    ("ñandú sí", 2, 2, "elv", f"{S}ñandú}}}} sí", 15, 15),
]


def test_a_script_only_adds_or_removes_markers_or_refuses_in_words():
    code = f"""
      import {{ scriptChange }} from {json.dumps(FORMAT_JS)};
      const out = {json.dumps([list(t[:4]) for t in SCRIPTS], ensure_ascii=False)}.map(([text, from, to, language]) => {{
        const change = scriptChange(text, from, to, language);
        if (!change) return null;
        if (change.refused) return change.refused;
        const lines = text.split("\\n");
        return [[...lines.slice(0, change.first), ...change.lines, ...lines.slice(change.last + 1)].join("\\n"), change.from, change.to];
      }});
      console.log(JSON.stringify(out));"""
    wrong = []
    for case, got in zip(SCRIPTS, run_node(code)):
        want = case[4:]
        if want[0] is None:
            good = got is None
        elif len(want) == 1:
            good = isinstance(got, str) and want[0] in got
        else:
            good = got == list(want)
        if not good:
            wrong.append((case, got))
    assert not wrong


def test_a_span_is_one_object_to_the_other_buttons():
    code = f"""
      import {{ toggleText, scriptAt }} from {json.dumps(FORMAT_JS)};
      const one = "a {S}xyz}}}} b";
      const c = toggleText(one, 17, 17, "b");
      console.log(JSON.stringify([c.lines[0], scriptAt(one, 17, 17), scriptAt(one, 0, 0)]));"""
    assert run_node(code) == [f"a **{S}xyz}}}}** b", "elv", ""]


def test_a_spans_markers_are_blanked_and_its_letters_kept_in_both():
    texts = [f"a {S}lumen ar}}}} b", f"{{right}} {S}x}}}}", f"{S}a}}b}}}}"]
    code = f"""
      import {{ maskLayout }} from {json.dumps(FORMAT_JS)};
      console.log(JSON.stringify({json.dumps(texts)}.map(maskLayout)));"""
    assert run_node(code) == [fmt.mask_layout(t) for t in texts]
    masked = fmt.mask_layout(texts[0])
    assert "lumen ar" in masked and "{{" not in masked and "elv" not in masked and len(masked) == len(texts[0])


def test_scripts_in_markdown_are_their_latin_letters():
    class Words:
        def __call__(self, raw):
            return manuscript_links.flatten(raw)

        def title(self, language):
            return 'The "Elder" Tongue' if language == "elv" else ""
    written = Words()
    text = fmt.markdown_line(f"a {S}x*y*<z{chr(125)}{chr(125)} b", written)
    assert text == 'a <span title="Written in The &quot;Elder&quot; Tongue">x\\*y\\*&lt;z</span> b'
    assert fmt.markdown_line("{{script:gone|x}}", written) == "x"
    assert "\n".join(fmt.markdown_text(f"{{center}} {S}x*y*{chr(125)}{chr(125)}", written, "*")).strip() == '<p align="center"><span title="Written in The &quot;Elder&quot; Tongue">x*y*</span></p>'
    assert fmt.scripts_used(f"{S}a{chr(125)}{chr(125)} [[{S}b{chr(125)}{chr(125)}]] {{{{script:orc|c}}}}") == {"elv", "orc"}


def test_a_script_span_prints_its_letters_until_it_is_drawn():
    page = compile_text._body(f"a {S}x&y{chr(125)}{chr(125)}", "*")
    assert '<span class="pr-script" data-language="elv" data-letters="x&amp;y">x&amp;y</span>' in page


# --- smart punctuation (P5) ---

# language, text -> the text as Reading mode, print and Markdown all read it
SMART = [
    ("en", '"Word" and \'word\'', "“Word” and ‘word’"),
    ("", '"Word"', "“Word”"),
    ("es", '"Palabra" \'otra\'', "“Palabra” ‘otra’"),
    ("es-ES", '"Palabra" \'otra\'', "“Palabra” ‘otra’"),
    ("es-MX", '"Palabra" \'otra\'', "“Palabra” ‘otra’"),
    ("ES", '"Palabra"', "“Palabra”"),
    ("es", "«typed» stays", "«typed» stays"),
    ("fr", '"mot"', "“mot”"),
    ("it", '"parola"', "“parola”"),
    ("ca", '"paraula"', "“paraula”"),
    ("pt", '"palavra"', "“palavra”"),
    ("pt-BR", '"palavra"', "“palavra”"),
    ("pt-PT", '"palavra"', "“palavra”"),
    ("de", '"Wort" \'Wort\'', "„Wort“ ‚Wort‘"),
    ("en", "it's don't", "it’s don’t"),
    ("de", "it's", "it’s"),
    ("es", '"Espera--"', "“Espera—”"),
    ("es", '¿"Qué"?', "¿“Qué”?"),
    ("es", '¡"Ya"!', "¡“Ya”!"),
    ("en", '("word")', "(“word”)"),
    ("en", '—"word"—', "—“word”—"),
    ("en", 'a--b---c', "a—b—c"),
    ("en", "a----b", "a----b"),
    ("en", "wait...", "wait…"),
    ("en", "wait....", "wait...."),
    ("en", "a --> b <-- c", "a --> b <-- c"),
    ("en", '"\'nested\'"', "“‘nested’”"),
    ("en", '"**word**"', "“word”"),
    ("en", '**"word"**', "“word”"),
    ("en", '"a *b* c"', "“a b c”"),
    ("en", '> "word"', "“word”"),
    ('en', '>"word"', "“word”"),
    ("en", '- "word"', "“word”"),
    ("en", '# "word"', "“word”"),
    ("en", '"[[Name|shown]]"', "“shown”"),
    ("en", "[[Name|it's]]", "it’s"),
]


def smart_words(raw):
    return manuscript_links.flatten(raw)


def plain_of(nodes):
    out = []
    for node in nodes:
        if isinstance(node, str):
            out.append(node)
        elif node["k"] == "link":
            out.append(node.get("text", smart_words(node["raw"])))
        elif node["k"] == "script":
            out.append(node["letters"])
        else:
            out.append(plain_of(node["kids"]))
    return "".join(out)


def block_text(block):
    if block["k"] == "list":
        return "".join(plain_of(i["kids"]) for i in block["items"])
    return plain_of(block["kids"])


@pytest.mark.parametrize("language,text,expected", SMART, ids=[f"{c[0]}:{c[1][:20]}" for c in SMART])
def test_smart_punctuation_on_the_server(language, text, expected):
    blocks = fmt.smart_blocks(fmt.parse_blocks(text), language, smart_words)
    assert block_text(blocks[0]) == expected


def test_smart_punctuation_on_the_page_is_the_same():
    code = f"""
      import {{ parseBlocks, smartBlocks }} from {json.dumps(FORMAT_JS)};
      import {{ flatten }} from {json.dumps((ROOT / "app/static/js/manuscript/links.js").as_uri())};
      const cases = {json.dumps([c[:2] for c in SMART], ensure_ascii=False)};
      console.log(JSON.stringify(cases.map(([language, text]) => smartBlocks(parseBlocks(text), language, (raw) => flatten(raw)))));"""
    assert run_node(code) == [fmt.smart_blocks(fmt.parse_blocks(c[1]), c[0], smart_words) for c in SMART]


class SmartWords:
    def __init__(self, language):
        self.language = language
        self.smart = lambda nodes: fmt.smart_nodes(nodes, language, self)

    def __call__(self, raw):
        return manuscript_links.flatten(raw)


def smart_print(language, text):
    return compile_text._body(text, "*", SmartWords(language))


def test_print_and_markdown_read_it_the_same_way():
    words = SmartWords("es")
    assert '<p>“a” <strong>“b”</strong></p>' in smart_print("es", '"a" **"b"**')
    assert "\n".join(fmt.markdown_text('"a" **"b"**', words, "*")) == '“a” **“b”**'
    # After a line's prefix, as Reading mode and print read it.
    assert "\n".join(fmt.markdown_text('>"word"', words, "*")) == ">“word”"
    assert '<blockquote>“word”</blockquote>' in smart_print("es", '>"word"')
    assert "\n".join(fmt.markdown_text('- "word"', words, "*")) == "- “word”"
    assert "\n".join(fmt.markdown_text('# "word"', words, "*")) == "# “word”"
    assert "\n".join(fmt.markdown_text('{center} "word"', words, "*")).strip() == '<p align="center">“word”</p>'
    assert '<p class="pr-align-center">“word”</p>' in smart_print("es", '{center} "word"')
    assert "“a”" in "\n".join(fmt.markdown_text('::: verse\n"a"\n:::', words, "*"))
    assert "“a”" in "\n".join(fmt.markdown_text('::: epigraph\n"a"\n-- "b"\n:::', words, "*"))
    assert "— “b”" in "\n".join(fmt.markdown_text('::: epigraph\n"a"\n-- "b"\n:::', words, "*"))
    assert '<p class="pr-by">— “b”</p>' in smart_print("es", '::: epigraph\n"a"\n-- "b"\n:::')


def test_a_spans_letters_and_the_text_itself_never_change():
    words = SmartWords("es")
    span = '{{script:elv|it\'s "a"}}'.replace('"', "x")
    assert fmt.markdown_line(f'"{span}"', words).count("{") == 0
    blocks = fmt.smart_blocks(fmt.parse_blocks(f'"{span}"'), "es", smart_words)
    script = blocks[0]["kids"][1]
    assert script == {"k": "script", "language": "elv", "letters": "it's xax"}
    assert blocks[0]["kids"][0] == "“" and blocks[0]["kids"][2] == "”"
    # Without the setting, not one character differs from before.
    plain = lambda raw: manuscript_links.flatten(raw)  # noqa: E731
    assert "\n".join(fmt.markdown_text('"a" it\'s -- wait...', plain, "*")) == '"a" it\'s -- wait...'
    assert compile_text._body('"a" it\'s -- wait...', "*") == '<p>&quot;a&quot; it&#x27;s -- wait...</p>'


def test_a_quote_inside_markdown_comes_out_through_a_commonmark_parser():
    markdown_it = pytest.importorskip("markdown_it", reason="markdown-it-py isn't installed: pip install -r requirements-dev.txt")
    render = markdown_it.MarkdownIt("commonmark", {"html": True}).render
    words = SmartWords("es")
    out = render("\n".join(fmt.markdown_text('"**a**" {{script:e|b}}\n{center} "**c**"', words, "*")))
    assert "“<strong>a</strong>”" in out and "“<strong>c</strong>”" in out, out


# Every Spanish tag reads the same, in print and Markdown; e5_format checks Reading mode for
# the same tags, through the Language menu. No language uses « » (the user's decision, P6).
SPANISH_TEXT = '"Palabra" y \'otra\' ¿"Qué"? ¡"Ya"! "Espera--" it\'s...'
SPANISH_SHOWN = "“Palabra” y ‘otra’ ¿“Qué”? ¡“Ya”! “Espera—” it’s…"


@pytest.mark.parametrize("tag", ["es", "es-ES", "es-MX", "ES-mx", "es-419"])
def test_every_spanish_tag_reads_like_english_in_print_and_markdown(tag):
    words = SmartWords(tag)
    assert smart_print(tag, SPANISH_TEXT) == f"<p>{SPANISH_SHOWN}</p>"
    assert "\n".join(fmt.markdown_text(SPANISH_TEXT, words, "*")) == SPANISH_SHOWN
    assert smart_print(tag, SPANISH_TEXT) == smart_print("en", SPANISH_TEXT)


def test_no_language_gets_guillemets_in_either_twin():
    tags = ["", "en", "en-GB", "es", "es-ES", "es-MX", "ca", "fr", "it", "pt", "pt-BR", "pt-PT", "nl", "de"]
    text = '"a" \'b\''
    code = f"""
      import {{ parseBlocks, smartBlocks }} from {json.dumps(FORMAT_JS)};
      console.log(JSON.stringify({json.dumps(tags)}.map((tag) => smartBlocks(parseBlocks({json.dumps(text)}), tag, (raw) => raw)[0].kids[0])));"""
    want = ["„a“ ‚b‘" if tag == "de" else "“a” ‘b’" for tag in tags]
    assert run_node(code) == want
    assert [fmt.smart_blocks(fmt.parse_blocks(text), tag, smart_words)[0]["kids"][0] for tag in tags] == want
