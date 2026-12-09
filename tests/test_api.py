"""End-to-end test of the API using the bundled sample data (no network)."""
import pytest
from fastapi.testclient import TestClient

from backend import config


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FIXTURES", True)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "NBA_REQUEST_PAUSE", 0)
    from backend.main import app

    with TestClient(app) as c:
        yield c


def test_refresh_then_games(client):
    r = client.post("/api/refresh?force=true").json()
    assert r["ok"], r
    assert r["nba_games"]["rows"] == 2
    assert r["polymarket"]["unmatched"] == 0

    games = client.get("/api/games/today").json()["games"]
    assert [g["away_tricode"] + "@" + g["home_tricode"] for g in games] == ["BOS@MIL", "LAL@DEN"]
    assert games[0]["markets"]["moneyline"] == 1
    assert games[0]["markets"]["player_points"] == 2
    assert "other:first_half_moneyline" in games[0]["markets"]

    gid = games[1]["game_id"]
    totals = client.get(f"/api/games/{gid}/markets", params={"market_type": "total"}).json()["markets"]
    assert totals[0]["line"] == 231.5 and totals[0]["prices"] == [0.5, 0.5]


def test_second_refresh_is_skipped_when_fresh(client):
    client.post("/api/refresh?force=true")
    r = client.post("/api/refresh").json()
    assert r["skipped"]
    assert client.get("/api/status").json()["stale"] is False


def test_unknown_game_404(client):
    assert client.get("/api/games/nope/markets").status_code == 404


def test_frontend_served(client):
    assert "NBAbets" in client.get("/").text
