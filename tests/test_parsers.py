import json
from datetime import date

from backend.connectors import nba_stats, polymarket


def test_parse_games_uses_gamecode_for_home_away():
    raw = {
        "GameHeader": [{"gameId": "1", "gameCode": "20261202/BOSMIL", "gameStatusText": "8:00 pm ET",
                        "gameTimeUTC": "2026-12-03T01:00:00Z"}],
        # Deliberately home-first to prove row order is not trusted.
        "LineScore": [
            {"gameId": "1", "teamId": 2, "teamName": "Bucks", "teamTricode": "MIL"},
            {"gameId": "1", "teamId": 1, "teamName": "Celtics", "teamTricode": "BOS"},
        ],
    }
    [g] = nba_stats.parse_games(raw, date(2026, 12, 2))
    assert (g["away_tricode"], g["home_tricode"]) == ("BOS", "MIL")
    assert g["game_date"] == "2026-12-02"


def test_parse_player_logs_skips_rows_without_player():
    raw = {"LeagueGameLog": [
        {"PLAYER_ID": 7, "PLAYER_NAME": "A", "GAME_ID": 22600001, "GAME_DATE": "2026-11-30", "PTS": "25", "MIN": 34},
        {"TEAM_ID": 1, "GAME_ID": 22600001},
    ]}
    rows = nba_stats.parse_player_logs(raw)
    assert len(rows) == 1 and rows[0]["pts"] == 25.0 and rows[0]["game_id"] == "22600001"


def test_normalize_type():
    n = polymarket.normalize_type
    assert n("moneyline") == "moneyline"
    assert n("spreads") == "spread"
    assert n("totals") == "total"
    assert n("points") == "player_points"
    assert n("rebounds") == "player_rebounds"
    assert n("assists") == "player_assists"
    assert n("first_half_moneyline").startswith("other:")
    assert n("team_totals").startswith("other:")
    assert n(None, "Player X: Points O/U 22.5") == "player_points"
    assert n(None, "Will the Nuggets win the title?") == "other:unlabeled"


def test_parse_dt_formats():
    assert polymarket.parse_dt("2026-12-03 01:00:00+00").hour == 1
    assert polymarket.parse_dt("2026-12-03T01:00:00Z").hour == 1
    assert polymarket.parse_dt("garbage") is None


GAMES = [
    {"game_id": "G1", "home_name": "Bucks", "away_name": "Celtics", "home_tricode": "MIL", "away_tricode": "BOS"},
    {"game_id": "G2", "home_name": "Trail Blazers", "away_name": "76ers", "home_tricode": "POR", "away_tricode": "PHI"},
]


def test_match_game_by_name_and_slug():
    assert polymarket.match_game({"title": "Celtics vs. Bucks", "slug": "x"}, GAMES) == "G1"
    assert polymarket.match_game({"title": "76ers vs. Trail Blazers"}, GAMES) == "G2"
    assert polymarket.match_game({"title": "?", "slug": "nba-phi-por-2026-12-02"}, GAMES) == "G2"
    assert polymarket.match_game({"title": "Knicks vs. Heat", "slug": "nba-nyk-mia"}, GAMES) is None


def test_parse_markets_filters_by_date_and_flattens():
    events = [
        {"id": 1, "title": "Celtics vs. Bucks", "slug": "nba-bos-mil-2026-12-02", "markets": [
            {"id": 11, "sportsMarketType": "totals", "line": "228.5", "outcomes": '["Over","Under"]',
             "outcomePrices": '["0.48","0.52"]', "volumeNum": 100, "gameStartTime": "2026-12-03 01:00:00+00"},
            {"id": 12, "sportsMarketType": "moneyline", "closed": True,
             "gameStartTime": "2026-12-03 01:00:00+00"},
        ]},
        {"id": 2, "title": "NBA Champion", "startTime": "2026-10-20T00:00:00Z",
         "markets": [{"id": 21, "outcomePrices": '["0.1","0.9"]'}]},
    ]
    rows = polymarket.parse_markets(events, date(2026, 12, 2), GAMES)
    assert len(rows) == 1  # closed market and futures event dropped
    r = rows[0]
    assert r["game_id"] == "G1" and r["market_type"] == "total" and r["line"] == 228.5
    assert json.loads(r["prices"]) == [0.48, 0.52]
