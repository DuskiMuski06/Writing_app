"""Server-side mention timings on the synthetic world (tests/synthetic_world.py).

    python -m tests.perf_mentions <scratch data/worlds dir> [world id]

Run in a fresh process: the first call includes reading every card and word and
scanning about 1 MB of text. Then warm calls, and a refresh after one card's
text changes (what happens while someone writes). Edits a card in the scratch
copy; never point it at the real data.
"""

import statistics
import sys
import time
from pathlib import Path


def main(argv: list[str]) -> None:
    from app.storage import paths
    paths.DATA_DIR = Path(argv[0]).resolve()
    from app import mentions
    from app.storage import cards as card_store

    world = argv[1] if len(argv) > 1 else next(p.name for p in paths.DATA_DIR.iterdir() if p.name.startswith("synthetic"))
    start = time.perf_counter()
    index = mentions.index_for(world)
    cold = (time.perf_counter() - start) * 1000
    ids = list(index.cards)[:50]
    sources = len(index.cards) + len(index.words) + len(index.events)
    hits = sum(len(refs) for refs in index.text_refs.values())
    tags = sum(len(refs) for refs in index.tag_refs.values())

    warm = []
    for card_id in ids:
        start = time.perf_counter()
        mentions.index_for(world).for_card(card_id)
        warm.append((time.perf_counter() - start) * 1000)

    edits = []
    card = card_store.get_card(world, ids[0])
    for n in range(10):
        card.body[0].blocks[0].data["body"] += f" more {n}"
        card_store.save_card(world, card)
        start = time.perf_counter()
        mentions.index_for(world).for_card(ids[1])
        edits.append((time.perf_counter() - start) * 1000)

    print(f"sources {sources}, text mentions {hits}, tag references {tags}")
    print(f"cold build: {cold:.0f} ms")
    print(f"warm request: median {statistics.median(warm):.1f} ms, worst {max(warm):.1f} ms")
    print(f"after one card's text changes: median {statistics.median(edits):.0f} ms, worst {max(edits):.0f} ms")


if __name__ == "__main__":
    main(sys.argv[1:])
