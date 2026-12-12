"""Final box scores from the NBA live feed (cdn.nba.com, via nba_api.live).

Unlike stats.nba.com, the live feed answers from any network. Returns a
small, stable shape that grading uses:

  {"status": 3, "status_text": "Final",
   "home": {"tricode": "MIL", "score": 112, "players": [{"name", "played", "pts", "reb", "ast", "fg3m"}]},
   "away": {...}}

status: 1 = not started, 2 = in progress, 3 = final.
"""
from .. import config
from . import _fixtures


def _minutes_played(raw: str | None) -> bool:
    # ISO duration such as 'PT34M12.00S'; '' or 'PT00M00.00S' means did not play
    if not raw:
        return False
    digits = "".join(ch for ch in raw if ch.isdigit())
    return bool(digits) and int(digits) > 0


def parse_boxscore(game: dict) -> dict:
    def team(t: dict) -> dict:
        players = []
        for p in t.get("players", []):
            s = p.get("statistics", {}) or {}
            played = str(p.get("played", "0")) == "1" and _minutes_played(s.get("minutes"))
            players.append({"name": p.get("name"), "played": played,
                            "pts": s.get("points", 0), "reb": s.get("reboundsTotal", 0),
                            "ast": s.get("assists", 0), "fg3m": s.get("threePointersMade", 0)})
        return {"tricode": t.get("teamTricode"), "score": t.get("score"), "players": players}

    return {"status": game.get("gameStatus"), "status_text": game.get("gameStatusText"),
            "home": team(game.get("homeTeam", {})), "away": team(game.get("awayTeam", {}))}


def fetch_boxscore(game_id: str) -> dict | None:
    """None when the game has no box score yet (not started)."""
    if config.FIXTURES:
        return _fixtures.load("boxscores.json").get(game_id)
    from nba_api.live.nba.endpoints import boxscore

    try:
        data = boxscore.BoxScore(game_id=game_id, timeout=config.NBA_TIMEOUT).get_dict()
    except Exception as exc:  # the feed returns an error page before tip-off
        if "403" in str(exc) or "404" in str(exc) or "Expecting value" in str(exc):
            return None
        raise
    return parse_boxscore(data.get("game", {}))
