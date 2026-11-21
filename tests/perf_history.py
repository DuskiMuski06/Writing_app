"""B4 speed, in-process, on a COPY of the synthetic world (never the real data).

    python tests/perf_history.py <scratch folder> <synthetic world folder>

Copies the world into <scratch folder>/perf_history/worlds, then measures:
- what history adds to a save (the same save with the history hook and with it
  switched off), for a save that keeps nothing (most autosaves) and for one that
  keeps a version, on a card, a card with a very long text, the synthetic plan
  and a 3,000-scene plan made from it;
- loading the version list of the 3,000-scene plan with 60 versions, cold (every
  summary worked out) and warm.
The copy is removed at the end. Placeholder strings only."""
import os
import shutil
import statistics
import sys
import time
from pathlib import Path

scratch, source = Path(sys.argv[1]), Path(sys.argv[2])
target = scratch / "perf_history" / "worlds"
shutil.rmtree(target.parent, ignore_errors=True)
target.mkdir(parents=True)
shutil.copytree(source, target / source.name)
os.environ["WORLDBUILDER_DATA"] = str(target)
os.environ["WORLDBUILDER_AUTOBACKUP"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.storage import cards, docs, history, paths  # noqa: E402

assert paths.worlds_dir() == target, paths.worlds_dir()
W = source.name
ms = lambda seconds: f"{seconds * 1000:.1f} ms"  # noqa: E731


def timed(action, runs):
    out = []
    for n in range(runs):
        t = time.perf_counter()
        action(n)
        out.append(time.perf_counter() - t)
    return statistics.median(out)


def compare(name, save, runs=15):
    """The time spent in history's hook inside each save (what history adds),
    median and slowest, for saves that keep nothing and for saves that keep a
    version; and the whole save, for scale. Timing the hook itself, not the
    difference of two save timings, which the disk's noise swamps."""
    real = history.before_save
    spent: list[float] = []

    def hook(*args, **kwargs):
        t = time.perf_counter()
        try:
            return real(*args, **kwargs)
        finally:
            spent.append(time.perf_counter() - t)
    history.before_save = hook
    try:
        history.reset()
        save(-1)  # the first save since start keeps a version: out of the way
        spent.clear()
        whole = timed(save, runs)
        plain = list(spent)
        spent.clear()

        def keeping(n):
            with history.forced("measure"):
                save(n + 1000)
        timed(keeping, max(5, runs // 3))
        kept = list(spent)
    finally:
        history.before_save = real
    print(f"{name}: a save {ms(whole)}; history adds {ms(statistics.median(plain))} (slowest {ms(max(plain))}) "
          f"when it keeps nothing, {ms(statistics.median(kept))} (slowest {ms(max(kept))}) when it keeps a version")


# A card, and one with a very long text (65,000 characters).
card = cards.all_cards(W)[0]
long_card = cards.all_cards(W)[1]
long_card.body[0].blocks[0].data["body"] = ("placeholder text " * 4000)[:65000]
cards.save_card(W, long_card)


def card_save(card_id):
    def save(n):
        with cards.card_lock(W, card_id):
            fresh = cards.get_card(W, card_id)
            fresh.title = f"{fresh.title.split(' #')[0]} #{n}"
            cards.save_card(W, fresh)
    return save


compare("a card", card_save(card.id))
compare("a card with 65,000 characters", card_save(long_card.id))

plan = next(d for d in docs.all_docs(W) if d.kind == "plan" and len(d.data.get("chapters", [])) > 5)
scenes = sum(len(c["scenes"]) for c in plan.data["chapters"])


def plan_save(doc_id):
    def save(n):
        def change(data):
            data["chapters"][0]["title"] = f"Chapter #{n}"
        docs.edit_data(W, doc_id, change)
    return save


compare(f"the synthetic plan ({scenes} scenes)", plan_save(plan.id), runs=9)

# A 3,000-scene plan: the synthetic one three times over (copied scenes get new ids).
import copy  # noqa: E402
import uuid  # noqa: E402

big = docs.duplicate_doc(W, plan.id)


def triple(data):
    extra = []
    for _ in range(2):
        for chapter in copy.deepcopy(plan.data["chapters"]):
            chapter["id"] = uuid.uuid4().hex[:10]
            for scene in chapter["scenes"]:
                scene["id"] = uuid.uuid4().hex[:10]
            extra.append(chapter)
    data["chapters"] = data["chapters"] + extra


docs.edit_data(W, big.id, triple)
big_scenes = sum(len(c["scenes"]) for c in docs.get_doc(W, big.id).data["chapters"])
size = paths.document_file(W, big.id).stat().st_size
compare(f"a plan with {big_scenes} scenes ({size / 1e6:.1f} MB)", plan_save(big.id), runs=9)

# 60 versions of it, then its list.
history.reset()
for n in range(60):
    with history.forced("measure"):
        plan_save(big.id)(n)
kept = len(list(history.item_dir(W, "document", big.id).glob("*.json")))
current = docs.get_doc(W, big.id).model_dump(mode="json")
history.reset()  # nothing cached: cold
t = time.perf_counter()
listing = history.listing(W, "document", big.id, current)
cold = time.perf_counter() - t
calls, total = 1, cold
while listing["pending"]:  # as the dialog does: ask again for the summaries still to come
    t = time.perf_counter()
    listing = history.listing(W, "document", big.id, current)
    total += time.perf_counter() - t
    calls += 1
t = time.perf_counter()
history.listing(W, "document", big.id, current)
warm = time.perf_counter() - t
print(f"its version list ({kept} versions): first answer {ms(cold)}, every summary in after {calls} calls, "
      f"{ms(total)} in all; again later {ms(warm)}")
t = time.perf_counter()
history.version(W, "document", big.id, listing["versions"][-1]["name"])
print(f"reading one version of it: {ms(time.perf_counter() - t)}")
print(f"its history on disk: {history.world_size(W) / 1e6:.1f} MB")

shutil.rmtree(target.parent, ignore_errors=True)
