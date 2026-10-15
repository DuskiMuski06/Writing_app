"""B1 speed, against the scratch server on port 8765 (a copy of the data plus the
synthetic world; never the real data): how long "Back up now" takes, and how
other requests fare while it runs.

    python tests/perf_backups.py <synthetic world id> [runs]

Each run times a manual backup from the POST to the job's end (making, verifying
and keeping the zip), while two other threads keep asking for a card and for the
document list. Those requests are timed again with no backup running, as the
baseline. The manual backups it makes are deleted at the end."""
import statistics
import sys
import threading
import time

import httpx

BASE = "http://127.0.0.1:8765"
world = sys.argv[1]
runs = int(sys.argv[2]) if len(sys.argv) > 2 else 3


def requests_while(stop: threading.Event, card_id: str, out: list):
    client = httpx.Client(base_url=BASE, timeout=60)  # one client per thread
    while not stop.is_set():
        for path in (f"/api/worlds/{world}/cards/{card_id}", f"/api/worlds/{world}/documents"):
            started = time.perf_counter()
            client.get(path).raise_for_status()
            out.append((path.rsplit("/", 1)[-1] if "cards" not in path else "card", (time.perf_counter() - started) * 1000))


def summary(samples, name):
    values = sorted(ms for kind, ms in samples if kind == name)
    if not values:
        return "none"
    return f"median {statistics.median(values):.0f} ms, p90 {values[int(len(values) * 0.9)]:.0f}, worst {values[-1]:.0f} ({len(values)} requests)"


api = httpx.Client(base_url=BASE, timeout=120)
card_id = next(d["id"] for d in api.get(f"/api/worlds/{world}/documents").json() if d["kind"] == "card")

baseline: list = []
stop = threading.Event()
threads = [threading.Thread(target=requests_while, args=(stop, card_id, baseline)) for _ in range(2)]
for t in threads:
    t.start()
time.sleep(8)
stop.set()
for t in threads:
    t.join()
print(f"no backup running: card {summary(baseline, 'card')}; document list {summary(baseline, 'documents')}")

made = []
for run in range(runs):
    during: list = []
    stop = threading.Event()
    threads = [threading.Thread(target=requests_while, args=(stop, card_id, during)) for _ in range(2)]
    for t in threads:
        t.start()
    started = time.perf_counter()
    job = api.post("/api/backups", json={"label": f"speed run {run + 1}"}).json()["job"]
    while (state := api.get(f"/api/backups/jobs/{job['id']}").json())["state"] in ("queued", "running"):
        time.sleep(0.05)
    took = time.perf_counter() - started
    stop.set()
    for t in threads:
        t.join()
    record = state["record"]
    made.append(record["name"])
    print(f"run {run + 1}: {state['state']}, {took:.1f} s, {record['size'] / 1e6:.1f} MB, {state['total']} files, status {record['status']}; "
          f"meanwhile card {summary(during, 'card')}; document list {summary(during, 'documents')}")

for name in made:
    api.delete(f"/api/backups/{name}")
