import pytest

from backend import config, db
from backend.connectors import nba_live
from backend.pipeline import evaluate, grade, ledger, refresh

BOX = {"status": 3, "home": {"tricode": "MIL", "score": 110, "players": [
           {"name": "A Player", "played": True, "pts": 28, "reb": 10, "ast": 3, "fg3m": 2},
           {"name": "Bench Guy", "played": False, "pts": 0, "reb": 0, "ast": 0, "fg3m": 0}]},
       "away": {"tricode": "BOS", "score": 108, "players": []}}


def bet(**kw):
    return {"market_type": "moneyline", "side": "MIL", "line": None, "subject": "game", **kw}


@pytest.mark.parametrize("b, expected", [
    (bet(), "won"),
    (bet(side="BOS"), "lost"),
    (bet(market_type="spread", side="MIL", line=-1.5), "won"),
    (bet(market_type="spread", side="MIL", line=-2.0), "void"),
    (bet(market_type="spread", side="BOS", line=1.5), "lost"),
    (bet(market_type="total", side="over", line=217.5), "won"),
    (bet(market_type="total", side="under", line=217.5), "lost"),
    (bet(market_type="player_points", side="over", line=27.5, subject="A Player"), "won"),
    (bet(market_type="player_rebounds", side="under", line=10.5, subject="A Player"), "won"),
    (bet(market_type="player_points", side="over", line=5.5, subject="Bench Guy"), "void"),
    (bet(market_type="player_points", side="over", line=5.5, subject="Nobody"), "void"),
])
def test_settle_rules(b, expected):
    assert grade.settle_one(b, BOX)[0] == expected


def test_parse_live_boxscore_shape():
    raw = {"gameStatus": 3, "gameStatusText": "Final",
           "homeTeam": {"teamTricode": "MIL", "score": 110, "players": [
               {"name": "A Player", "played": "1", "statistics": {"minutes": "PT34M12.00S", "points": 28,
                                                                "reboundsTotal": 10, "assists": 3, "threePointersMade": 2}},
               {"name": "Bench Guy", "played": "0", "statistics": {"minutes": "", "points": 0}}]},
           "awayTeam": {"teamTricode": "BOS", "score": 108, "players": []}}
    box = nba_live.parse_boxscore(raw)
    assert box["status"] == 3 and box["home"]["players"][0]["played"] and not box["home"]["players"][1]["played"]
    assert box["home"]["players"][0]["reb"] == 10


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FIXTURES", True)
    monkeypatch.setattr(config, "NBA_REQUEST_PAUSE", 0)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    c = db.connect(tmp_path / "t.db")
    db.init_db(c)
    refresh.run_refresh(c, force=True)
    return c


def test_end_to_end_grading_updates_bankroll(conn):
    ids = [r["game_id"] for r in conn.execute("SELECT game_id FROM games")]
    r = evaluate.run_evaluation(conn, ids, None, 10, 20, "medium")
    staked = sum(p["stake"] for p in r["picks"])
    g = grade.run_grading(conn)
    assert g["settled"] == len(r["picks"]) and g["still_open"] == 0
    s = ledger.summary(conn)
    returned = sum(d["credit"] for d in g["details"])
    assert s["balance"] == pytest.approx(config.STARTING_BANKROLL - staked + returned)
    assert s["won"] + s["lost"] + s["void"] == len(r["picks"])
    assert len(s["history"]) == len(r["picks"]) + 1
    assert grade.run_grading(conn)["settled"] == 0  # nothing left to settle
