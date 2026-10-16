"""The atomic writer (app/storage/atomic.py): a save is whole or not at all.

- A write that fails part-way (a value that can't be written, a failed fsync, an
  interrupt) leaves the previous file exactly as it was, and no temp file.
- A replace that keeps failing gives up after a bounded time (about a second),
  with the original intact and no temp file.
- A process killed mid-write leaves the original intact (its temp file stays:
  nothing runs after a kill; every folder listing reads only *.json).
- Writers of the same file are serialised; readers only ever see a whole file.
- A file held open by someone else for a moment (OneDrive, antivirus, another
  request reading it) is retried and the save lands; one held for longer fails
  after the bound, with the original intact.
"""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app.storage import atomic

ROOT = Path(__file__).resolve().parent.parent
ORIGINAL = {"title": "Placeholder", "body": "placeholder " * 50}


def leftovers(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir() if p.name.endswith(".tmp"))


@pytest.fixture
def saved(tmp_path):
    path = tmp_path / "doc.json"
    atomic.write_json(path, ORIGINAL)
    return path


def test_a_value_that_cannot_be_written_leaves_the_original(saved):
    # json.dump has already written part of the file when it meets the bad value.
    with pytest.raises(TypeError):
        atomic.write_json(saved, {"body": "x" * 200_000, "bad": object()})
    assert atomic.read_json(saved) == ORIGINAL
    assert leftovers(saved.parent) == []


def test_a_failed_fsync_leaves_the_original(saved, monkeypatch):
    def broken(_fd):
        raise OSError("disk full")
    monkeypatch.setattr(atomic.os, "fsync", broken)
    with pytest.raises(OSError, match="disk full"):
        atomic.write_json(saved, {"title": "new"})
    assert atomic.read_json(saved) == ORIGINAL
    assert leftovers(saved.parent) == []


def test_an_interrupt_mid_write_leaves_the_original(saved, monkeypatch):
    def interrupted(_fd):
        raise KeyboardInterrupt
    monkeypatch.setattr(atomic.os, "fsync", interrupted)
    with pytest.raises(KeyboardInterrupt):
        atomic.write_bytes(saved, b"partial")
    assert atomic.read_json(saved) == ORIGINAL
    assert leftovers(saved.parent) == []


def test_a_failed_first_write_leaves_no_file(tmp_path):
    path = tmp_path / "new.json"
    with pytest.raises(TypeError):
        atomic.write_json(path, {"bad": object()})
    assert not path.exists()
    assert leftovers(tmp_path) == []


def test_a_replace_that_keeps_failing_gives_up_in_bounded_time(saved, monkeypatch):
    calls = []

    def refused(_src, _dst):
        calls.append(time.monotonic())
        raise PermissionError(5, "Access is denied")
    monkeypatch.setattr(atomic.os, "replace", refused)
    started = time.monotonic()
    with pytest.raises(PermissionError):
        atomic.write_json(saved, {"title": "new"})
    took = time.monotonic() - started
    assert 0.8 <= took <= atomic._RETRY_BUDGET + 0.3, took
    assert 2 < len(calls) < 60
    assert atomic.read_json(saved) == ORIGINAL
    assert leftovers(saved.parent) == []


def test_a_replace_refused_a_few_times_then_lands(saved, monkeypatch):
    real = os.replace
    refusals = iter(range(5))

    def flaky(src, dst):
        if next(refusals, None) is not None:
            raise PermissionError(5, "Access is denied")
        real(src, dst)
    monkeypatch.setattr(atomic.os, "replace", flaky)
    atomic.write_json(saved, {"title": "new"})
    assert atomic.read_json(saved) == {"title": "new"}
    assert leftovers(saved.parent) == []


def test_other_errors_are_not_retried(saved, monkeypatch):
    calls = []

    def missing(_src, _dst):
        calls.append(1)
        raise FileNotFoundError(2, "gone")
    monkeypatch.setattr(atomic.os, "replace", missing)
    with pytest.raises(FileNotFoundError):
        atomic.write_json(saved, {"title": "new"})
    assert len(calls) == 1
    assert atomic.read_json(saved) == ORIGINAL


KILLED_WRITER = """
import sys
from pathlib import Path
from app.storage import atomic
path = Path(sys.argv[1])
big = {"rows": ["placeholder %d " % i * 20 for i in range(400_000)]}
print("ready", flush=True)
while True:
    atomic.write_json(path, big)
"""


def test_a_process_killed_mid_write_leaves_the_original(saved):
    # Kill the writer while its temp file is being filled: the document is the
    # original, whole. (Its temp file stays behind, since nothing can run after a
    # kill; it ends in .tmp, which no listing reads.)
    writer = subprocess.Popen([sys.executable, "-c", KILLED_WRITER, str(saved)], cwd=ROOT,
                              stdout=subprocess.PIPE, text=True)
    try:
        assert writer.stdout.readline().strip() == "ready"
        deadline = time.monotonic() + 30
        while not leftovers(saved.parent) and time.monotonic() < deadline:
            time.sleep(0.001)
        assert leftovers(saved.parent), "the writer never started a temp file"
        writer.kill()
        writer.wait(10)
    finally:
        if writer.poll() is None:
            writer.kill()
    assert atomic.read_json(saved) == ORIGINAL


def test_writers_of_one_file_are_serialised_and_readers_see_whole_files(saved, monkeypatch):
    inside = {"now": 0, "most": 0}
    guard = threading.Lock()
    real_fsync = os.fsync

    def watched(fd):
        with guard:
            inside["now"] += 1
            inside["most"] = max(inside["most"], inside["now"])
        time.sleep(0.002)  # widen the window two writers would overlap in
        real_fsync(fd)
        with guard:
            inside["now"] -= 1
    monkeypatch.setattr(atomic.os, "fsync", watched)

    payloads = [{"writer": w, "round": r, "body": f"placeholder {w}-{r} " * 2000} for w in range(12) for r in range(8)]
    seen, problems, done = [], [], threading.Event()

    def write(w):
        for r in range(8):
            try:
                atomic.write_json(saved, payloads[w * 8 + r])
            except Exception as error:  # e.g. a replace refused for good while readers held the file
                problems.append(repr(error))

    def read():
        while not done.is_set():
            try:
                value = atomic.read_json(saved)
            except Exception as error:  # a torn file would fail to parse here
                problems.append(repr(error))
                continue
            seen.append(value == ORIGINAL or value in payloads)

    readers = [threading.Thread(target=read) for _ in range(4)]
    writers = [threading.Thread(target=write, args=(w,)) for w in range(12)]
    for t in readers + writers:
        t.start()
    for t in writers:
        t.join()
    done.set()
    for t in readers:
        t.join()

    assert inside["most"] == 1, "two writers of one file overlapped"
    assert problems == []
    assert seen and all(seen)
    assert atomic.read_json(saved) in payloads
    assert leftovers(saved.parent) == []


def test_writers_of_different_files_do_not_wait_for_each_other(tmp_path, monkeypatch):
    inside = {"now": 0, "most": 0}
    guard = threading.Lock()
    real_fsync = os.fsync

    def watched(fd):
        with guard:
            inside["now"] += 1
            inside["most"] = max(inside["most"], inside["now"])
        time.sleep(0.02)
        real_fsync(fd)
        with guard:
            inside["now"] -= 1
    monkeypatch.setattr(atomic.os, "fsync", watched)
    threads = [threading.Thread(target=atomic.write_json, args=(tmp_path / f"{i}.json", {"i": i})) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert inside["most"] > 1


windows_only = pytest.mark.skipif(os.name != "nt", reason="only Windows refuses to replace a file that is open")


def hold(path: Path, seconds: float, opened: threading.Event):
    # Open the file the way Python, OneDrive's reader or a scanner does: without
    # sharing delete, so Windows refuses to replace it while it's open.
    with open(path, "rb"):
        opened.set()
        time.sleep(seconds)


@windows_only
def test_a_file_held_open_briefly_is_saved_once_it_is_let_go(saved):
    opened = threading.Event()
    holder = threading.Thread(target=hold, args=(saved, 0.15, opened))
    holder.start()
    opened.wait()
    started = time.monotonic()
    atomic.write_json(saved, {"title": "new"})
    took = time.monotonic() - started
    holder.join()
    assert took >= 0.05, "the hold should have made the first replace fail"
    assert atomic.read_json(saved) == {"title": "new"}
    assert leftovers(saved.parent) == []


@windows_only
def test_a_file_held_open_too_long_fails_with_the_original_intact(saved):
    opened = threading.Event()
    holder = threading.Thread(target=hold, args=(saved, 3.0, opened))
    holder.start()
    opened.wait()
    started = time.monotonic()
    with pytest.raises(PermissionError):
        atomic.write_json(saved, {"title": "new"})
    took = time.monotonic() - started
    holder.join()
    assert took <= atomic._RETRY_BUDGET + 0.3, took
    assert atomic.read_json(saved) == ORIGINAL
    assert leftovers(saved.parent) == []


@windows_only
def test_a_read_during_a_brief_hold_by_a_writer_is_retried(saved):
    # The reader's side of the same race: open() refused while the file is being
    # replaced is retried, so a read returns a whole document.
    atomic.write_json(saved, ORIGINAL)
    results = []
    for _ in range(200):
        t = threading.Thread(target=atomic.write_json, args=(saved, {"title": "new"}))
        t.start()
        results.append(atomic.read_json(saved))
        t.join()
    assert all(r in (ORIGINAL, {"title": "new"}) for r in results)


# --- a restore's staging folder (write_staged) ---

def test_staged_files_are_written_exactly_and_tracked_by_nothing(tmp_path, monkeypatch):
    bumped = []
    monkeypatch.setattr(atomic, "_changed", bumped.append)
    files = {tmp_path / "staged" / "cards" / "a.json": b'{"id": "a"}',
             tmp_path / "staged" / "images" / "a" / "p.png": bytes(range(256)),
             tmp_path / "staged" / "world.json": b"{}"}
    atomic.write_staged(files)
    assert {p: p.read_bytes() for p in files} == files
    assert not [p for p in (tmp_path / "staged").rglob("*.tmp")] and bumped == []


def test_a_staged_file_already_there_is_refused_and_left_as_it_was(tmp_path):
    there = tmp_path / "a.json"
    there.write_bytes(b"before")
    with pytest.raises(FileExistsError):
        atomic.write_staged({there: b"after"})
    assert there.read_bytes() == b"before"


def test_a_staged_file_that_fails_part_way_is_removed(tmp_path, monkeypatch):
    real_fsync = os.fsync

    def failing(fd):
        raise OSError("disk full")
    monkeypatch.setattr(os, "fsync", failing)
    with pytest.raises(OSError, match="disk full"):
        atomic.write_staged({tmp_path / "a.json": b"x"})
    monkeypatch.setattr(os, "fsync", real_fsync)
    assert list(tmp_path.iterdir()) == []
