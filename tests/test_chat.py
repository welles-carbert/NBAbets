import pytest
from fastapi.testclient import TestClient

from backend import config
from backend.connectors import gemini


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FIXTURES", True)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "NBA_REQUEST_PAUSE", 0)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    from backend.main import app

    with TestClient(app) as c:
        c.post("/api/refresh?force=true")
        yield c


def test_offline_chat_summarizes_data(client):
    ids = [g["game_id"] for g in client.get("/api/games/today").json()["games"]]
    client.post("/api/evaluate", json={"game_ids": ids, "risk": "medium"})
    r = client.post("/api/chat", json={"message": "what are the picks?", "game_ids": ids})
    assert r.status_code == 200
    assert "AI chat is offline" in r.text and "#1" in r.text and "Sample Big (Out)" in r.text


def test_chat_streams_gemini_and_passes_context(client, monkeypatch):
    seen = {}
    monkeypatch.setattr(config, "GEMINI_API_KEY", "k")

    def fake_stream(message, history, context):
        seen["context"] = context
        yield "Hello "
        yield "there"

    monkeypatch.setattr(gemini, "chat_stream", fake_stream)
    r = client.post("/api/chat", json={"message": "hi", "history": [{"role": "user", "text": "x"}]})
    assert r.text == "Hello there"
    assert len(seen["context"]["games"]) == 2 and seen["context"]["games"][0]["candidates"]


def test_chat_error_is_reported_not_raised(client, monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "k")

    def boom(*a):
        raise RuntimeError("down")
        yield  # pragma: no cover

    monkeypatch.setattr(gemini, "chat_stream", boom)
    r = client.post("/api/chat", json={"message": "hi"})
    assert r.status_code == 200 and "could not answer" in r.text


def test_empty_message_rejected(client):
    assert client.post("/api/chat", json={"message": "  "}).status_code == 400
