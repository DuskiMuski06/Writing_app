import pytest
from fastapi.testclient import TestClient

from app.storage import paths


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """A throwaway data/worlds folder; nothing touches the real data."""
    worlds = tmp_path / "data" / "worlds"
    worlds.mkdir(parents=True)
    monkeypatch.setattr(paths, "DATA_DIR", worlds)
    return worlds


@pytest.fixture
def client(data_dir):
    from app.main import app
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def world(client):
    return client.post("/api/worlds", json={"name": "Testworld"}).json()
