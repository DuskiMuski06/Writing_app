"""Timings for opening a card and loading the document list, against a running
server holding the synthetic world (tests/synthetic_world.py). Start the server
fresh just before, so the first requests are cold. Never the real data.

    python -m tests.perf_reads <world id> [base url] [--card-first <card id>]

Reports the first (cold) request of each, then the median and worst of 20 warm
ones, then how long a trivial request (the world's card types) waits while a
slow document list is being answered: before the read-path change the handlers
ran on the event loop, so one slow request held up every other.
"""

import statistics
import sys
import threading
import time

import httpx


def timed(client: httpx.Client, url: str) -> float:
    start = time.perf_counter()
    response = client.get(url)
    response.raise_for_status()
    return (time.perf_counter() - start) * 1000


def main(argv: list[str]) -> None:
    first_card = ""
    if "--card-first" in argv:
        at = argv.index("--card-first")
        first_card = argv[at + 1]
        argv = argv[:at] + argv[at + 2:]
    world = argv[0]
    base = argv[1] if len(argv) > 1 else "http://127.0.0.1:8765"
    client = httpx.Client(base_url=base, timeout=120)
    w = f"/api/worlds/{world}"
    if first_card:
        # Opening a card as the very first request after a start pays for the first read.
        print(f"open a card as the first request: {timed(client, f'{w}/cards/{first_card}'):.0f} ms; "
              f"then {timed(client, f'{w}/cards/{first_card}'):.0f} ms")
        return

    cold_docs = timed(client, f"{w}/documents")
    docs = client.get(f"{w}/documents").json()
    related = next(d["id"] for d in docs if d["kind"] == "card" and d["title"])
    cold_card = timed(client, f"{w}/cards/{related}")
    warm_docs = sorted(timed(client, f"{w}/documents") for _ in range(20))
    cards = [d["id"] for d in docs if d["kind"] == "card"][:20]
    warm_card = sorted(timed(client, f"{w}/cards/{card}") for card in cards)
    print(f"document list: cold {cold_docs:.0f} ms; warm median {statistics.median(warm_docs):.0f} ms, worst {warm_docs[-1]:.0f} ms")
    print(f"open a card:   cold {cold_card:.0f} ms; warm median {statistics.median(warm_card):.0f} ms, worst {warm_card[-1]:.0f} ms")

    # A trivial request sent while a document list is being answered.
    waits = []
    for _ in range(5):
        # Separate clients: an httpx.Client shouldn't be shared across threads.
        slow = threading.Thread(target=lambda: httpx.get(f"{base}{w}/documents", timeout=120))
        slow.start()
        time.sleep(0.25)  # the slow request is well under way
        waits.append(timed(httpx.Client(base_url=base, timeout=120), f"{w}/card-types"))
        slow.join()
    print(f"a trivial request during a document list: median {statistics.median(waits):.0f} ms, worst {max(waits):.0f} ms")


if __name__ == "__main__":
    main(sys.argv[1:])
