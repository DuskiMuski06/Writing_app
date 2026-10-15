"""D1 smoke test over HTTP against the scratch server (port 8765, scratch data copy).
Placeholder strings only; the language it creates is deleted at the end."""
import sys
from pathlib import Path

import httpx

repo = Path(sys.argv[1])
sys.path[:0] = [str(repo), str(repo / "tests")]
from conftest import build_font, build_png  # noqa: E402

base = "http://127.0.0.1:8765"
c = httpx.Client(base_url=base, timeout=30)
checks = []


def check(name, ok):
    checks.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name)


worlds = c.get("/api/worlds").json()
world = worlds[0]["id"]
before = c.get(f"/api/worlds/{world}/documents").json()
check(f"existing world {world} lists {len(before)} documents", before and all("kind" in d for d in before))
check("workspace page renders", c.get(f"/worlds/{world}").status_code == 200)

r = c.post(f"/api/worlds/{world}/languages", data={"name": "Smokelang", "script": "font"},
           files={"font": ("p.woff2", build_font(flavor="woff2"), "font/woff2"), "icon": ("p.png", build_png(), "image/png")})
check("create with font + icon -> 201", r.status_code == 201)
lang = r.json()
lid, data = lang["id"], lang["data"]
f = c.get(f"/worlds/{world}/languages/{lid}/files/{data['font']['file']}")
check("font served as font/woff2 with nosniff", f.headers.get("content-type") == "font/woff2" and f.headers.get("x-content-type-options") == "nosniff")
i = c.get(f"/worlds/{world}/languages/{lid}/files/{data['icon']['thumb_file']}")
check("icon thumbnail served as webp", i.status_code == 200 and i.headers["content-type"] == "image/webp")
check("chars grouped by block", [b["block"] for b in c.get(f"/api/worlds/{world}/languages/{lid}/font/chars").json()["blocks"]] == ["Basic Latin", "Private Use Area"])

w1 = c.post(f"/api/worlds/{world}/languages/{lid}/words", json={"spelling": "zub", "senses": [{"definition": "p1"}]}).json()["word"]
w2 = c.post(f"/api/worlds/{world}/languages/{lid}/words", json={"spelling": "plok"}).json()["word"]
check("relation added", c.post(f"/api/worlds/{world}/languages/{lid}/words/{w2['id']}/relations",
                               json={"type": "derived_from", "target_word_id": w1["id"]}).json()["added"])
check("inverse on target", c.get(f"/api/worlds/{world}/languages/{lid}/words/{w1['id']}").json()["incoming"][0]["type"] == "derived_from")
p = c.patch(f"/api/worlds/{world}/languages/{lid}/words/{w1['id']}", json={"base_revision": 1, "pronunciation": "zz"})
check("patch with revision", p.status_code == 200 and p.json()["revision"] == 2)
check("stale patch -> 409", c.patch(f"/api/worlds/{world}/languages/{lid}/words/{w1['id']}", json={"base_revision": 1, "pronunciation": "q"}).status_code == 409)
imp = c.post(f"/api/worlds/{world}/languages/{lid}/words/import", json={"text": "zub = dup\nqux = p2\nbad", "dry_run": False}).json()
check("import counts", imp["counts"] == {"new": 1, "duplicate": 1, "invalid": 1})
c.patch(f"/api/worlds/{world}/documents/{lid}", json={"data": {"detect": True}})
idx = c.get(f"/api/worlds/{world}/lexicon").json()
# Only this language's words: the world may have detection languages of its own.
check("detection index has 3 words", len([w for w in idx["words"] if w["language_id"] == lid]) == 3 and lid in [l["id"] for l in idx["languages"]])
summary = next(d for d in c.get(f"/api/worlds/{world}/documents").json() if d["id"] == lid)
check("sidebar summary: thumb + word_count", summary["word_count"] == 3 and summary["thumb"].endswith(".thumb.webp"))
check("duplicate refused", c.post(f"/api/worlds/{world}/documents/{lid}/duplicate").status_code == 422)

folder = Path(sys.argv[2]) / world / "languages" / lid
check("language folder exists before delete", folder.is_dir())
gone = c.delete(f"/api/worlds/{world}/documents/{lid}")
check("delete -> 200, to the trash (B3)", gone.status_code == 200 and gone.json()["trash"].endswith(f"-doc-{lid}"))
check("folder gone", not folder.exists())
after = c.get(f"/api/worlds/{world}/documents").json()
check("documents list back to how it was", sorted(d["id"] for d in after) == sorted(d["id"] for d in before))
c.delete(f"/api/worlds/{world}/trash/{gone.json()['trash']}")  # nothing left behind in the trash either

print(f"\n{sum(ok for _, ok in checks)} of {len(checks)} passed")
