import pytest

from backend import config, db
from backend.connectors import gemini
from backend.pipeline import evaluate, ledger, refresh


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FIXTURES", True)
    monkeypatch.setattr(config, "NBA_REQUEST_PAUSE", 0)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    c = db.connect(tmp_path / "t.db")
    db.init_db(c)
    refresh.run_refresh(c, force=True)
    return c


def _ids(c):
    return [r["game_id"] for r in c.execute("SELECT game_id FROM games")]


def test_american_odds():
    assert evaluate.american_odds(0.5) == "+100"
    assert evaluate.american_odds(0.6) == "-150"
    assert evaluate.american_odds(0.4) == "+150"


def test_offline_run_places_paper_bets(conn):
    r = evaluate.run_evaluation(conn, _ids(conn), None, 10, 20, "medium")
    assert r["ai_status"].startswith("offline")
    assert 1 <= len(r["picks"]) <= config.MAX_PICKS
    evs = [p["ev"] for p in r["picks"]]
    assert evs == sorted(evs, reverse=True)
    for p in r["picks"]:
        assert 10 <= p["stake"] <= 20 and p["edge"] >= 0.03 and p["bet_id"]
    assert ledger.balance(conn) == config.STARTING_BANKROLL - sum(p["stake"] for p in r["picks"])


def test_low_risk_only_game_lines(conn):
    r = evaluate.run_evaluation(conn, _ids(conn), None, 1, 10, "low")
    assert all(p["market_type"] in config.GAME_TYPES for p in r["picks"])


def test_max_two_per_game(conn):
    r = evaluate.run_evaluation(conn, _ids(conn), None, 1, 10, "high")
    games = [p["game_id"] for p in r["picks"]]
    assert all(games.count(g) <= config.MAX_PICKS_PER_GAME for g in games)


def test_rerun_does_not_double_bets(conn):
    evaluate.run_evaluation(conn, _ids(conn), None, 10, 20, "medium")
    n1 = conn.execute("SELECT COUNT(*) FROM paper_bets").fetchone()[0]
    r2 = evaluate.run_evaluation(conn, _ids(conn), None, 10, 20, "medium")
    assert conn.execute("SELECT COUNT(*) FROM paper_bets").fetchone()[0] == n1
    assert all(p.get("already_placed") for p in r2["picks"])


def test_gemini_adjustment_is_clamped(conn, monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")

    def fake(packet):
        return {c["id"]: {"adjusted_prob": 0.99, "confidence": "high", "pros": ["p"], "cons": ["c"]}
                for c in packet["candidates"]}

    monkeypatch.setattr(gemini, "evaluate_game", fake)
    r = evaluate.run_evaluation(conn, _ids(conn), None, 10, 20, "high", place=False)
    assert r["ai_status"] == "gemini"
    for p in r["picks"]:
        assert p["ai_prob"] <= p["model_prob"] + config.AI_MAX_SHIFT + 1e-9
        assert p["ai_source"] == "gemini"


def test_gemini_failure_falls_back(conn, monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")

    def boom(packet):
        raise TimeoutError("slow")

    monkeypatch.setattr(gemini, "evaluate_game", boom)
    r = evaluate.run_evaluation(conn, _ids(conn), None, 10, 20, "medium", place=False)
    assert r["ai_status"].startswith("partial")
    assert r["picks"] and all(p["ai_source"] == "offline" for p in r["picks"])


def test_bad_inputs(conn):
    with pytest.raises(evaluate.EvaluationError):
        evaluate.run_evaluation(conn, [], None, 10, 20, "medium")
    with pytest.raises(evaluate.EvaluationError):
        evaluate.run_evaluation(conn, _ids(conn), None, 10, 20, "yolo")
    with pytest.raises(evaluate.EvaluationError):
        evaluate.run_evaluation(conn, _ids(conn), ["player_points"], 10, 20, "low")


def test_markets_without_volume_still_qualify(conn):
    # Real Polymarket game markets often report liquidity but no volume.
    conn.execute("UPDATE markets SET volume = NULL")
    conn.commit()
    r = evaluate.run_evaluation(conn, _ids(conn), None, 10, 20, "medium", place=False)
    assert r["picks"], "markets with only liquidity must not be filtered out"
    conn.execute("UPDATE markets SET liquidity = NULL")
    conn.commit()
    r = evaluate.run_evaluation(conn, _ids(conn), None, 10, 20, "medium", place=False)
    assert r["picks"] and any("not reported" in c for p in r["picks"] for c in p["cons"])
