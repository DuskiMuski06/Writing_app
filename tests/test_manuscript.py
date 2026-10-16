"""The manuscript (M1): a story-plan chapter's written text, in its own file, and
everything that keeps it safe. Saves never overwrite a newer save; conflicts keep
both texts; history, the trash, backups and restore, plans deleted or duplicated,
and text left without a chapter. Synthetic filler only, in throwaway folders."""

import json
import shutil
import threading
import time
import zipfile

import pytest
from test_restore import run

from app.storage import backups, history, manuscript, paths

FILLER = "Kaveroli dalthen ma sorvin. Elqui tor ¿qué? ¡sí! ñandú — «citas».\n\nSecond paragraph, tabs\there.\r\nAnd a CR LF line."


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def plan_with_chapters(client, world, titles=("One", "Two", "Three")):
    plan = client.post(api(world, "/documents"), json={"kind": "plan", "title": "Plan"}).json()
    ids = [client.post(api(world, f"/documents/{plan['id']}/chapters"), json={"title": t}).json()["chapter_id"] for t in titles]
    return plan["id"], ids


def text_url(world, plan, chapter):
    return api(world, f"/documents/{plan}/chapters/{chapter}/text")


def save(client, world, plan, chapter, text, base, **extra):
    return client.put(text_url(world, plan, chapter), json={"text": text, "base_revision": base, **extra})


@pytest.fixture
def clock(monkeypatch):
    now = {"t": time.time()}
    monkeypatch.setattr(history, "_clock", lambda: now["t"])

    def advance(seconds):
        now["t"] += seconds
    return advance


# --- A. identity and storage ---

def test_text_lives_in_its_own_file_exactly_as_typed_and_the_plan_never_changes(client, world, data_dir):
    plan, (one, two, _) = plan_with_chapters(client, world)
    plan_file = paths.document_file(world["id"], plan)
    plan_before = plan_file.read_bytes()
    empty = client.get(text_url(world, plan, one)).json()
    assert empty["exists"] is False and empty["revision"] == 0 and empty["text"] == ""
    saved = save(client, world, plan, one, FILLER, 0)
    assert saved.status_code == 200 and saved.json()["revision"] == 1 and saved.json()["words"] == len(FILLER.split())
    stored = json.loads(paths.chapter_text_file(world["id"], plan, one).read_text(encoding="utf-8"))
    assert stored["text"] == FILLER and stored["plan_id"] == plan and stored["chapter_id"] == one  # \r\n and all, untouched
    assert plan_file.read_bytes() == plan_before  # saving text never rewrites the plan
    assert client.get(text_url(world, plan, one)).json()["text"] == FILLER and client.get(text_url(world, plan, two)).json()["exists"] is False
    summary = client.get(api(world, f"/documents/{plan}/manuscript")).json()["chapters"]
    assert list(summary) == [one] and summary[one]["words"] == len(FILLER.split())  # "has text" = the file exists


def test_saving_the_plan_never_touches_the_text(client, world):
    plan, (one, *_) = plan_with_chapters(client, world)
    save(client, world, plan, one, FILLER, 0)
    text_file = paths.chapter_text_file(world["id"], plan, one)
    before = (text_file.read_bytes(), text_file.stat().st_mtime_ns)
    client.patch(api(world, f"/documents/{plan}/chapters/{one}"), json={"note": "A planning note"})
    client.post(api(world, f"/documents/{plan}/scenes"), json={"chapter_id": one, "title": "Scene"})
    assert (text_file.read_bytes(), text_file.stat().st_mtime_ns) == before


def test_chapter_ids_stay_stable_under_rename_reorder_and_scene_moves(client, world):
    plan, (one, two, three) = plan_with_chapters(client, world)
    save(client, world, plan, two, FILLER, 0)
    client.patch(api(world, f"/documents/{plan}/chapters/{two}"), json={"title": "Renamed"})
    client.post(api(world, f"/documents/{plan}/chapters/{two}/move"), json={"index": 0})
    scene = client.post(api(world, f"/documents/{plan}/scenes"), json={"chapter_id": one, "title": "S"}).json()["scene_id"]
    client.post(api(world, f"/documents/{plan}/scenes/{scene}/move"), json={"chapter_id": two, "index": 0})
    chapters = client.get(api(world, f"/documents/{plan}")).json()["data"]["chapters"]
    assert [c["id"] for c in chapters] == [two, one, three] and chapters[0]["title"] == "Renamed"
    assert client.get(text_url(world, plan, two)).json()["text"] == FILLER


def test_too_long_is_refused_never_cut(client, world):
    plan, (one, *_) = plan_with_chapters(client, world)
    save(client, world, plan, one, "short", 0)
    answer = save(client, world, plan, one, "x" * (manuscript.MAX_TEXT + 1), 1)
    assert answer.status_code == 413 and "1,000,000" in answer.json()["detail"] and "still on the page" in answer.json()["detail"]
    assert client.get(text_url(world, plan, one)).json()["text"] == "short"
    assert save(client, world, plan, one, "x" * manuscript.MAX_TEXT, 1).status_code == 200  # exactly the limit fits


def test_text_needs_its_chapter_and_bad_values_are_refused(client, world):
    plan, (one, *_) = plan_with_chapters(client, world)
    assert save(client, world, plan, "nochapter", "x", 0).status_code == 404
    assert client.get(text_url(world, plan, "nochapter")).status_code == 404
    card = client.post(api(world, "/cards"), json={"type": "character", "title": "C"}).json()
    assert save(client, world, card["id"], one, "x", 0).status_code == 404
    assert save(client, world, plan, one, 42, 0).status_code == 422
    assert client.put(text_url(world, plan, one), json={"text": "x"}).status_code == 422  # no base revision
    assert save(client, world, plan, one, "x", 0, target=0).status_code == 422
    good = save(client, world, plan, one, "x", 0, target=3000, language="es")
    assert good.status_code == 200 and good.json()["target"] == 3000 and good.json()["language"] == "es"


def test_a_chapter_is_not_a_card(client, world):
    plan, (one, *_) = plan_with_chapters(client, world)
    save(client, world, plan, one, "Placeholder words here", 0)
    documents = client.get(api(world, "/documents")).json()
    assert not [d for d in documents if d["kind"] not in ("card", "plan")] and sum(d["kind"] == "card" for d in documents) == 0
    assert client.get("/api/worlds").json()[0]["card_count"] == 0
    assert client.get(api(world, "/relations")).json()["edges"] == []
    assert not [h for h in client.get(api(world, "/search"), params={"q": "placeholder"}).json()["hits"] if h.get("kind") == "card"]


def test_the_worlds_default_chapter_language(client, world):
    assert client.get(api(world)).json()["manuscript_language"] == ""  # older worlds load with the default
    assert client.patch(api(world), json={"manuscript_language": "es-MX"}).json()["manuscript_language"] == "es-MX"
    assert client.patch(api(world), json={"manuscript_language": "<bad>"}).status_code == 422
    # The world page hands it to the writing page with the rest of the world.
    page = client.get(f"/worlds/{world['id']}").text
    assert '"manuscript_language": "es-MX"' in page or '"manuscript_language":"es-MX"' in page


# --- B. conflicts ---

def test_a_stale_save_is_refused_with_the_current_text_and_both_texts_are_kept(client, world):
    plan, (one, *_) = plan_with_chapters(client, world)
    save(client, world, plan, one, "Window A's text", 0)          # revision 1
    stale = save(client, world, plan, one, "Window B's text", 0)  # based on 0
    assert stale.status_code == 409 and stale.json()["detail"]["current"]["text"] == "Window A's text"
    assert client.get(text_url(world, plan, one)).json()["text"] == "Window A's text"
    # B keeps its text: set aside, labelled, never current.
    kept = client.post(text_url(world, plan, one) + "/set-aside", json={"text": "Window B's text"})
    assert kept.status_code == 201
    listed = client.get(api(world, f"/history/chapter/{plan}/{one}")).json()["versions"]
    aside = next(v for v in listed if v["note"] == manuscript.SET_ASIDE)
    assert client.get(api(world, f"/history/chapter/{plan}/{one}/{aside['name']}")).json()["version"]["text"] == "Window B's text"
    # Keep mine: B saves on top; A's text is kept, labelled.
    mine = save(client, world, plan, one, "Window B's text", 1, replacing=True)
    assert mine.status_code == 200 and mine.json()["revision"] == 2
    listed = client.get(api(world, f"/history/chapter/{plan}/{one}")).json()["versions"]
    replaced = next(v for v in listed if v["note"] == manuscript.REPLACED)
    assert client.get(api(world, f"/history/chapter/{plan}/{one}/{replaced['name']}")).json()["version"]["text"] == "Window A's text"


def test_concurrent_saves_never_lose_text(client, world):
    plan, (one, *_) = plan_with_chapters(client, world)
    save(client, world, plan, one, "start", 0)
    answers = []

    def writer(n):
        answers.append((n, save(client, world, plan, one, f"from writer {n}", 1).status_code))
    threads = [threading.Thread(target=writer, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    codes = sorted(code for _, code in answers)
    assert codes == [200] + [409] * 7  # exactly one based on revision 1 wins; the rest are told, never applied
    winner = next(n for n, code in answers if code == 200)
    assert client.get(text_url(world, plan, one)).json()["text"] == f"from writer {winner}"


def test_a_snapshot_before_a_bulk_edit(client, world):
    plan, (one, *_) = plan_with_chapters(client, world)
    assert client.post(text_url(world, plan, one) + "/snapshot", json={"note": "Before replace all"}).status_code == 404
    save(client, world, plan, one, "Before the replace", 0)
    assert client.post(text_url(world, plan, one) + "/snapshot", json={"note": "Before replace all"}).status_code == 201
    listed = client.get(api(world, f"/history/chapter/{plan}/{one}")).json()["versions"]
    assert listed[0]["note"] == "Before replace all"


# --- B. history ---

def test_version_history_of_a_chapter_and_restoring_one(client, world, clock):
    plan, (one, *_) = plan_with_chapters(client, world)
    save(client, world, plan, one, "First draft words", 0)
    clock(400)
    save(client, world, plan, one, "Second draft words, more of them", 1)
    clock(400)
    now = save(client, world, plan, one, "Third", 2).json()
    listed = client.get(api(world, f"/history/chapter/{plan}/{one}")).json()
    assert [v["revision"] for v in listed["versions"]] == [2, 1]
    assert "words removed" in listed["current"]["summary"]
    first = listed["versions"][-1]["name"]
    back = client.post(api(world, f"/history/chapter/{plan}/{one}/{first}/restore"), json={"base_revision": now["revision"]})
    assert back.status_code == 200 and back.json()["item"]["text"] == "First draft words"
    assert client.get(text_url(world, plan, one)).json()["revision"] == 4
    newest = client.get(api(world, f"/history/chapter/{plan}/{one}")).json()["versions"][0]
    assert client.get(api(world, f"/history/chapter/{plan}/{one}/{newest['name']}")).json()["version"]["text"] == "Third"  # undoable
    stale = client.post(api(world, f"/history/chapter/{plan}/{one}/{first}/restore"), json={"base_revision": 1})
    assert stale.status_code == 409


def test_a_thousand_autosaves_of_a_100kb_chapter_keep_a_handful_of_versions(client, world, clock):
    """Measured: typing for 50 minutes, a save every 3 s, a paragraph cut now and then."""
    plan, (one, *_) = plan_with_chapters(client, world)
    text = ("Filler sentence for the measure. " * 3100)[:100_000]
    revision = save(client, world, plan, one, text, 0).json()["revision"]
    for n in range(1, 1001):
        clock(3)
        text = text + " ka" if n % 100 else text[:-3000]
        revision = manuscript.save(world["id"], plan, one, text, revision).revision
    folder = history.item_dir(world["id"], "chapter", manuscript.key(plan, one))
    kept = list(folder.glob("*.json"))
    size = sum(p.stat().st_size for p in kept)
    print(f"\n1,000 autosaves of a 100 KB chapter: {len(kept)} versions, {size / 1e6:.2f} MB")
    assert len(kept) <= 25 and size < 3_000_000  # never 1,000 copies (100 MB)


# --- B. trash and Undo ---

def test_deleting_a_chapter_with_text_puts_both_in_the_trash_and_undo_brings_both_back(client, world):
    plan, (one, two, three) = plan_with_chapters(client, world)
    card = client.post(api(world, "/cards"), json={"type": "character", "title": "Pov"}).json()
    client.post(api(world, f"/documents/{plan}/scenes"), json={"chapter_id": two, "title": "A scene", "pov": card["id"]})
    save(client, world, plan, two, FILLER, 0)
    text_bytes = paths.chapter_text_file(world["id"], plan, two).read_bytes()
    before = client.get(api(world, f"/documents/{plan}")).json()["data"]["chapters"]
    gone = client.delete(api(world, f"/documents/{plan}/chapters/{two}")).json()
    assert gone["words"] == len(FILLER.split()) and gone["trash"] and gone["removed"]["id"] == two
    assert not paths.chapter_text_file(world["id"], plan, two).exists()
    assert [c["id"] for c in gone["document"]["data"]["chapters"]] == [one, three]
    item = next(i for i in client.get(api(world, "/trash")).json()["items"] if i["entry"] == gone["trash"])
    assert item["kind"] == "chapter" and item["title"] == "Chapter 2: Two" and item["words"] == len(FILLER.split())
    back = client.post(api(world, f"/trash/{gone['trash']}/restore")).json()
    assert back["kind"] == "chapter" and back["id"] == two and not back["as_copy"]
    assert client.get(api(world, f"/documents/{plan}")).json()["data"]["chapters"] == before  # at its place, scenes and all
    assert paths.chapter_text_file(world["id"], plan, two).read_bytes() == text_bytes


def test_deleting_a_chapter_without_text_works_as_before(client, world):
    plan, (one, two, _) = plan_with_chapters(client, world)
    gone = client.delete(api(world, f"/documents/{plan}/chapters/{two}")).json()
    assert "trash" not in gone and client.get(api(world, "/trash")).json()["items"] == []


def test_deleting_a_plan_takes_its_text_and_undo_brings_it_back(client, world):
    plan, (one, two, _) = plan_with_chapters(client, world)
    save(client, world, plan, one, FILLER, 0)
    save(client, world, plan, two, "Other words", 0)
    folder = paths.plan_manuscript_dir(world["id"], plan)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    entry = client.delete(api(world, f"/documents/{plan}")).json()["trash"]
    assert not folder.exists()
    client.post(api(world, f"/trash/{entry}/restore"))
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before


def test_deleting_for_good_removes_the_text_and_its_history(client, world, clock):
    plan, (one, two, _) = plan_with_chapters(client, world)
    save(client, world, plan, one, "Text one", 0)
    clock(400)
    save(client, world, plan, one, "Text one, later", 1)
    save(client, world, plan, two, "Text two", 0)
    clock(400)
    save(client, world, plan, two, "Text two, later", 1)
    entry = client.delete(api(world, f"/documents/{plan}/chapters/{one}")).json()["trash"]
    assert history.item_dir(world["id"], "chapter", manuscript.key(plan, one)).is_dir()  # waits in the trash with it
    client.delete(api(world, f"/trash/{entry}"))
    assert not history.item_dir(world["id"], "chapter", manuscript.key(plan, one)).exists()
    entry = client.delete(api(world, f"/documents/{plan}")).json()["trash"]
    client.delete(api(world, f"/trash/{entry}"))
    assert not (history.history_dir(world["id"]) / "chapter" / plan).exists()


# --- B. text without a chapter, duplicates ---

def test_text_left_without_a_chapter_is_listed_never_deleted_and_can_be_attached(client, world, clock):
    plan, (one, two, _) = plan_with_chapters(client, world)
    clock(400)
    client.patch(api(world, f"/documents/{plan}"), json={"title": "Plan renamed"})  # a version of the plan with chapter two
    save(client, world, plan, two, FILLER, 0)
    # Restore an older plan version without chapter two (as if it were added later):
    versions = client.get(api(world, f"/history/document/{plan}")).json()["versions"]
    older = next(v["name"] for v in versions
                 if two not in [c["id"] for c in client.get(api(world, f"/history/document/{plan}/{v['name']}")).json()["version"]["data"]["chapters"]])
    current = client.get(api(world, f"/documents/{plan}")).json()
    assert client.post(api(world, f"/history/document/{plan}/{older}/restore"), json={"base_revision": current["revision"]}).status_code == 200
    listed = client.get(api(world, "/manuscript/orphans")).json()["orphans"]
    assert [(o["plan_id"], o["chapter_id"], o["words"]) for o in listed] == [(plan, two, len(FILLER.split()))]
    assert "isn't in the plan" in listed[0]["reason"]
    from app.storage import trash
    trash.purge()
    assert paths.chapter_text_file(world["id"], plan, two).exists()  # never purged
    attached = client.post(api(world, f"/manuscript/orphans/{plan}/{two}/attach"), json={"plan_id": plan}).json()
    assert attached["chapter_id"] == two and attached["document"]["data"]["chapters"][-1]["id"] == two
    assert client.get(text_url(world, plan, two)).json()["text"] == FILLER
    assert client.get(api(world, "/manuscript/orphans")).json()["orphans"] == []


def test_a_plan_gone_leaves_its_text_listed(client, world, data_dir):
    plan, (one, *_) = plan_with_chapters(client, world)
    save(client, world, plan, one, FILLER, 0)
    paths.document_file(world["id"], plan).unlink()  # by hand, outside the app
    listed = client.get(api(world, "/manuscript/orphans")).json()["orphans"]
    assert listed and listed[0]["reason"] == "Its plan isn't in this world."


def test_duplicating_a_plan_copies_the_text_only_when_asked(client, world):
    plan, (one, *_) = plan_with_chapters(client, world)
    save(client, world, plan, one, FILLER, 0)
    without = client.post(api(world, f"/documents/{plan}/duplicate")).json()
    assert client.get(api(world, f"/documents/{without['id']}/manuscript")).json()["chapters"] == {}
    copy = client.post(api(world, f"/documents/{plan}/duplicate?copy_text=true")).json()
    assert client.get(text_url(world, copy["id"], one)).json()["text"] == FILLER
    assert save(client, world, copy["id"], one, "Changed in the copy", 1).status_code == 200
    assert client.get(text_url(world, plan, one)).json()["text"] == FILLER  # the original is its own


# --- B. worlds, backups and restore ---

def test_a_world_deleted_and_restored_keeps_its_manuscript(client, world):
    plan, (one, *_) = plan_with_chapters(client, world)
    save(client, world, plan, one, FILLER, 0)
    entry = client.delete(api(world)).json()["trash"]
    client.post(f"/api/trash/worlds/{entry}/restore")
    assert client.get(text_url(world, plan, one)).json()["text"] == FILLER


def test_backup_wipe_restore_gives_the_text_back_byte_for_byte(client, world, data_dir, clock):
    plan, (one, two, _) = plan_with_chapters(client, world)
    save(client, world, plan, one, FILLER, 0)
    clock(400)
    save(client, world, plan, one, FILLER + " more", 1)
    save(client, world, plan, two, "Other words ¿y?", 0)
    world_dir = data_dir / world["id"]
    before = {p.relative_to(world_dir).as_posix(): p.read_bytes() for p in (world_dir / "manuscript").rglob("*") if p.is_file()}
    before_history = {p.relative_to(world_dir).as_posix(): p.read_bytes() for p in (world_dir / "history" / "chapter").rglob("*") if p.is_file()}
    record = backups.create("manual")
    with zipfile.ZipFile(backups.backups_dir() / record["name"]) as archive:
        assert {n.split(f"worlds/{world['id']}/", 1)[1] for n in archive.namelist() if "/manuscript/" in n} == set(before)
    shutil.rmtree(world_dir / "manuscript")  # wiped
    shutil.rmtree(world_dir / "history")
    job = run(record["name"], [{"world": world["id"], "mode": "replace", "confirm": "Testworld"}])
    assert job.state == "done" and job.report["worlds"][0]["ok"], job.report
    assert {p.relative_to(world_dir).as_posix(): p.read_bytes() for p in (world_dir / "manuscript").rglob("*") if p.is_file()} == before
    assert {p.relative_to(world_dir).as_posix(): p.read_bytes() for p in (world_dir / "history" / "chapter").rglob("*") if p.is_file()} == before_history
    assert client.get(text_url(world, plan, one)).json()["text"] == FILLER + " more"


def test_a_backup_with_a_damaged_chapter_file_is_refused_by_name(client, world):
    from test_restore import upload, zip_bytes
    plan, (one, *_) = plan_with_chapters(client, world)
    save(client, world, plan, one, FILLER, 0)
    record = backups.create("manual")
    with zipfile.ZipFile(backups.backups_dir() / record["name"]) as archive:
        entries = {n: archive.read(n) for n in archive.namelist() if n != "manifest.json"}
    entries[f"worlds/{world['id']}/manuscript/{plan}/{one}.json"] = json.dumps({"plan_id": "other", "chapter_id": one, "text": "x"}).encode()
    name = upload(client, zip_bytes(entries)).json()["name"]
    report = run(name, [{"world": world["id"], "mode": "new"}]).report["worlds"][0]
    assert not report["ok"] and any("manuscript/" in p for p in report["problems"])
