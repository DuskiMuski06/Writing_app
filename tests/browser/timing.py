"""Time a 1,000-line paste import and the reads that scan every word, against a
throwaway data folder (argv[1]); deleted afterwards. Placeholder words only."""
import shutil
import sys
import time
from pathlib import Path

root, repo = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(repo))
from app.storage import paths  # noqa: E402

if root.exists():
    shutil.rmtree(root)
(root / "worlds").mkdir(parents=True)
paths.DATA_DIR = root / "worlds"

from app import lexicon  # noqa: E402
from app.storage import lexicon as store, worlds  # noqa: E402

try:
    world = worlds.create_world("Timing")
    lang = store.create_language(world.id, "Timelang", "vellum")
    text = "\n".join(f"zq{i:04d} = placeholder {i}" for i in range(1000))

    t = time.perf_counter(); preview = store.import_words(world.id, lang.id, text, dry_run=True)
    print(f"preview 1000 lines: {time.perf_counter() - t:.2f}s", preview["counts"])
    t = time.perf_counter(); done = store.import_words(world.id, lang.id, text, dry_run=False)
    print(f"import 1000 lines:  {time.perf_counter() - t:.2f}s", done["counts"])
    store.import_words(world.id, lang.id, "\n".join(f"zr{i:04d} = placeholder" for i in range(1000)), dry_run=False)

    store._index.clear()
    t = time.perf_counter(); words = store.all_words(world.id)
    print(f"cold scan of {len(words)} words: {time.perf_counter() - t:.3f}s")
    t = time.perf_counter(); store.all_words(world.id)
    print(f"warm scan: {time.perf_counter() - t:.3f}s")
    t = time.perf_counter(); rows = [lexicon.summary(w) for w in store.language_words(world.id, lang.id)]
    print(f"word list ({len(rows)} rows): {time.perf_counter() - t:.3f}s")
    t = time.perf_counter(); store.word_payload(world.id, words[0])
    print(f"open one word (links + inverses): {time.perf_counter() - t:.3f}s")
finally:
    shutil.rmtree(root, ignore_errors=True)
