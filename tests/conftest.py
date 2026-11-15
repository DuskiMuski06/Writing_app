import pytest


def pytest_configure(config):
    # `-m "not slow"` skips the checks that build the 2,000-card synthetic world.
    config.addinivalue_line("markers", "slow: builds the synthetic large world (minutes)")
    # A safety net: no test may write through the app's writer outside the temp
    # folder, whatever a test patches or forgets to (the real data never).
    import os
    import tempfile
    from app.storage import atomic
    temp = os.path.normcase(os.path.realpath(tempfile.gettempdir()))
    real_write = atomic._write

    def guarded(path, *args, **kwargs):
        if not os.path.normcase(os.path.realpath(path)).startswith(temp):
            raise RuntimeError(f"A test tried to write outside the temp folder: {path}")
        return real_write(path, *args, **kwargs)
    atomic._write = guarded
    real_staged = atomic.write_staged

    def guarded_staged(files):
        for path in files:
            if not os.path.normcase(os.path.realpath(path)).startswith(temp):
                raise RuntimeError(f"A test tried to write outside the temp folder: {path}")
        return real_staged(files)
    atomic.write_staged = guarded_staged
from fastapi.testclient import TestClient

from app.storage import paths


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """A throwaway data/worlds folder; nothing touches the real data."""
    worlds = tmp_path / "data" / "worlds"
    worlds.mkdir(parents=True)
    monkeypatch.setattr(paths, "DATA_DIR", worlds)
    monkeypatch.setenv("WORLDBUILDER_AUTOBACKUP", "0")  # no automatic backups unless a test asks
    from app.storage import backups
    backups.reset()
    from app.storage import restore
    restore.reset()
    from app.storage import history
    history.reset()
    from app.storage import changes, docsnapshot, snapshot
    snapshot.reset()
    docsnapshot.reset()
    changes.reset()
    from app import appearances, manuscript_index, map_index, mentions, search
    search.reset()
    map_index.reset()
    mentions.reset()
    appearances.reset()
    manuscript_index.reset()
    return worlds


@pytest.fixture
def client(data_dir):
    from app.main import app
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def world(client):
    return client.post("/api/worlds", json={"name": "Testworld"}).json()


def _box(pen):
    pen.moveTo((100, 0)); pen.lineTo((100, 500)); pen.lineTo((400, 500)); pen.lineTo((400, 0)); pen.closePath()


def build_font(cff: bool = False, flavor: str | None = None, chars: str = "abc\ue000") -> bytes:
    """A tiny placeholder font: one box glyph per character, nothing else."""
    import io
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.t2CharStringPen import T2CharStringPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    names = [".notdef"] + [f"g{i}" for i in range(len(chars))]
    builder = FontBuilder(1000, isTTF=not cff)
    builder.setupGlyphOrder(names)
    builder.setupCharacterMap({ord(c): f"g{i}" for i, c in enumerate(chars)})
    if cff:
        strings = {}
        for name in names:
            pen = T2CharStringPen(600, None)
            _box(pen)
            strings[name] = pen.getCharString()
        builder.setupCFF("Placeholder", {"FullName": "Placeholder"}, strings, {})
    else:
        glyphs = {}
        for name in names:
            pen = TTGlyphPen(None)
            _box(pen)
            glyphs[name] = pen.glyph()
        builder.setupGlyf(glyphs)
    builder.setupHorizontalMetrics({n: (600, 100) for n in names})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({"familyName": "Placeholder", "styleName": "Regular"})
    builder.setupOS2()
    builder.setupPost()
    if flavor:
        builder.font.flavor = flavor
    out = io.BytesIO()
    builder.save(out)
    return out.getvalue()


def build_png(size: int = 40) -> bytes:
    import io
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (size, size), (40, 40, 40)).save(out, "PNG")
    return out.getvalue()
