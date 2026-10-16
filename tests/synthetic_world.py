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
    from app.models import Card, CustomProperty, Link, Section, new_id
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
        sections = [Section(heading="Overview", body=_prose(rng, size // 2, mentionable, spellings))]
        if size > 200:
            sections.append(Section(heading=_word(rng).capitalize(), body=_prose(rng, size - size // 2, mentionable, spellings)))
        card_type = rng.choice(types)
        card = Card(
            id=ids[i], type=card_type, title=title, sections=sections,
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
                    sections=[Section(heading="Overview", body=_sentence(rng, [], []))])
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


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("data_dir", type=Path, help="a scratch data/worlds folder (never the real data)")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--manuscript", metavar="WORLD_ID", help="add the written chapters to a world already built")
    args = parser.parse_args(argv)
    if args.manuscript:
        written = add_manuscript(args.data_dir, args.manuscript, args.seed)
        print(f"{len(written)} chapters, {sum(written.values()):,} words")
        return
    print(build(args.data_dir, args.seed))


if __name__ == "__main__":
    main(sys.argv[1:])
