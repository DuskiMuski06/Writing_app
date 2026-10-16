"""Explicit links in chapter text (manuscript, M3): one table of cases, checked
against app/manuscript_links.py and, under Node, static/js/manuscript/links.js,
so the server (backlinks, export) and the page read every link the same way.
Synthetic names only."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import manuscript_links as links

LINKS_JS = (Path(__file__).resolve().parents[1] / "app/static/js/manuscript/links.js").as_uri()

WORLD = {
    "cards": [
        {"id": "c-varn", "title": "Varn", "aliases": ["the Old Man"]},
        {"id": "c-varn-city", "title": "Varn City", "aliases": []},
        {"id": "c-kel-1", "title": "Kel", "aliases": []},
        {"id": "c-kel-2", "title": "kél", "aliases": []},      # same name, ignoring case and accents
        {"id": "c-dock", "title": "Dockside", "aliases": ["Port", "Varn"]},  # an alias equal to another's title
        {"id": "c-harbour", "title": "Harbour", "aliases": ["Port"]},        # a shared alias
        {"id": "c-ember", "title": "Ember", "aliases": []},
    ],
    "chapters": [
        {"id": "ch-1", "title": "Ember"},       # a chapter named like a card
        {"id": "ch-2", "title": "The Crossing"},
        {"id": "ch-3", "title": ""},            # untitled
        {"id": "ch-4", "title": "Twice"},
        {"id": "ch-5", "title": "twice"},       # a duplicate title
    ],
    "tags": ["Magic", "magic", "Sea Folk"],
}

# text -> [[kind, name, id, shown, state, [[kind, id], ...]], ...]
CASES = [
    ["[[Varn]]", [["any", "Varn", "", "", "ok", [["card", "c-varn"]]]]],              # a title beats an alias
    ["[[  varn  ]]", [["any", "varn", "", "", "ok", [["card", "c-varn"]]]]],
    ["[[the old man|him]]", [["any", "the old man", "", "him", "ok", [["card", "c-varn"]]]]],
    ["[[Varn City]] and [[Varn]]", [["any", "Varn City", "", "", "ok", [["card", "c-varn-city"]]],
                                    ["any", "Varn", "", "", "ok", [["card", "c-varn"]]]]],
    ["[[KEL]]", [["any", "KEL", "", "", "ambiguous", [["card", "c-kel-1"], ["card", "c-kel-2"]]]]],
    ["[[Port]]", [["any", "Port", "", "", "ambiguous", [["card", "c-dock"], ["card", "c-harbour"]]]]],
    ["[[Ember]]", [["any", "Ember", "", "", "ambiguous", [["card", "c-ember"], ["chapter", "ch-1"]]]]],
    ["[[card:Ember]]", [["card", "Ember", "", "", "ok", [["card", "c-ember"]]]]],
    ["[[Chapter: ember|the fire]]", [["chapter", "ember", "", "the fire", "ok", [["chapter", "ch-1"]]]]],
    ["[[the crossing]]", [["any", "the crossing", "", "", "ok", [["chapter", "ch-2"]]]]],
    ["[[Twice]]", [["any", "Twice", "", "", "ambiguous", [["chapter", "ch-4"], ["chapter", "ch-5"]]]]],
    ["[[chapter:@ch-3|Chapter 3]]", [["chapter", "", "ch-3", "Chapter 3", "ok", [["chapter", "ch-3"]]]]],
    ["[[card:@c-kel-2|Kel]]", [["card", "", "c-kel-2", "Kel", "ok", [["card", "c-kel-2"]]]]],
    ["[[card:@gone|Someone]]", [["card", "", "gone", "Someone", "missing", []]]],
    ["[[chapter:@c-varn]]", [["chapter", "", "c-varn", "", "missing", []]]],         # a card's id isn't a chapter
    ["[[Nobody]]", [["any", "Nobody", "", "", "missing", []]]],
    ["[[card:The Crossing]]", [["card", "The Crossing", "", "", "missing", []]]],
    ["[[#magic]] [[# Sea folk ]] [[#Nothing]]", [["tag", "magic", "", "", "ok", [["tag", "Magic"]]],
                                               ["tag", "Sea folk", "", "", "ok", [["tag", "Sea Folk"]]],
                                               ["tag", "Nothing", "", "", "missing", []]]],
    ["[[@c-varn]]", [["any", "@c-varn", "", "", "missing", []]]],                    # ids need a prefix
    ["[[Varn|a|b]]", [["any", "Varn", "", "a|b", "ok", [["card", "c-varn"]]]]],       # the first bar starts the shown text
    ["[[Varn|]]", [["any", "Varn", "", "", "ok", [["card", "c-varn"]]]]],
    ["[[]] [[ ]] [[|x]] [[#]] [[card:@]] [[card:]]", []],                             # empty: not links
    ["[[[Varn]]]", [["any", "Varn", "", "", "ok", [["card", "c-varn"]]]]],
    ["[[Va\nrn]] [Varn] [[Varn]", []],                                                 # broken across a line, or half-closed
    ["[[" + "x" * 200 + "]]", [["any", "x" * 200, "", "", "missing", []]]],
    ["[[" + "x" * 201 + "]]", []],                                                     # too long to be a link
    ["¿[[Kél|él]]? ¡sí!", [["any", "Kél", "", "él", "ambiguous", [["card", "c-kel-1"], ["card", "c-kel-2"]]]]],
    ["[[ Varn﻿]]", [["any", "Varn", "", "", "ok", [["card", "c-varn"]]]]],  # trimmed as JS trims
]

FLATTEN = [
    ["He said [[Varn|the man]] was [[Varn City]].", "He said the man was Varn City."],
    ["[[#Magic]], [[chapter:@ch-3|Chapter 3]], [[card:@c-kel-2]], [[chapter:@nope]]", "Magic, Chapter 3, kél, nope"],
    ["Not links: [[]] [x] [[a\nb]]", "Not links: [[]] [x] [[a\nb]]"],
]


def resolver():
    return links.LinkResolver(WORLD["cards"], WORLD["chapters"], WORLD["tags"])


def python_rows(text):
    r = resolver()
    rows = []
    for link in links.parse_links(text):
        found = r.resolve(link)
        rows.append([link.kind, link.name, link.id, link.shown, found["state"], [[t["kind"], t["id"]] for t in found["targets"]]])
    return rows


def label(kind, link_id):
    return {"card": {c["id"]: c["title"] for c in WORLD["cards"]}, "chapter": {}}.get(kind, {}).get(link_id, "")


def test_links_in_python():
    wrong = [(text, python_rows(text), expect) for text, expect in CASES if python_rows(text) != expect]
    assert not wrong


def test_offsets_and_raw_text():
    text = "Ab [[Varn|him]] cd [[#Magic]]."
    found = links.parse_links(text)
    assert [(l.start, l.end, l.raw) for l in found] == [(3, 15, "[[Varn|him]]"), (19, 29, "[[#Magic]]")]
    assert all(text[l.start:l.end] == l.raw for l in found)


def test_flatten_in_python():
    assert [links.flatten(text, label) for text, _ in FLATTEN] == [expect for _, expect in FLATTEN]
    assert links.flatten("[[card:@c-varn]]") == "c-varn"  # no label: the id, never nothing


def run_node(code):
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_links_are_the_same_in_javascript():
    code = (f"import {{ LinkResolver, parseLinks, flatten }} from {json.dumps(LINKS_JS)};\n"
            f"const world = {json.dumps(WORLD)};\n"
            f"const cases = {json.dumps(CASES)};\n"
            f"const flat = {json.dumps(FLATTEN)};\n"
            "const r = new LinkResolver(world);\n"
            "const titles = Object.fromEntries(world.cards.map((c) => [c.id, c.title]));\n"
            "const label = (kind, id) => (kind === 'card' ? titles[id] || '' : '');\n"
            "console.log(JSON.stringify({\n"
            "  rows: cases.map(([text]) => parseLinks(text).map((l) => { const f = r.resolve(l);"
            "    return [l.kind, l.name, l.id, l.shown, f.state, f.targets.map((t) => [t.kind, t.id])]; })),\n"
            "  offsets: parseLinks('Ab [[Varn|him]] cd [[#Magic]].').map((l) => [l.start, l.end, l.raw]),\n"
            "  flat: flat.map(([text]) => flatten(text, label)),\n"
            "}));")
    from_js = run_node(code)
    assert from_js["rows"] == [python_rows(text) for text, _ in CASES] == [expect for _, expect in CASES]
    assert from_js["offsets"] == [[3, 15, "[[Varn|him]]"], [19, 29, "[[#Magic]]"]]
    assert from_js["flat"] == [expect for _, expect in FLATTEN]


def test_the_picker_inserts_the_shortest_link_that_reaches_only_its_target():
    # Only the page inserts links, so this rule lives in links.js alone.
    picks = [
        [{"kind": "card", "id": "c-varn"}, "", "[[Varn]]"],
        [{"kind": "card", "id": "c-varn"}, "the old man", "[[the Old Man]]"],           # the alias typed, when it reaches only it
        [{"kind": "card", "id": "c-dock"}, "", "[[Dockside]]"],
        [{"kind": "card", "id": "c-dock"}, "Port", "[[Dockside]]"],                     # a shared alias: the title instead
        [{"kind": "card", "id": "c-dock"}, "Varn", "[[Dockside]]"],                     # "Varn" is another card's title
        [{"kind": "card", "id": "c-ember"}, "", "[[card:Ember]]"],                      # a chapter has the name too
        [{"kind": "chapter", "id": "ch-1"}, "", "[[chapter:Ember]]"],
        [{"kind": "chapter", "id": "ch-2"}, "", "[[The Crossing]]"],
        [{"kind": "card", "id": "c-kel-1"}, "", "[[card:@c-kel-1|Kel]]"],               # two cards: the id form
        [{"kind": "chapter", "id": "ch-4"}, "", "[[chapter:@ch-4|Twice]]"],
        [{"kind": "chapter", "id": "ch-3", "label": "Chapter 3"}, "", "[[chapter:@ch-3|Chapter 3]]"],  # untitled
        [{"kind": "tag", "id": "Magic"}, "", "[[#Magic]]"],
    ]
    code = (f"import {{ LinkResolver, parseLinks }} from {json.dumps(LINKS_JS)};\n"
            f"const r = new LinkResolver({json.dumps(WORLD)});\n"
            f"const picks = {json.dumps(picks)};\n"
            "console.log(JSON.stringify(picks.map(([target, typed]) => {\n"
            "  const text = r.linkTo(target, typed);\n"
            "  const found = r.resolve(parseLinks(text)[0]);\n"
            "  return [text, found.state, found.targets[0]?.id ?? null];\n"
            "})));")
    got = run_node(code)
    assert [g[0] for g in got] == [p[2] for p in picks]
    assert all(state == "ok" and found == pick[0]["id"] for (_, state, found), pick in zip(got, picks))  # each reaches its target
    # The server's twin (used when a rename updates links) writes the same.
    r = resolver()
    assert [r.link_to(t["kind"], t["id"], typed, t.get("label", "")) for t, typed, _ in picks] == [p[2] for p in picks]


def test_a_link_keeps_its_words_when_pointed_elsewhere():
    r = resolver()
    assert r.link_to("card", "c-varn", words="Varn") == "[[Varn]]"               # the same words: nothing added
    assert r.link_to("card", "c-varn", words="the old one") == "[[Varn|the old one]]"
    assert r.link_to("card", "c-kel-1", words="Kel") == "[[card:@c-kel-1|Kel]]"
    assert r.link_to("card", "c-varn", words="a [b]|c") == "[[Varn|a  b  c]]"    # brackets and bars can't be in a link
