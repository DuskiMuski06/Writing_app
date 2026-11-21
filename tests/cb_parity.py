"""Card-blocks parity: what search, mentions, backlinks, filters, the graph, export and
history give on a copy of the synthetic world, written to one JSON file so the code
before the card-blocks job (sections) and after it (blocks) can be compared.

    python tests/cb_parity.py dump <world folder> <scratch folder> <out.json>
    python tests/cb_parity.py compare <a.json> <b.json>

`dump` copies the world folder into <scratch folder>/worlds (never the original),
then, on the raw files and the same way on either code, adds what the synthetic world
lacks: card references (home, faction, owner, leader) and a section with an empty
heading on every 50th card. Everything after that goes through the app's own modules,
in-process. Placeholder strings only. Runs on both shapes of the card file.
"""

import hashlib
import json
import random
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))


def _seed(world_dir: Path) -> None:
    files = sorted((world_dir / "cards").glob("*.json"))
    raw = {f: json.loads(f.read_text(encoding="utf-8")) for f in files}
    by_type: dict[str, list[str]] = {}
    for d in raw.values():
        by_type.setdefault(d["type"], []).append(d["id"])
    rng = random.Random(11)
    refs = {"character": [("home", "place"), ("faction", "faction")], "item": [("owner", "character")],
            "faction": [("leader", "character")]}
    for n, (f, d) in enumerate(raw.items()):
        for key, target in refs.get(d["type"], []):
            if n % 3 == 0 and by_type.get(target):
                d["fields"][key] = rng.choice(by_type[target])
                if key not in d.setdefault("properties", []):
                    d["properties"].append(key)
        if n % 50 == 0:
            entry = {"id": f"parity{n:04d}", "heading": "", "body": "zub plok vend"}
            if "sections" in d:
                d["sections"].insert(0, entry)
            else:  # the block shape
                d["body"].insert(0, {"id": f"parityrow{n:04d}", "widths": [1.0], "blocks": [{
                    "id": entry["id"], "kind": "text", "title": "", "show_title": False, "title_size": 2,
                    "collapsed": False, "data": {"body": entry["body"]}}]})
        f.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def _texts(d: dict) -> list[str]:
    if "sections" in d:
        return [s["heading"] + "\n" + s["body"] for s in d["sections"]]
    return [(b.get("title", "") + "\n" + b.get("data", {}).get("body", "")) for r in d["body"] for b in r["blocks"]]


def _queries(world_dir: Path) -> list[str]:
    rng = random.Random(5)
    words: list[str] = []
    titles: list[str] = []
    for f in sorted((world_dir / "cards").glob("*.json"))[::13]:
        d = json.loads(f.read_text(encoding="utf-8"))
        titles.append(d["title"])
        for t in _texts(d):
            words += [w for w in t.split() if len(w) > 3][:6]
    out = []
    for _ in range(200):
        roll = rng.random()
        if roll < 0.3:
            t = rng.choice(titles)
            out.append(t[: rng.randint(2, max(2, len(t)))])
        elif roll < 0.8:
            out.append(" ".join(rng.choice(words)[:rng.randint(3, 6)] for _ in range(rng.randint(1, 2))))
        else:
            out.append(rng.choice(words))
    return out


# The same semantic edits on either shape: (name, function(card dict) -> new dict or None)
def _units(d: dict) -> list[dict]:
    """Each text unit as {"heading", "body"} plus a setter, on either shape."""
    if "sections" in d:
        return d["sections"]
    return [b for r in d["body"] for b in r["blocks"]]


def _get(u: dict, part: str) -> str:
    if "heading" in u or "kind" not in u:
        return u[part]
    return u["title"] if part == "heading" else u["data"]["body"]


def _set(u: dict, part: str, value: str) -> None:
    if "kind" not in u:
        u[part] = value
    elif part == "heading":
        u["title"] = value
    else:
        u["data"]["body"] = value


def _add(d: dict) -> None:
    if "sections" in d:
        d["sections"].append({"id": "parityadd01", "heading": "zub", "body": "plok"})
    else:
        d["body"].append({"id": "parityaddrow", "widths": [1.0], "blocks": [{
            "id": "parityadd01", "kind": "text", "title": "zub", "show_title": True, "title_size": 2,
            "collapsed": False, "data": {"body": "plok"}}]})


def _remove_last(d: dict) -> None:
    (d["sections"] if "sections" in d else d["body"]).pop()


def _move_last_first(d: dict) -> None:
    seq = d["sections"] if "sections" in d else d["body"]
    seq.insert(0, seq.pop())


def _edits():
    def body(d):
        u = _units(d)
        if not u:
            return False
        _set(u[0], "body", _get(u[0], "body") + " plok")
    def heading(d):
        u = _units(d)
        if not u:
            return False
        _set(u[0], "heading", _get(u[0], "heading") + " zub")
    def add(d):
        _add(d)
    def remove(d):
        if not _units(d):
            return False
        _remove_last(d)
    def move(d):
        if len(_units(d)) < 2:
            return False
        _move_last_first(d)
    def title(d):
        d["title"] = d["title"] + " vend"
    return [("body", body), ("heading", heading), ("add", add), ("remove", remove), ("move", move), ("title", title)]


def dump(world_src: Path, scratch: Path, out: Path) -> None:
    import copy
    import time
    worlds = scratch / "worlds"
    if worlds.exists():
        shutil.rmtree(worlds)
    world_dir = worlds / world_src.name
    shutil.copytree(world_src, world_dir, ignore=shutil.ignore_patterns("history"))
    _seed(world_dir)
    queries = _queries(world_dir)

    from app.storage import paths
    paths.DATA_DIR = worlds.resolve()
    from app import export, filters, mentions, relations, search
    from app.storage import cards as card_store
    from app.storage import history, worlds as world_store
    from app.models import Card

    wid = world_src.name
    result: dict = {}
    t0 = time.perf_counter()
    result["search"] = {q: search.search(wid, q, limit=30) for q in queries}

    index = mentions.index_for(wid)
    cards = sorted(card_store.all_cards(wid), key=lambda c: c.id)
    world = world_store.get_world(wid)
    result["mentions"] = {c.id: index.for_card(c.id) for c in cards}
    result["places"] = {c.id: mentions.card_places(world, c) for c in cards[::7]}
    result["backlinks"] = {c.id: [(s.id, a, b) for s, a, b in card_store.backlinks(wid, c.id, cards)] for c in cards}
    result["filter_places"] = {c.id: filters.text_places(world, c) for c in cards[::7]}
    specs = [filters.FilterSpec(query=q) for q in queries[:20]] + [
        filters.FilterSpec(references="has"), filters.FilterSpec(references="none"),
        filters.FilterSpec(relations="has", sort="updated")]
    referenced = index.referenced() if hasattr(index, "referenced") else None
    result["filters"] = [[(c.id, m) for c, m in filters.run(world, cards, s, referenced=referenced)["matches"]] for s in specs]
    g = relations.graph(world, cards)
    result["graph"] = g

    ex = export.plan_world(wid, True, export.Names())
    files = {}
    for item in ex.items.values():
        text = export.render(ex, item)
        files[item.path] = text if item.kind == "card" else hashlib.sha256(text.encode()).hexdigest()
    result["export"] = files
    result["print"] = {c.id: export.print_page(wid, "card", c.id)[1:] for c in cards[::40]}

    summaries = {}
    for c in cards[::20]:
        old = c.model_dump(mode="json")
        for name, fn in _edits():
            new = copy.deepcopy(old)
            if fn(new) is False:
                continue
            new = Card.model_validate(new).model_dump(mode="json")
            summaries[f"{c.id}:{name}"] = history.summarise("card", old, new)
    result["history"] = summaries
    result["_seconds"] = round(time.perf_counter() - t0, 1)
    out.write_text(json.dumps(result, ensure_ascii=False, sort_keys=True, default=str), encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size // 1024} KB) in {result['_seconds']} s:",
          {k: len(v) for k, v in result.items() if isinstance(v, (dict, list))})


def compare(a: Path, b: Path) -> int:
    x, y = json.loads(a.read_text(encoding="utf-8")), json.loads(b.read_text(encoding="utf-8"))
    bad = 0
    for part in sorted((x.keys() | y.keys()) - {"_seconds"}):
        px, py = x.get(part), y.get(part)
        if px == py:
            print(f"{part}: identical ({len(px)} entries)")
            continue
        if isinstance(px, dict) and isinstance(py, dict):
            keys = sorted(k for k in px.keys() | py.keys() if px.get(k) != py.get(k))
        else:
            keys = [i for i in range(max(len(px or []), len(py or []))) if (px or [None] * (i + 1))[i:i + 1] != (py or [None] * (i + 1))[i:i + 1]]
        bad += len(keys)
        print(f"{part}: {len(keys)} DIFFER, e.g.")
        for k in keys[:3]:
            vx = px.get(k) if isinstance(px, dict) else px[k]
            vy = py.get(k) if isinstance(py, dict) else py[k]
            print(f"  {k}:\n    a={json.dumps(vx, ensure_ascii=False)[:400]}\n    b={json.dumps(vy, ensure_ascii=False)[:400]}")
    print("PARITY: identical" if not bad else f"PARITY: {bad} differences")
    return 1 if bad else 0


if __name__ == "__main__":
    if sys.argv[1] == "dump":
        dump(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
    else:
        sys.exit(compare(Path(sys.argv[2]), Path(sys.argv[3])))
