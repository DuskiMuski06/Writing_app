"""Speed of the plan endpoints on the synthetic world's 1,000-scene plan, over HTTP.

    python tests/perf_plans.py <synthetic world id> [base url]

Run against a scratch server (never the real data). Each change is a locked
read-check-save of the whole plan, so its cost grows with the plan's size; this
measures that cost. Prints median, 95th percentile and worst, in ms.
"""
import statistics
import sys
import time

import httpx

world = sys.argv[1]
base = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8765"
client = httpx.Client(base_url=base, timeout=60)
W = f"/api/worlds/{world}"
plan = max((d for d in client.get(f"{W}/documents").json() if d["kind"] == "plan"),
           key=lambda d: len(client.get(f"{W}/documents/{d['id']}").json()["data"]["chapters"]))
url = f"{W}/documents/{plan['id']}"
doc = client.get(url).json()
chapters = doc["data"]["chapters"]
print(f"plan {plan['title']}: {len(chapters)} chapters, {sum(len(c['scenes']) for c in chapters)} scenes")


def timed(label, call, runs=20):
    times = []
    for n in range(runs):
        start = time.perf_counter()
        response = call(n)
        times.append((time.perf_counter() - start) * 1000)
        assert response.status_code < 300, response.text
    times.sort()
    p95 = times[min(len(times) - 1, int(len(times) * 0.95))]
    print(f"{label:<36} median {statistics.median(times):6.1f}  p95 {p95:6.1f}  worst {times[-1]:6.1f}")


scene = chapters[50]["scenes"][5]["id"]
other = chapters[10]["id"]
timed("GET the plan", lambda n: client.get(url))
timed("PATCH a scene's title", lambda n: client.patch(f"{url}/scenes/{scene}", json={"title": f"Perf {n}"}))
timed("PATCH a scene's cards", lambda n: client.patch(f"{url}/scenes/{scene}", json={"cards": [] if n % 2 else doc["data"]["chapters"][50]["scenes"][5]["cards"]}))
timed("move a scene across chapters", lambda n: client.post(f"{url}/scenes/{scene}/move", json={"chapter_id": other if n % 2 == 0 else chapters[50]["id"], "index": 3}))
added = []
timed("add a scene", lambda n: (r := client.post(f"{url}/scenes", json={"chapter_id": other, "title": f"Perf add {n}"}), added.append(r.json()["scene_id"]))[0])
timed("delete a scene", lambda n: client.delete(f"{url}/scenes/{added[n]}"))
timed("PATCH a chapter's title", lambda n: client.patch(f"{url}/chapters/{other}", json={"title": f"Perf {n}"}))
client.patch(f"{url}/scenes/{scene}", json={"title": chapters[50]["scenes"][5]["title"]})
client.patch(f"{url}/chapters/{other}", json={"title": chapters[10]["title"]})
