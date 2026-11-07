"""The manuscript in the planner and out of it (M5): a plan's chapters compiled
in order (Markdown and a printable page), each plan's manuscript in the world
zip, the cards each chapter's text names (the Matrix's written), text without a
chapter exported, and older plans reading the new setting with its default.
Synthetic filler only, in throwaway folders."""

import io
import json
import zipfile

from app.storage import paths


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def card(client, world, title, type_="character", **extra):
    made = client.post(api(world, "/cards"), json={"type": type_, "title": title}).json()
    if extra:
        made = client.patch(api(world, f"/cards/{made['id']}"), json=extra).json()
    return made["id"]


def plan(client, world, titles, title="The Book"):
    made = client.post(api(world, "/documents"), json={"kind": "plan", "title": title}).json()
    return made["id"], [client.post(api(world, f"/documents/{made['id']}/chapters"), json={"title": t}).json()["chapter_id"] for t in titles]


def write(client, world, plan_id, chapter, text):
    url = api(world, f"/documents/{plan_id}/chapters/{chapter}/text")
    current = client.get(url).json()
    assert client.put(url, json={"text": text, "base_revision": current["revision"]}).status_code == 200


def compiled(client, world, plan_id, **params):
    got = client.get(api(world, f"/export/manuscript/{plan_id}"), params=params)
    assert got.status_code == 200, got.text
    return got


def test_a_plan_compiles_in_order_with_titles_breaks_and_links_as_words(client, world):
    varn = card(client, world, "Varn")
    p, (one, two, three) = plan(client, world, ["The Crossing", "", "Third"])
    write(client, world, p, three, "Last words.")
    write(client, world, p, one, f"Kaveroli [[Varn|he]] said.\n---\nThen [[card:@{varn}]] and [[#Sea]] and [[Third]].\r\n**Bold** stays.")
    got = compiled(client, world, p)
    assert got.headers["content-type"].startswith("text/markdown")
    assert "The Book manuscript.md" in got.headers["content-disposition"]
    assert got.text == ("# The Book\n\n## Chapter 1: The Crossing\n\nKaveroli he said.\n* * *\nThen Varn and Sea and Third.\n**Bold** stays.\n\n"
                        "## Chapter 3: Third\n\nLast words.\n")  # chapter 2 has no text: left out
    bare = compiled(client, world, p, titles="false", scene_break="~", empty="true").text
    assert bare == "# The Book\n\nKaveroli he said.\n~\nThen Varn and Sea and Third.\n**Bold** stays.\n\nLast words.\n"  # an empty chapter without a title adds nothing
    with_empty = compiled(client, world, p, empty="true").text
    assert "## Chapter 2\n" in with_empty and with_empty.index("Chapter 2") < with_empty.index("Chapter 3")


def test_compiling_is_refused_when_nothing_is_written_or_the_marker_is_long(client, world):
    p, (one,) = plan(client, world, ["One"])
    refused = client.get(api(world, f"/export/manuscript/{p}"))
    assert refused.status_code == 422 and "No chapter" in refused.json()["detail"]
    write(client, world, p, one, "Text.")
    assert client.get(api(world, f"/export/manuscript/{p}"), params={"scene_break": "x" * 21}).status_code == 422
    summary = client.get(api(world, f"/export/manuscript/{p}/summary")).json()
    assert summary == {"chapters": 1, "words": 1, "total": 1}
    timeline = client.post(api(world, "/documents"), json={"kind": "timeline", "title": "T"}).json()["id"]
    assert client.get(api(world, f"/export/manuscript/{timeline}")).status_code == 422


def test_the_printed_manuscript_starts_each_chapter_on_a_page_and_escapes_everything(client, world):
    p, (one, two) = plan(client, world, ["One", "Two"])
    write(client, world, p, one, "# A heading\n<script>alert(1)</script> and **bold** and *it*\n***\n> quoted\n- a\n- b")
    write(client, world, p, two, "Second.")
    page = client.get(f"/worlds/{world['id']}/print/manuscript/{p}", params={"scene_break": "§"}).text
    assert page.count('class="pr-ms-chapter"') == 2 and "<h2>Chapter 1: One</h2>" in page
    assert "<script>alert" not in page and "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "<strong>bold</strong>" in page and "<em>it</em>" in page and "<h3>A heading</h3>" in page
    assert '<p class="pr-break" role="separator" aria-label="Scene break">§</p>' in page
    assert "<blockquote>quoted</blockquote>" in page and "<ul><li>a</li><li>b</li></ul>" in page
    assert '<h2>Chapter' not in client.get(f"/worlds/{world['id']}/print/manuscript/{p}", params={"titles": "false"}).text


def test_the_world_zip_holds_each_plans_manuscript(client, world):
    p, (one,) = plan(client, world, ["One"])
    plan(client, world, ["Unwritten"], title="Empty plan")
    write(client, world, p, one, "Kaveroli [[Nobody|someone]].")
    got = client.get("/api/export/markdown", params={"world": world["id"]})
    with zipfile.ZipFile(io.BytesIO(got.content)) as archive:
        names = archive.namelist()
        manuscripts = [n for n in names if "/Manuscripts/" in n]
        assert manuscripts == [next(n for n in names if n.endswith("/Manuscripts/The Book.md"))]  # the empty plan has none
        assert archive.read(manuscripts[0]).decode("utf-8") == "# The Book\n\n## Chapter 1: One\n\nKaveroli someone.\n"
        readme = archive.read(next(n for n in names if n.endswith("/README.md"))).decode("utf-8")
        assert "## Manuscripts (1)" in readme and "(<Manuscripts/The Book.md>)" in readme


def test_the_cards_each_chapter_names_for_the_matrix(client, world):
    varn = card(client, world, "Varn")
    kel = card(client, world, "Kel")
    p, (one, two) = plan(client, world, ["One", "Two"])
    write(client, world, p, one, "Kel waits. [[Varn|him]] and Varn and varn.")
    answer = client.get(api(world, f"/documents/{p}/manuscript"), params={"cards": "true"}).json()
    assert set(answer["cards"]) == {one}  # chapter two has no text
    assert answer["cards"][one][varn] == {"count": 2, "links": 1, "names": 1, "at": 11, "length": 12}
    assert answer["cards"][one][kel] == {"count": 1, "links": 0, "names": 1, "at": 0, "length": 3}
    assert "cards" not in client.get(api(world, f"/documents/{p}/manuscript")).json()


def test_text_without_a_chapter_can_be_exported(client, world):
    p, (one,) = plan(client, world, ["One"])
    folder = paths.plan_manuscript_dir(world["id"], p)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "gone12345.json").write_text(json.dumps({"format": 1, "plan_id": p, "chapter_id": "gone12345", "text": "Left ¿behind?",
                                                       "revision": 1}), encoding="utf-8")
    got = client.get(api(world, f"/manuscript/orphans/{p}/gone12345/text"))
    assert got.status_code == 200 and got.content.decode("utf-8") == "Left ¿behind?"
    assert client.get(api(world, f"/manuscript/orphans/{p}/{one}/text")).status_code == 404  # it has its chapter


def test_an_older_plan_loads_unchanged_and_takes_the_matrixs_written_setting(client, world):
    p, _ = plan(client, world, ["One"])
    assert client.get(api(world, f"/documents/{p}")).json()["data"]["matrix_written"] is True  # a new plan: on
    target = paths.document_file(world["id"], p)
    data = json.loads(target.read_text(encoding="utf-8"))
    data["data"].pop("matrix_written", None)
    target.write_text(json.dumps(data), encoding="utf-8")
    older = client.get(api(world, f"/documents/{p}")).json()["data"]
    assert "matrix_written" not in older and older["chapters"]  # as it was (the page reads it as on)
    assert client.patch(api(world, f"/documents/{p}"), json={"data": {"matrix_written": False}}).json()["data"]["matrix_written"] is False


# --- blocks (P3): the drop cap and the ornament, on disk and out of it ---

def picture(client, world, card_id):
    from PIL import Image
    buffer = io.BytesIO()
    Image.new("RGB", (8, 4), (10, 20, 30)).save(buffer, "PNG")
    made = client.post(api(world, f"/cards/{card_id}/images"), files={"file": ("mark.png", buffer.getvalue(), "image/png")})
    assert made.status_code in (200, 201), made.text
    return made.json()["id"]


def set_ornament(client, world, plan_id, card_id, image_id, scale=2):
    got = client.patch(api(world, f"/documents/{plan_id}"), json={"data": {"ornament": {"card_id": card_id, "image_id": image_id, "scale": scale}}})
    assert got.status_code == 200, got.text
    return got.json()


def test_the_drop_cap_is_saved_with_the_chapter_and_a_version_restores_it(client, world):
    p, [one] = plan(client, world, ["One"])
    url = api(world, f"/documents/{p}/chapters/{one}/text")
    write(client, world, p, one, "First.")
    assert client.get(url).json()["drop_cap"] is False
    current = client.get(url).json()
    assert client.put(url, json={"text": "First.", "base_revision": current["revision"], "drop_cap": True}).status_code == 200
    assert client.get(url).json()["drop_cap"] is True
    assert client.get(url).json()["text"] == "First."
    printed = client.get(f"/worlds/{world['id']}/print/manuscript/{p}").text
    assert '<p class="pr-dropcap">First.</p>' in printed
    assert "First." in compiled(client, world, p).text and "pr-dropcap" not in compiled(client, world, p).text
    # A save that doesn't mention it leaves it alone.
    current = client.get(url).json()
    assert client.put(url, json={"text": "First, changed.", "base_revision": current["revision"]}).status_code == 200
    assert client.get(url).json()["drop_cap"] is True
    listed = client.get(api(world, f"/history/chapter/{p}/{one}")).json()["versions"]
    assert listed


def test_chapters_and_plans_from_before_load_with_the_new_settings_off(client, world):
    p, [one] = plan(client, world, ["One"])
    write(client, world, p, one, "First.")
    path = paths.chapter_text_file(world["id"], p, one)
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("drop_cap", None)
    path.write_text(json.dumps(data), encoding="utf-8")
    assert client.get(api(world, f"/documents/{p}/chapters/{one}/text")).json()["drop_cap"] is False
    doc = client.get(api(world, f"/documents/{p}")).json()
    assert not doc["data"].get("ornament")
    assert compiled(client, world, p).text.endswith("First.\n")


def test_an_ornament_is_a_reference_and_its_absence_is_never_an_error(client, world):
    holder = card(client, world, "Holder")
    image = picture(client, world, holder)
    p, [one] = plan(client, world, ["One"])
    write(client, world, p, one, "One.\n---\nTwo.")
    set_ornament(client, world, p, holder, image, 3)
    page = client.get(f"/worlds/{world['id']}/print/manuscript/{p}").text
    assert 'class="pr-ornament"' in page and 'width="24" height="12"' in page
    assert "pr-ornament" not in client.get(f"/worlds/{world['id']}/print/manuscript/{p}", params={"ornament": "false"}).text
    assert "* * *" in compiled(client, world, p).text and "<img" not in compiled(client, world, p).text
    assert client.get(api(world, f"/export/manuscript/{p}/summary")).json()["ornament"] == {"set": True, "found": True}
    # A scale that isn't whole, or out of range, is refused and changes nothing.
    assert client.patch(api(world, f"/documents/{p}"), json={"data": {"ornament": {"card_id": holder, "image_id": image, "scale": 9}}}).status_code == 422
    assert client.get(api(world, f"/documents/{p}")).json()["data"]["ornament"]["scale"] == 3
    # The card gone: the text marker, and the summary says so.
    assert client.delete(api(world, f"/cards/{holder}")).status_code in (200, 204)
    page = client.get(f"/worlds/{world['id']}/print/manuscript/{p}")
    assert page.status_code == 200 and "pr-ornament" not in page.text and "* * *" in page.text
    assert client.get(api(world, f"/export/manuscript/{p}/summary")).json()["ornament"] == {"set": True, "found": False}
    # Taken off again.
    assert client.patch(api(world, f"/documents/{p}"), json={"data": {"ornament": None}}).status_code == 200
    assert "ornament" not in client.get(api(world, f"/export/manuscript/{p}/summary")).json()


def zip_of(client, world, hidden=True):
    answer = client.get("/api/export/markdown", params={"world": [world["id"]], "hidden": str(hidden).lower()})
    assert answer.status_code == 200, answer.text
    return zipfile.ZipFile(io.BytesIO(answer.content))


def test_the_world_export_carries_the_ornament_or_says_why_not(client, world):
    holder = card(client, world, "Holder")
    image = picture(client, world, holder)
    p, [one] = plan(client, world, ["One"])
    write(client, world, p, one, "One.\n---\nTwo **b**.")
    set_ornament(client, world, p, holder, image, 2)
    bundle = zip_of(client, world)
    names = bundle.namelist()
    manuscript_name = next(n for n in names if "/Manuscripts/" in n)
    text = bundle.read(manuscript_name).decode("utf-8")
    assert '<img src="../images/' in text and 'alt="Scene break"' in text and 'width="16"' in text and "image-rendering:pixelated" in text
    assert "\n\n<img" in text and ">\n\nTwo **b**." in text  # blank lines, or what follows stays raw
    target = text.split('<img src="')[1].split('"')[0]
    assert any(n.endswith(target.replace("../", "")) for n in names)
    # A hidden card isn't in an export without hidden items: the text marker, and the README says so.
    assert client.patch(api(world, f"/cards/{holder}"), json={"visible": False}).status_code == 200
    bundle = zip_of(client, world, hidden=False)
    text = bundle.read(next(n for n in bundle.namelist() if "/Manuscripts/" in n)).decode("utf-8")
    readme = bundle.read(next(n for n in bundle.namelist() if n.endswith("README.md"))).decode("utf-8")
    assert "<img" not in text and "* * *" in text
    assert "scene-break ornament" in readme


def test_a_marker_never_counts_and_its_words_never_match_in_the_index(client, world):
    named = card(client, world, "First")
    p, [one] = plan(client, world, ["One"])
    write(client, world, p, one, "{first} plain First here\n::: first\nmore\n:::\n{pagebreak}\n---")
    got = client.get(api(world, f"/documents/{p}/chapters/{one}/text")).json()
    assert got["words"] == 4
    written = client.get(api(world, f"/cards/{named}/written")).json()
    assert written["count"] == 1
    text = json.dumps(written, ensure_ascii=False)
    assert "{first}" not in text and ":::" not in text and "{pagebreak}" not in text
    found = client.get(api(world, "/search"), params={"q": "pagebreak", "kinds": "chapter"}).json()
    assert found["hits"] == []


# --- smart punctuation (P5): off for chapters already written, on for new ones ---

def test_smart_punctuation_is_on_for_new_chapters_off_for_ones_already_written(client, world):
    p, [one, two] = plan(client, world, ["One", "Two"])
    url = api(world, f"/documents/{p}/chapters/{one}/text")
    # Not written yet: it says on, and its first save stays on.
    assert client.get(url).json()["smart_punctuation"] is True
    write(client, world, p, one, '"First"')
    assert client.get(url).json()["smart_punctuation"] is True
    assert client.get(url).json()["text"] == '"First"'  # stored as typed, always
    # A chapter from before the setting: a file without the field is off, and stays off through saves.
    write(client, world, p, two, '"Second"')
    path = paths.chapter_text_file(world["id"], p, two)
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("smart_punctuation")
    path.write_text(json.dumps(data), encoding="utf-8")
    url2 = api(world, f"/documents/{p}/chapters/{two}/text")
    assert client.get(url2).json()["smart_punctuation"] is False
    write(client, world, p, two, '"Second", changed')
    assert client.get(url2).json()["smart_punctuation"] is False
    printed = client.get(f"/worlds/{world['id']}/print/manuscript/{p}").text
    assert "“First”" in printed and "&quot;Second&quot;, changed" in printed
    exported = compiled(client, world, p).text
    assert "“First”" in exported and '"Second", changed' in exported


def test_an_explicit_setting_wins_and_a_version_brings_its_own_back(client, world):
    p, [one] = plan(client, world, ["One"])
    url = api(world, f"/documents/{p}/chapters/{one}/text")
    # Unticked before the first save: it stays off.
    assert client.put(url, json={"text": '"a"', "base_revision": 0, "smart_punctuation": False}).status_code == 200
    assert client.get(url).json()["smart_punctuation"] is False
    current = client.get(url).json()
    assert client.put(url, json={"text": '"a"', "base_revision": current["revision"], "smart_punctuation": True}).status_code == 200
    assert client.get(url).json()["smart_punctuation"] is True
    assert client.get(url).json()["text"] == '"a"'
    from app.storage import history
    said = history.summarise("chapter", {"text": "a", "smart_punctuation": False}, {"text": "a", "smart_punctuation": True})
    assert "smart punctuation changed" in said.lower()
    # A version from before the setting has it off, by what it holds: what restoring brings back.
    from app.storage import manuscript
    saved, _ = manuscript.restore_version(world["id"], p, one, {"text": "old"}, None)
    assert saved["smart_punctuation"] is False and saved["text"] == "old"


def test_the_chapters_language_or_the_worlds_chooses_the_quote_marks(client, world):
    p, [one] = plan(client, world, ["One"])
    write(client, world, p, one, '"a"')
    assert "“a”" in compiled(client, world, p).text
    # Spanish, whatever the tag, reads as English does; German is what shows the setting at work.
    assert client.patch(api(world), json={"manuscript_language": "es-MX"}).status_code == 200
    assert "“a”" in compiled(client, world, p).text
    assert client.patch(api(world), json={"manuscript_language": "de"}).status_code == 200
    assert "„a“" in compiled(client, world, p).text  # the world's default
    url = api(world, f"/documents/{p}/chapters/{one}/text")
    for tag, shown in (("es", "“a”"), ("es-ES", "“a”"), ("es-MX", "“a”")):  # the chapter's own wins over the world's
        current = client.get(url).json()
        assert client.put(url, json={"text": '"a"', "base_revision": current["revision"], "language": tag}).status_code == 200
        assert shown in compiled(client, world, p).text
        assert shown in client.get(f"/worlds/{world['id']}/print/manuscript/{p}").text
    current = client.get(url).json()
    assert client.put(url, json={"text": '"a"', "base_revision": current["revision"], "language": "de"}).status_code == 200
    assert "„a“" in compiled(client, world, p).text
    assert "„a“" in client.get(f"/worlds/{world['id']}/print/manuscript/{p}").text
