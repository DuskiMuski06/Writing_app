"""Server-side search timings on the synthetic world (tests/synthetic_world.py).

    python -m tests.perf_search <scratch data/worlds dir> [world id]

Run it in a fresh process: the first query includes the cold build (reading and
parsing every card, word and document). Then 200 warm queries of 1–3 terms,
prefixes, a #tag and filters. Never point it at the real data.
"""

import random
import statistics
import sys
import time
from pathlib import Path


def main(argv: list[str]) -> None:
    from app.storage import paths
    paths.DATA_DIR = Path(argv[0]).resolve()
    from app import search
    from app.storage import snapshot

    world = argv[1] if len(argv) > 1 else next(p.name for p in paths.DATA_DIR.iterdir() if p.name.startswith("synthetic"))
    start = time.perf_counter()
    search.search(world, "warmup")
    cold = (time.perf_counter() - start) * 1000

    index = search.index_for(world)
    sample = [e.title for e in list(index.entries())[::37]]
    rng = random.Random(3)
    queries = []
    for _ in range(200):
        roll = rng.random()
        title = rng.choice(sample)
        if roll < 0.3:
            queries.append(title[: rng.randint(2, max(2, len(title)))])               # a title being typed
        elif roll < 0.5:
            queries.append(" ".join(w[:3] for w in title.split()[:2]))                 # word prefixes
        elif roll < 0.7:
            queries.append(rng.choice(["ka", "ve", "ro", "sen", "tor", "ith"]))        # short, very common
        elif roll < 0.85:
            queries.append(f"{rng.choice(['ma', 'li', 'dal'])} {rng.choice(['ne', 'os', 'ur'])}")
        else:
            queries.append("#" + next(iter(index.cards.values())).source.tags[0] if any(
                e.source.tags for e in index.cards.values()) else "ka")
    times = []
    hits = []
    for q in queries:
        t = time.perf_counter()
        result = search.search(world, q)
        times.append((time.perf_counter() - t) * 1000)
        hits.append(result["total"])
    times.sort()
    p95 = times[int(len(times) * 0.95) - 1]
    print(f"entries: {sum(1 for _ in index.entries())} (cards {len(index.cards)}, words {len(index.words)}, docs and events {len(index.docs)})")
    print(f"cold build + first query: {cold:.0f} ms")
    print(f"warm queries: median {statistics.median(times):.1f} ms, p95 {p95:.1f} ms, max {times[-1]:.1f} ms "
          f"(median {statistics.median(hits):.0f} matches)")
    start = time.perf_counter()
    for _ in range(50):
        snapshot.version(world)
    print(f"change check (stat sweep of 2,000 cards and more): {(time.perf_counter() - start) * 1000 / 50:.1f} ms per query")


if __name__ == "__main__":
    main(sys.argv[1:])
