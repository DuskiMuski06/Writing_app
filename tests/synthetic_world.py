"""A large synthetic world for speed checks. Placeholder text only.

    python -m tests.synthetic_world <data dir> [--seed N]

writes one new world into <data dir> (a scratch folder, never the real data) and
prints its id. Everything is made from random syllables, so no real prose is
involved. The same seed gives the same world (apart from generated ids).

What it holds (the sizes the finding-and-connecting brief asks for):
- 2,000 cards with about 1 MB of section text, plus field values and custom
  properties; tags drawn from 40 with a few case/accent variants; some folders
- 500 of the cards related to each other by 1,500 links
- 300 dictionary words in two languages, with definitions, examples and sections
- 3 timelines with 100 entries each, some about cards, with notes
- 2 story plans: 100 chapters of 10 scenes, and 20 chapters of 6. Scenes have a
  point of view, a place and cards present drawn from a cast of 300 cards, and
  about 60% are dated (some spans), roughly following the telling order
- for the timeline overlays: a "Person" type with Born and Died (World dates),
  12 people, and a timeline of 2,000 entries, 30% about one of them and at a
  place (one of the plans' places), 20% spans
- with --manuscript <world id> (added to a world already built, and kept there
  like the rest): written text for the 100-chapter plan, exactly
  MANUSCRIPT_WORDS words a chapter, and one chapter of LONG_CHAPTER_WORDS words
  in the other plan
- with --map <world id> (--map-side N, default 4096; added to a world already
  built): one fully painted map, "Map 01", with 12 terrains, 50 territories over
  the whole picture, 2,000 pins and 20,000 stamps (fewer on a smaller map)
- with --family <world id> (added to a copy of a world already built: it changes
  the relation graph, so never to the kept world the graph checks expect): a
  family of FAMILY_CARDS cards, descended from one couple over up to ten generations, linked by parent-of and
  partner-of (the type is added to the world if it lacks it), with second
  partners, half-siblings, one cousin marriage (shared ancestry), a few
  siblings known only from sibling-of, and Born dates on most. Prints the card
  to centre the family layout on.
- with --hierarchy <world id> (to a copy too, after --family if both): an order
  of HIERARCHY_CARDS cards that had no relations, linked by member-of under one
  top card, up to six levels deep, with some cards in two groups and one loop;
  the groups are Factions, most with a Leader. Prints the top card.

Section text now and then repeats another card's title or alias, or a dictionary
word, so mention and detection scans have something to find.
"""

import argparse
import random
import sys
from pathlib import Path

CARDS = 2000
RELATED = 500
RELATIONS = 1500
WORDS = 300
TIMELINES = 3
ENTRIES = 100
PLANS = ((100, 10), (20, 6))  # (chapters, scenes per chapter)
CAST = 300                    # cards that appear in plans
PEOPLE = 12
BIG_TIMELINE = 2000
STATUSES = ["Idea", "Outlined", "Drafted", "Revised", "Done"]
PROSE_BYTES = 1_000_000
MANUSCRIPT_WORDS = 3_000      # each of the 100-chapter plan's chapters
LONG_CHAPTER_WORDS = 30_000   # the other plan's first chapter

SYLLABLES = ("ka", "ve", "ro", "li", "sen", "tor", "ma", "qu", "ith", "dal", "ne", "os", "ur", "bri", "an",
             "el", "zo", "fen", "gar", "hu", "ys", "mor", "tha", "pel", "cri", "wa", "lo", "dun", "esh", "ri")


def _word(rng: random.Random, lo: int = 1, hi: int = 3) -> str:
    return "".join(rng.choice(SYLLABLES) for _ in range(rng.randint(lo, hi)))


def _name(rng: random.Random, taken: set[str]) -> str:
    while True:
        parts = [_word(rng, 1, 3).capitalize() for _ in range(rng.choice((1, 1, 2, 2, 3)))]
        name = " ".join(parts)
        if len(name) >= 3 and name.lower() not in taken:
            taken.add(name.lower())
            return name


def _sentence(rng: random.Random, names: list[str], spellings: list[str]) -> str:
    words = []
    for _ in range(rng.randint(6, 18)):
        roll = rng.random()
        if roll < 0.025 and names:
            words.append(rng.choice(names))
        elif roll < 0.035 and spellings:
            words.append(rng.choice(spellings))
        else:
            words.append(_word(rng))
    return " ".join(words).capitalize() + rng.choice((".", ".", ".", "?", "!"))


def _prose(rng: random.Random, size: int, names: list[str], spellings: list[str]) -> str:
    out: list[str] = []
    length = 0
    while length < size:
        paragraph = " ".join(_sentence(rng, names, spellings) for _ in range(rng.randint(2, 6)))
        out.append(paragraph)
        length += len(paragraph) + 2
    text = "\n\n".join(out)
    return text[:size].rsplit(" ", 1)[0] + "." if len(text) > size else text


def build(data_dir: Path, seed: int = 7, cards: int = CARDS) -> str:
    """Write the world into data_dir and return its id."""
    from app.models import Card, CustomProperty, Link, new_id
    from app.schema_upgrade import section_row
    from app.storage import cards as card_store
    from app.storage import docs as doc_store
    from app.storage import folders as folder_store
    from app.storage import lexicon as lexicon_store
    from app.storage import paths, worlds

    paths.DATA_DIR = Path(data_dir).resolve()
    paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    world = worlds.create_world("Synthetic large world", "Generated for speed checks.")
    w = world.id

    folders = [folder_store.create_folder(w, f"Folder {_word(rng).capitalize()}").id for _ in range(6)]

    # Dictionary first, so card prose can use its spellings.
    spellings: list[str] = []
    taken_spellings: set[str] = set()
    for index, script in enumerate(("vellum", "dune")):
        language = lexicon_store.create_language(w, f"Language {_word(rng).capitalize()}", script)
        for _ in range(WORDS // 2):
            spelling = _word(rng, 2, 3)
            while spelling in taken_spellings:
                spelling = _word(rng, 2, 4)
            taken_spellings.add(spelling)
            spellings.append(spelling)
            lexicon_store.create_word(w, language.id, {
                "spelling": spelling,
                "pronunciation": _word(rng),
                "part_of_speech": rng.choice(("noun", "verb", "adjective")),
                "senses": [{"definition": _sentence(rng, [], []), "example": _sentence(rng, [], spellings[-20:])}
                           for _ in range(rng.randint(1, 3))],
                "sections": [{"heading": "Notes", "body": _sentence(rng, [], spellings[-20:])}] if rng.random() < 0.3 else [],
            })

    # Tags: a long tail, plus case and accent variants of the commonest ones.
    tag_pool = [_word(rng, 2, 3).capitalize() for _ in range(40)]
    variants = {tag_pool[0]: [tag_pool[0].lower(), tag_pool[0].upper()], tag_pool[1]: [tag_pool[1].lower()]}

    taken: set[str] = set()
    titles = [_name(rng, taken) for _ in range(cards)]
    aliases = {i: [_name(rng, taken)] for i in range(0, cards, 7)}
    mentionable = titles[:600] + [a for i in list(aliases)[:100] for a in aliases[i]]
    types = [t.id for t in world.card_types]

    # About PROSE_BYTES of section text: most cards short, a few long.
    sizes = [rng.choice((120, 200, 300, 400)) for _ in range(cards)]
    for i in rng.sample(range(cards), 12):
        sizes[i] = rng.randint(8_000, 30_000)
    scale = PROSE_BYTES / sum(sizes)
    sizes = [max(60, int(s * scale)) for s in sizes]

    ids = [new_id(title) for title in titles]
    for i, title in enumerate(titles):
        tags = []
        for _ in range(rng.choice((0, 1, 1, 2, 2, 3, 4))):
            tag = tag_pool[min(int(rng.paretovariate(1.2)) - 1, len(tag_pool) - 1)]
            if tag in variants and rng.random() < 0.15:
                tag = rng.choice(variants[tag])
            if tag not in tags:
                tags.append(tag)
        size = sizes[i]
        sections = [{"heading": "Overview", "body": _prose(rng, size // 2, mentionable, spellings)}]
        if size > 200:
            sections.append({"heading": _word(rng).capitalize(), "body": _prose(rng, size - size // 2, mentionable, spellings)})
        card_type = rng.choice(types)
        card = Card(
            id=ids[i], type=card_type, title=title, body=[section_row(s) for s in sections],
            aliases=aliases.get(i, []), tags=tags, folder_id=rng.choice(folders) if rng.random() < 0.3 else "",
            visible=rng.random() > 0.1,
            fields={"role": _word(rng)} if card_type == "character" else {},
            custom_properties=[CustomProperty(label="Note", value=_sentence(rng, mentionable, []))] if rng.random() < 0.1 else [],
        )
        card_store.save_card(w, card)

    # 1,500 links among the first 500 cards, each pair once.
    relation_ids = [r.id for r in world.relation_types]
    pairs: set[tuple[int, int]] = set()
    links: dict[int, list[Link]] = {}
    while len(pairs) < RELATIONS:
        a, b = rng.sample(range(RELATED), 2)
        if (a, b) in pairs or (b, a) in pairs:
            continue
        pairs.add((a, b))
        links.setdefault(a, []).append(Link(target_card_id=ids[b], relation=rng.choice(relation_ids)))
    for i, held in links.items():
        card = card_store.get_card(w, ids[i])
        card.links = held
        card_store.save_card(w, card)

    for t in range(TIMELINES):
        doc = doc_store.create_doc(w, "timeline", f"Timeline {_word(rng).capitalize()}", {})

        def add(data, t=t):
            data["entries"] = [{
                "id": f"e{t}x{n}",
                "title": _name(rng, set()),
                "card_id": ids[rng.randrange(cards)] if rng.random() < 0.4 else "",
                "start": {"era": "year", "year": rng.randint(1, 3000)},
                "note": _sentence(rng, mentionable, spellings),
                "lane": "",
            } for n in range(ENTRIES)]

        doc_store.edit_data(w, doc.id, add)

    # Story plans, added last so everything above is unchanged for a given seed.
    cast = rng.sample(range(cards), CAST)
    povs, places = cast[:25], cast[25:65]
    for p, (chapter_count, per_chapter) in enumerate(PLANS):
        doc = doc_store.create_doc(w, "plan", f"Book {_word(rng).capitalize()}", {})

        def fill(data, p=p, chapter_count=chapter_count, per_chapter=per_chapter):
            chapters = []
            year = rng.randint(100, 400)
            for c in range(chapter_count):
                scenes = []
                for s in range(per_chapter):
                    year += rng.choice((0, 0, 1, 1, 2, 5))
                    dated = rng.random() < 0.6
                    when = year - rng.randint(20, 200) if rng.random() < 0.05 else year  # now and then a flashback
                    scenes.append({
                        "id": f"p{p}c{c}s{s}",
                        "title": _name(rng, set()) if rng.random() < 0.8 else "",
                        "note": _sentence(rng, mentionable, spellings) if rng.random() < 0.7 else "",
                        "status": rng.choice(STATUSES),
                        "pov": ids[rng.choice(povs)] if rng.random() < 0.7 else "",
                        "place": ids[rng.choice(places)] if rng.random() < 0.75 else "",
                        "cards": [ids[i] for i in rng.sample(cast, rng.randint(0, 6))],
                        "start": {"era": "year", "year": max(1, when)} if dated else None,
                        "end": {"era": "year", "year": max(1, when) + rng.randint(1, 3)} if dated and rng.random() < 0.15 else None,
                    })
                chapters.append({"id": f"p{p}c{c}", "title": _name(rng, set()) if rng.random() < 0.5 else "",
                                 "note": _sentence(rng, mentionable, []) if rng.random() < 0.3 else "", "scenes": scenes})
            data["chapters"] = chapters

        doc_store.edit_data(w, doc.id, fill)

    # The overlays' test data, added last again: people with lifespans, and a big
    # timeline whose entries say where they were.
    from app.models import CardType, FieldDef, FieldKind
    from app.storage import types as type_store
    person = type_store.save_card_type(w, CardType(id="", name="Person", icon="user", fields=[
        FieldDef(key="", label="Born", kind=FieldKind.WORLD_DATE), FieldDef(key="", label="Died", kind=FieldKind.WORLD_DATE)]))
    born, died = (field.key for field in person.fields)
    people = []
    for _ in range(PEOPLE):
        birth = rng.randint(50, 2400)
        fields = {born: {"era": "year", "year": birth}}
        if rng.random() < 0.7:
            fields[died] = {"era": "year", "year": birth + rng.randint(20, 90)}
        card = Card(id=new_id("person"), type=person.id, title=_name(rng, taken), fields=fields,
                    body=[section_row({"heading": "Overview", "body": _sentence(rng, [], [])})])
        card_store.save_card(w, card)
        people.append(card.id)
    big = doc_store.create_doc(w, "timeline", "Timeline Large", {})

    def add_big(data):
        entries = []
        for n in range(BIG_TIMELINE):
            start = rng.randint(1, 3000)
            about = rng.random() < 0.3
            entries.append({
                "id": f"big{n}", "title": _name(rng, set()),
                "card_id": rng.choice(people) if about else (ids[rng.randrange(cards)] if rng.random() < 0.2 else ""),
                "place_id": ids[rng.choice(places)] if about else "",
                "start": {"era": "year", "year": start},
                "end": {"era": "year", "year": start + rng.randint(1, 30)} if rng.random() < 0.2 else None,
                "note": "", "lane": "",
            })
        data["entries"] = entries

    doc_store.edit_data(w, big.id, add_big)

    worlds.touch(w)
    return w


def _exact_words(rng: random.Random, count: int, names: list[str], spellings: list[str]) -> str:
    """Filler of exactly `count` words, in paragraphs, now and then naming a card."""
    paragraphs: list[str] = []
    total = 0
    while total < count:
        paragraph = " ".join(_sentence(rng, names, spellings) for _ in range(rng.randint(2, 6)))
        words = paragraph.split()
        if total + len(words) > count:
            words = words[: count - total]
            paragraph = " ".join(words) + "."
        paragraphs.append(paragraph)
        total += len(words)
    return "\n\n".join(paragraphs)


def add_manuscript(data_dir: Path, world_id: str, seed: int = 7) -> dict[str, int]:
    """Written text for the world's plans: the 100-chapter plan's chapters get
    MANUSCRIPT_WORDS words each, the other plan's first chapter LONG_CHAPTER_WORDS.
    Saved through the app's own path. Returns {chapter key: words}."""
    from app.storage import cards as card_store
    from app.storage import docs as doc_store
    from app.storage import lexicon as lexicon_store
    from app.storage import manuscript, paths

    paths.DATA_DIR = Path(data_dir).resolve()
    rng = random.Random(seed * 1000 + 3)
    names = [c.title for c in card_store.all_cards(world_id)[:400]]
    spellings = [w.spelling for w in lexicon_store.all_words(world_id)[:100]]
    plan_docs = sorted((d for d in doc_store.all_docs(world_id) if d.kind == "plan"),
                       key=lambda d: -len(d.data.get("chapters", [])))
    written: dict[str, int] = {}
    big, other = plan_docs[0], plan_docs[1]
    for chapter in big.data["chapters"]:
        current = manuscript.get(world_id, big.id, chapter["id"])
        text = _exact_words(rng, MANUSCRIPT_WORDS, names, spellings)
        manuscript.save(world_id, big.id, chapter["id"], text, current.revision if current else 0)
        written[manuscript.key(big.id, chapter["id"])] = MANUSCRIPT_WORDS
    long_chapter = other.data["chapters"][0]["id"]
    current = manuscript.get(world_id, other.id, long_chapter)
    manuscript.save(world_id, other.id, long_chapter, _exact_words(rng, LONG_CHAPTER_WORDS, names, spellings),
                    current.revision if current else 0)
    written[manuscript.key(other.id, long_chapter)] = LONG_CHAPTER_WORDS
    return written


MAP_SIDE = 4096
MAP_TERRAINS = 12
MAP_TERRITORIES = 50
MAP_PINS = 2000
MAP_STAMPS = 20000
MAP_STAMP_KINDS = 8
LOW = 256  # the territories' Voronoi grid


def _hex(r: float, g: float, b: float) -> str:
    return "#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255))


def _noise(rng: random.Random, side: int, sizes: tuple, alphas: tuple):
    """Smooth noise as a greyscale image: small random images, each stretched to
    side x side with bicubic resampling and blended in, coarse to fine."""
    from PIL import Image
    acc = None
    for n, alpha in zip(sizes, alphas):
        n = max(2, min(n, side))
        small = Image.frombytes("L", (n, n), bytes(rng.randrange(256) for _ in range(n * n)))
        big = small.resize((side, side), Image.BICUBIC)
        acc = big if acc is None else Image.blend(acc, big, alpha)
    return acc


def _plane_chunks(plane: bytes, side: int, width: int):
    """Yield (cx, cy, raw bytes of that chunk) from a plane of `width` bytes a
    cell, cut by slicing rows."""
    from app.map_format import CHUNK
    row = side * width
    step = CHUNK * width
    for cy in range(side // CHUNK):
        for cx in range(side // CHUNK):
            start = cy * CHUNK * row + cx * step
            yield cx, cy, b"".join(plane[start + r * row:start + r * row + step] for r in range(CHUNK))


def _write_layer(world_id: str, map_id: str, layer: str, keyframe: str, kind: int, chunks) -> tuple[int, int]:
    """Group packed chunks into region files and write them. Returns (files, bytes)."""
    from app import map_format
    from app.storage import atomic, paths
    regions: dict[tuple[int, int], dict[int, bytes]] = {}
    for cx, cy, payload in chunks:
        rx, ry, index = map_format.region_of(cx, cy)
        regions.setdefault((rx, ry), {})[index] = payload
    total = 0
    for (rx, ry), held in sorted(regions.items()):
        data = map_format.write_region(kind, held)
        atomic.write_bytes(paths.region_file(world_id, map_id, layer, rx, ry, keyframe), data)
        total += len(data)
    return len(regions), total


def add_map(data_dir: Path, world_id: str, seed: int = 7, side: int = MAP_SIDE) -> dict:
    """One fully painted map, "Map 01", added to a world already built: ground
    (terrain and elevation from seeded smooth noise), a political layer of 50
    territories, pins linked to cards, and stamps. Smaller `side`s scale the pins
    and stamps down. Returns a summary."""
    import colorsys
    import time
    from PIL import Image, ImageOps
    from app import doc_kinds, map_format, maps
    from app.map_format import GROUND, POLITICAL
    from app.models import Document, new_id
    from app.storage import atomic, paths
    from app.storage import docs as doc_store
    from app.storage import maps as map_store

    started = time.perf_counter()
    paths.DATA_DIR = Path(data_dir).resolve()
    if not (isinstance(side, int) and 64 <= side <= 4096 and side % 64 == 0):
        raise ValueError("The side must be a multiple of 64 from 64 to 4096.")
    if not paths.world_dir(world_id).is_dir():
        raise ValueError(f"There is no world folder for {world_id!r} in {paths.DATA_DIR}.")
    for doc in doc_store.all_docs(world_id):
        if doc.kind == "map" and doc.title == "Map 01":
            raise ValueError(f"The world already has a map titled 'Map 01' ({doc.id}); not adding a second.")
    card_ids = sorted(p.stem for p in paths.cards_dir(world_id).glob("*.json"))
    if not card_ids:
        raise ValueError("The world has no cards to link pins and territories to.")
    rng = random.Random(seed * 1000 + 5)

    # The terrain library: 12 terrains, two of them water. An existing file is kept.
    terrain_ids = [f"terrain-{chr(97 + i)}" for i in range(MAP_TERRAINS)]
    library_path = paths.map_terrains_file(world_id)
    existing = atomic.read_json(library_path)
    if existing is not None:
        have = [t.get("id") for t in existing.get("terrains", [])] if isinstance(existing, dict) else []
        if sorted(have) != sorted(terrain_ids):
            raise ValueError(f"{library_path} exists but does not hold exactly {terrain_ids[0]} to {terrain_ids[-1]}; left alone.")
    else:
        terrains = []
        for i, tid in enumerate(terrain_ids):
            hue = (0.58 if i == 0 else 0.5) if i < 2 else ((i - 2) * 0.09 + 0.02) % 1.0
            ramp = [_hex(*colorsys.hls_to_rgb(hue, light, 0.55)) for light in (0.25, 0.4, 0.55, 0.72)]
            terrains.append({"id": tid, "name": f"Terrain {chr(65 + i)}", "ramp": ramp, "priority": i, "is_water": i < 2})
        library = maps.TerrainLibrary.model_validate({"terrains": terrains}).model_dump(mode="json")
        atomic.write_json(library_path, library)

    territories = [{"id": n + 1, "card_id": card_ids[n % len(card_ids)],
                    "color": _hex(*colorsys.hls_to_rgb(rng.random(), rng.uniform(0.35, 0.65), 0.6))}
                   for n in range(MAP_TERRITORIES)]
    manifest = doc_kinds.clean_data("map", {
        "width": side, "height": side, "seed": seed, "default_elevation": 128, "sea_level": 0,
        "terrains": terrain_ids, "territories": territories})
    doc = Document(id=new_id("Map 01"), kind="map", title="Map 01", data=manifest)
    map_id = doc.id

    # Ground: elevation is smooth noise, evened out so each band covers about the
    # same area. The two lowest bands are the water terrains; the rest is ten bands
    # of elevation mixed with a second noise field, so borders wander.
    elevation = ImageOps.equalize(_noise(rng, side, (6, 12, 24, 48, 96, 192), (0, 0.4, 0.3, 0.22, 0.15, 0.1)))
    other = ImageOps.equalize(_noise(rng, side, (5, 10, 20, 40, 80), (0, 0.4, 0.3, 0.2, 0.12)))
    water = elevation.point([1 if v < 21 else 2 if v < 43 else 0 for v in range(256)])
    land = ImageOps.equalize(Image.blend(elevation, other, 0.4)).point([3 + v * 10 // 256 for v in range(256)])
    sea = elevation.point([0 if v < 43 else 255 for v in range(256)])
    terrain_plane = Image.composite(land, water, sea).tobytes()
    elevation_plane = elevation.tobytes()
    del water, land, sea, other, elevation

    # Territories: nearest of 50 seed points on a LOW x LOW grid, borders bent by
    # a noise field, then stretched to the map's size.
    low = min(LOW, side)
    seeds = [(rng.uniform(0, low), rng.uniform(0, low)) for _ in range(MAP_TERRITORIES)]
    bend_x = list(_noise(rng, low, (4, 8, 16), (0, 0.4, 0.3)).tobytes())
    bend_y = list(_noise(rng, low, (4, 8, 16), (0, 0.4, 0.3)).tobytes())
    amp = low * 0.1 / 128
    labels = bytearray(low * low)
    for _attempt in range(30):
        for y in range(low):
            for x in range(low):
                i = y * low + x
                px, py = x + (bend_x[i] - 128) * amp, y + (bend_y[i] - 128) * amp
                labels[i] = 1 + min(range(MAP_TERRITORIES), key=lambda s: (seeds[s][0] - px) ** 2 + (seeds[s][1] - py) ** 2)
        missing = [s for s in range(MAP_TERRITORIES) if (s + 1) not in labels]
        if not missing:
            break
        for s in missing:  # a seed that won no cell is put somewhere else, deterministically
            seeds[s] = (rng.uniform(0, low), rng.uniform(0, low))
    else:
        # Still short: hand each missing value one cell taken from the biggest territory.
        for s in [s for s in range(MAP_TERRITORIES) if (s + 1) not in labels]:
            counts = {v: labels.count(v) for v in set(labels)}
            labels[labels.index(max(counts, key=counts.get))] = s + 1
    low_plane = Image.frombytes("L", (low, low), bytes(labels)).resize((side, side), Image.NEAREST).tobytes()
    political_plane = bytearray(side * side * 2)
    political_plane[0::2] = low_plane
    political_plane = bytes(political_plane)

    # Region files.
    ground_chunks = ((cx, cy, map_format.pack_chunk(map_format.ground_raw(t, e)))
                     for (cx, cy, t), (_, _, e) in zip(_plane_chunks(terrain_plane, side, 1), _plane_chunks(elevation_plane, side, 1)))
    ground_files, ground_bytes = _write_layer(world_id, map_id, "ground", "base", GROUND, ground_chunks)
    political_chunks = ((cx, cy, map_format.pack_chunk(raw)) for cx, cy, raw in _plane_chunks(political_plane, side, 2))
    political_files, political_bytes = _write_layer(world_id, map_id, "political", "base", POLITICAL, political_chunks)

    # Overlays.
    factor = (side / MAP_SIDE) ** 2
    pin_count, stamp_count = max(1, round(MAP_PINS * factor)), max(1, round(MAP_STAMPS * factor))
    pins = [{"id": f"pin-{n + 1:04d}", "x": round(rng.uniform(0, side), 2), "y": round(rng.uniform(0, side), 2),
             "icon": "", "color": _hex(*colorsys.hls_to_rgb(rng.random(), 0.5, 0.7)),
             "card_id": card_ids[n % len(card_ids)]} for n in range(pin_count)]
    stamps = [{"id": f"stamp-{n + 1:05d}", "stamp": f"stamp-{rng.randint(1, MAP_STAMP_KINDS):02d}",
               "x": rng.randrange(side), "y": rng.randrange(side), "flip": rng.random() < 0.5} for n in range(stamp_count)]
    overlays = maps.clean_overlays({"layers": [{"id": "layer-01", "name": "Layer 01", "pins": pins}], "stamps": stamps})
    overlay_data = map_store.overlays_bytes(overlays)
    atomic.write_bytes(paths.map_overlays_file(world_id, map_id), overlay_data)

    doc_store.save_doc(world_id, doc)  # last, so a map that shows up in the list is whole
    summary = {
        "map_id": map_id, "side": side,
        "ground_files": ground_files, "ground_bytes": ground_bytes,
        "political_files": political_files, "political_bytes": political_bytes,
        "overlays_bytes": len(overlay_data), "pins": pin_count, "stamps": stamp_count,
        "seconds": round(time.perf_counter() - started, 1),
    }
    print(summary)
    return summary


FAMILY_CARDS = 500


def add_family(data_dir: Path, world_id: str, seed: int = 7) -> dict:
    """The family for the family layout's speed check (§24): FAMILY_CARDS cards
    that had no relations, retyped as people, linked over up to ten generations."""
    from app.models import Link, RelationType
    from app.storage import cards as card_store
    from app.storage import paths, worlds

    paths.DATA_DIR = Path(data_dir).resolve()
    rng = random.Random(seed + 24)
    world = worlds.get_world(world_id)
    if not any(t.id == "partner-of" for t in world.relation_types):
        world = worlds.set_relation_types(world_id, [*world.relation_types,
                                                     RelationType(id="partner-of", label="partner of", inverse="", symmetric=True)])
    person = next(t for t in world.card_types if t.name == "Person")
    born = next(f.key for f in person.fields if f.label == "Born")
    cards = {c.id: c for c in card_store.list_cards(world_id)}
    linked = {c.id for c in cards.values() if c.links} | {l.target_card_id for c in cards.values() for l in c.links}
    free = sorted(cid for cid, c in cards.items() if cid not in linked and c.type != person.id)
    if len(free) < FAMILY_CARDS:
        raise ValueError(f"only {len(free)} cards without relations")
    pool = iter(free[:FAMILY_CARDS])
    used: list[str] = []
    gen_of: dict[str, int] = {}
    links: dict[str, list[Link]] = {}

    def take(gen: int) -> str | None:
        cid = next(pool, None)
        if cid:
            used.append(cid)
            gen_of[cid] = gen
        return cid

    def link(a: str, b: str, relation: str) -> None:
        links.setdefault(a, []).append(Link(target_card_id=b, relation=relation))

    # One founding couple, so a single family layout can reach every card.
    founders = (take(0), take(0))
    link(*founders, "partner-of")
    couples: list[tuple[str, str]] = [founders]
    for gen in range(1, 10):
        next_couples: list[tuple[str, str]] = []
        for a, b in couples:
            for _ in range(rng.randint(2, 4)):
                kid = take(gen)
                if not kid:
                    break
                link(a, kid, "parent-of")
                link(b, kid, "parent-of")
                if rng.random() < 0.85:
                    mate = take(gen)
                    if mate:
                        link(kid, mate, "partner-of")
                        next_couples.append((kid, mate))
            # Now and then a second partner, and a half-sibling from them.
            if rng.random() < 0.12:
                other = take(gen - 1)
                half = take(gen)
                if other and half:
                    link(a, other, "partner-of")
                    link(a, half, "parent-of")
                    link(other, half, "parent-of")
        couples = next_couples
        if not couples:
            break
    by_gen: dict[int, list[str]] = {}
    for cid, gen in gen_of.items():
        by_gen.setdefault(gen, []).append(cid)
    # A cousin marriage: two grandchildren of the same couple marry (shared ancestry).
    cousins = [c for c in by_gen.get(3, []) if not any(l.relation == "partner-of" for l in links.get(c, []))][:2]
    if len(cousins) == 2:
        link(cousins[0], cousins[1], "partner-of")
    # A few siblings known only from sibling-of (no parents recorded).
    for cid in by_gen.get(0, [])[:3]:
        extra = take(0)
        if extra:
            link(cid, extra, "sibling-of")
    for cid in used:
        card = card_store.get_card(world_id, cid)
        card.type = person.id
        if rng.random() < 0.75:
            card.fields = {**card.fields, born: {"era": "year", "year": 100 + gen_of[cid] * 28 + rng.randint(0, 20)}}
        card.links = links.get(cid, [])
        card_store.save_card(world_id, card)
    centre = by_gen.get(4, used)[0]
    summary = {"cards": len(used), "generations": max(gen_of.values()) + 1, "founder": founders[0],
               "links": sum(len(v) for v in links.values()), "centre": centre, "centre_title": cards[centre].title}
    print(summary)
    return summary


HIERARCHY_CARDS = 500


def add_hierarchy(data_dir: Path, world_id: str, seed: int = 7) -> dict:
    """The order for the hierarchy layout's speed check (§24): HIERARCHY_CARDS
    cards that had no relations, linked by member-of under one top card."""
    from app.models import Link
    from app.storage import cards as card_store
    from app.storage import paths, worlds

    paths.DATA_DIR = Path(data_dir).resolve()
    rng = random.Random(seed + 25)
    world = worlds.get_world(world_id)
    faction = next(t for t in world.card_types if t.id == "faction" or t.name == "Faction")
    leader_key = next((f.key for f in faction.fields if f.key == "leader"), None)
    cards = {c.id: c for c in card_store.list_cards(world_id)}
    linked = {c.id for c in cards.values() if c.links} | {l.target_card_id for c in cards.values() for l in c.links}
    free = sorted(cid for cid, c in cards.items() if cid not in linked)
    if len(free) < HIERARCHY_CARDS + 40:
        raise ValueError(f"only {len(free)} cards without relations")
    pool = iter(free[:HIERARCHY_CARDS])
    leaders = free[HIERARCHY_CARDS:HIERARCHY_CARDS + 40]  # left unlinked: only named in Leader fields
    level_of: dict[str, int] = {}
    links: dict[str, list[Link]] = {}

    def take(level: int) -> str | None:
        cid = next(pool, None)
        if cid:
            level_of[cid] = level
        return cid

    top = take(0)
    groups = [top]
    for level in range(1, 6):
        next_groups: list[str] = []
        for group in groups:
            for _ in range(rng.randint(2, 5)):
                member = take(level)
                if not member:
                    break
                links.setdefault(member, []).append(Link(target_card_id=group, relation="member-of"))
                if level < 5 and rng.random() < 0.7:
                    next_groups.append(member)
        groups = next_groups
        if not groups:
            break
    for cid in pool:  # what's left: members of a group at random
        group = rng.choice([g for g, lv in level_of.items() if lv < 5])
        level_of[cid] = level_of[group] + 1
        links.setdefault(cid, []).append(Link(target_card_id=group, relation="member-of"))
    by_level: dict[int, list[str]] = {}
    for cid, level in level_of.items():
        by_level.setdefault(level, []).append(cid)
    # Some cards in a second group, and one loop (a group inside its own member).
    for cid in rng.sample(by_level.get(3, []), min(12, len(by_level.get(3, [])))):
        other = rng.choice(by_level[2])
        if all(l.target_card_id != other for l in links[cid]):
            links[cid].append(Link(target_card_id=other, relation="member-of"))
    kids: dict[str, list[str]] = {}
    for cid, held in links.items():
        kids.setdefault(held[0].target_card_id, []).append(cid)
    first = next((g for g in by_level.get(1, []) if any(kids.get(k) for k in kids.get(g, []))), None)
    deep = next((g for k in kids.get(first, []) for g in kids.get(k, [])), None) if first else None
    if deep and first:  # first stands inside deep, which is inside first: a loop
        links.setdefault(first, []).append(Link(target_card_id=deep, relation="member-of"))
    holders = {l.target_card_id for v in links.values() for l in v}
    for cid in level_of:
        card = card_store.get_card(world_id, cid)
        if cid in holders:
            card.type = faction.id
            if leader_key and rng.random() < 0.8:
                card.fields = {**card.fields, leader_key: rng.choice(leaders)}
        card.links = links.get(cid, [])
        card_store.save_card(world_id, card)
    summary = {"cards": len(level_of), "levels": max(level_of.values()) + 1, "top": top,
               "links": sum(len(v) for v in links.values()), "centre": by_level[1][0], "groups": len(holders)}
    print(summary)
    return summary


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("data_dir", type=Path, help="a scratch data/worlds folder (never the real data)")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--manuscript", metavar="WORLD_ID", help="add the written chapters to a world already built")
    parser.add_argument("--map", metavar="WORLD_ID", help="add one fully painted map to a world already built")
    parser.add_argument("--map-side", type=int, default=MAP_SIDE, help="the map's side in cells (a multiple of 64, up to 4096)")
    parser.add_argument("--family", metavar="WORLD_ID", help="add the family for the family layout's speed check (a copy of a built world)")
    parser.add_argument("--hierarchy", metavar="WORLD_ID", help="add the order for the hierarchy layout's speed check (a copy of a built world)")
    args = parser.parse_args(argv)
    if args.hierarchy:
        try:
            add_hierarchy(args.data_dir, args.hierarchy, args.seed)
        except ValueError as exc:
            sys.exit(f"Not added: {exc}")
        return
    if args.family:
        try:
            add_family(args.data_dir, args.family, args.seed)
        except ValueError as exc:
            sys.exit(f"Not added: {exc}")
        return
    if args.map:
        try:
            add_map(args.data_dir, args.map, args.seed, args.map_side)
        except ValueError as exc:
            sys.exit(f"Not added: {exc}")
        return
    if args.manuscript:
        written = add_manuscript(args.data_dir, args.manuscript, args.seed)
        print(f"{len(written)} chapters, {sum(written.values()):,} words")
        return
    print(build(args.data_dir, args.seed))


if __name__ == "__main__":
    main(sys.argv[1:])
