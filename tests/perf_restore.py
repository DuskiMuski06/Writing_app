"""B2 speed, against the scratch server on port 8765 (a copy of the data plus the
synthetic world; never the real data).

    python tests/perf_restore.py <synthetic world id>

Makes a manual backup, restores the synthetic world from it as a new world
(timing the safety backup, the checks and the swap together), lists its items for
Browse (cold, then warm), and recovers one card as a copy. Everything it makes is
removed at the end."""
import sys
import time

import httpx

BASE = "http://127.0.0.1:8765"
world = sys.argv[1]
api = httpx.Client(base_url=BASE, timeout=600)
backups_before = {b["name"] for b in api.get("/api/backups").json()["backups"]}
worlds_before = {w["id"] for w in api.get("/api/worlds").json()}


def wait(path, key="state", busy=("queued", "running")):
    while (state := api.get(path).json())[key] in busy:
        time.sleep(0.05)
    return state


try:
    job = api.post("/api/backups", json={"label": "perf restore"}).json()["job"]
    source = wait(f"/api/backups/jobs/{job['id']}")["record"]["name"]
    for run in range(2):
        started = time.perf_counter()
        job = api.post(f"/api/backups/{source}/restore", json={"choices": [{"world": world, "mode": "new"}]}).json()["job"]
        state = wait(f"/api/backups/restore-jobs/{job['id']}", busy=("running",))
        took = time.perf_counter() - started
        result = state["report"]["worlds"][0]
        print(f"restore as a new world, run {run + 1}: {state['state']}, {took:.1f} s (safety backup included), "
              f"{result.get('cards')} cards, {result.get('documents')} documents, {result.get('words')} words")
    for label in ("cold", "warm"):
        started = time.perf_counter()
        items = api.get(f"/api/backups/{source}/worlds/{world}/items", params={"target": world}).json()["items"]
        print(f"Browse: list {len(items)} items ({label}): {(time.perf_counter() - started) * 1000:.0f} ms")
    card = next(i for i in items if i["kind"] == "card")
    started = time.perf_counter()
    api.get(f"/api/backups/{source}/worlds/{world}/items/card/{card['id']}")
    print(f"Browse: preview one card: {(time.perf_counter() - started) * 1000:.0f} ms")
    started = time.perf_counter()
    copy = api.post(f"/api/worlds/{world}/recover", json={"source": source, "world": world, "kind": "card", "id": card["id"], "mode": "copy"}).json()
    print(f"recover one card as a copy: {(time.perf_counter() - started) * 1000:.0f} ms")
    api.delete(f"/api/worlds/{world}/cards/{copy['id']}")
finally:
    for w in api.get("/api/worlds").json():
        if w["id"] not in worlds_before:
            api.delete(f"/api/worlds/{w['id']}")
    for b in api.get("/api/backups").json()["backups"]:
        if b["name"] not in backups_before and b["kind"] == "manual":
            api.delete(f"/api/backups/{b['name']}")
