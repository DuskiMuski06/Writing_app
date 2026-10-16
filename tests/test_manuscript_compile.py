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
