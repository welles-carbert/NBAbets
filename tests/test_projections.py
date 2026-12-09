import json

import pytest

from backend import config, db
from backend.pipeline import markets as mk
from backend.pipeline import projections as pj
from backend.pipeline import refresh

GAME = {"game_id": "G", "game_date": "2026-12-09", "home_team_id": 1, "away_team_id": 2,
        "home_tricode": "MIL", "home_name": "Bucks", "away_tricode": "BOS", "away_name": "Celtics"}


def test_name_key_normalizes():
    assert mk.name_key("Nikola Jokić") == "nikola jokic"
    assert mk.name_key("Jaren Jackson Jr.") == "jaren jackson"
    assert mk.name_key("O'Neale, Royce") == "o neale royce"


def test_interpret_spread_line_applies_to_first_outcome():
    m = {"market_type": "spread", "outcomes": '["Bucks","Celtics"]', "line": -1.5, "question": "Spread: Bucks (-1.5)"}
    a, b = mk.interpret(m, GAME)
    assert (a["side"], a["line"]) == ("MIL", -1.5)
    assert (b["side"], b["line"]) == ("BOS", 1.5)


def test_interpret_prop_reads_player_and_line_from_question():
    m = {"market_type": "player_points", "outcomes": '["Over","Under"]', "line": None,
         "question": "Some Player: Points O/U 22.5"}
    over, under = mk.interpret(m, GAME)
    assert over["subject"] == "Some Player" and over["line"] == 22.5 and under["side"] == "under"


def test_interpret_rejects_unknown_team():
    m = {"market_type": "moneyline", "outcomes": '["Knicks","Celtics"]'}
    assert mk.interpret(m, GAME) is None


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FIXTURES", True)
    monkeypatch.setattr(config, "NBA_REQUEST_PAUSE", 0)
    c = db.connect(tmp_path / "t.db")
    db.init_db(c)
    refresh.run_refresh(c, force=True)
    return c


def _proj(c, market_id):
    return db.rows_to_dicts(c.execute("SELECT * FROM projections WHERE market_id = ?", (market_id,)))[0]


def test_moneyline_sums_to_one_and_favors_better_team(conn):
    p = _proj(conn, "m-101-ml")            # Celtics (net +9.1) at Bucks (net +0.7)
    assert abs(sum(p["probs"]) - 1) < 1e-3
    assert p["probs"][0] > 0.5             # outcome 0 = Celtics


def test_spread_sides_are_complements(conn):
    p = _proj(conn, "m-101-sp")
    assert abs(sum(p["probs"]) - 1) < 1e-3


def test_prop_projection_uses_recent_games(conn):
    p = _proj(conn, "m-101-rb1")
    assert p["method"].startswith("last10")
    assert 8 < p["mean"] < 16 and p["sd"] >= config.PROP_SD_FLOOR["reb"]


def test_out_player_is_skipped(conn):
    conn.execute("INSERT INTO injuries VALUES (?,?,?,?,?,?,?,?)",
                 ("sample wing", "BOS", config.nba_today().isoformat(), "Sample Wing", "Out", "Ankle", "x", "t"))
    conn.commit()
    pj.run_projections(conn)
    p = _proj(conn, "m-101-pp2")
    assert p["method"] == "skipped-out" and p["probs"] == [None, None]
