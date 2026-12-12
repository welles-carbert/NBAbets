"""NBA stats connector (stats.nba.com via the nba_api package).

Pulls three things, each in ONE request:
  1. Today's slate (ScoreboardV3)
  2. Team form over the last N games (LeagueDashTeamStats, Advanced)
  3. Every player's game logs since a start date (LeagueGameLog, player mode)

Important: stats.nba.com does not answer most cloud/datacenter IPs. Run this on
a home or campus network. If you must run elsewhere, set NBA_API_PROXY in .env.

Connectors only fetch and shape data; saving happens in pipeline/refresh.py.
"""
import time
from datetime import date

from .. import config
from . import _fixtures


def _pause() -> None:
    if not config.FIXTURES:
        time.sleep(config.NBA_REQUEST_PAUSE)


def _num(v):
    try:
        return None if v is None or v == "" else float(v)
    except (TypeError, ValueError):
        return None


# ---------- 1. Today's games ----------

def fetch_games(game_date: date) -> list[dict]:
    if config.FIXTURES:
        raw = _fixtures.load("nba_scoreboard.json")
    else:
        from nba_api.stats.endpoints import scoreboardv3

        raw = scoreboardv3.ScoreboardV3(
            game_date=game_date.isoformat(), timeout=config.NBA_TIMEOUT
        ).get_normalized_dict()
    return parse_games(raw, game_date)


def parse_games(raw: dict, game_date: date) -> list[dict]:
    """raw = {'GameHeader': [...], 'LineScore': [...]} from ScoreboardV3.

    Home/away comes from gameCode ('YYYYMMDD/AWYHOM'), which is stable across
    NBA endpoints, rather than relying on LineScore row order.
    """
    now = config.utc_now_iso()
    teams_by_game: dict[str, list[dict]] = {}
    for row in raw.get("LineScore", []):
        teams_by_game.setdefault(str(row["gameId"]), []).append(row)

    games = []
    for h in raw.get("GameHeader", []):
        gid = str(h["gameId"])
        teams = teams_by_game.get(gid, [])
        code = str(h.get("gameCode") or "")
        pair = code.split("/")[-1] if "/" in code else ""
        away_tri, home_tri = (pair[:3], pair[3:6]) if len(pair) == 6 else (None, None)

        by_tri = {t.get("teamTricode"): t for t in teams}
        home = by_tri.get(home_tri) or (teams[1] if len(teams) > 1 else {})
        away = by_tri.get(away_tri) or (teams[0] if teams else {})

        games.append({
            "game_id": gid,
            "game_date": game_date.isoformat(),
            "tip_utc": h.get("gameTimeUTC"),
            "status": h.get("gameStatusText"),
            "home_team_id": home.get("teamId"),
            "home_tricode": home.get("teamTricode"),
            "home_name": home.get("teamName"),
            "away_team_id": away.get("teamId"),
            "away_tricode": away.get("teamTricode"),
            "away_name": away.get("teamName"),
            "updated_at": now,
        })
    return games


# ---------- 2. Team form ----------

def fetch_team_form(season: str, last_n: int = 10) -> list[dict]:
    if config.FIXTURES:
        raw = _fixtures.load("nba_team_form.json")
    else:
        from nba_api.stats.endpoints import leaguedashteamstats

        _pause()
        raw = leaguedashteamstats.LeagueDashTeamStats(
            season=season,
            measure_type_detailed_defense="Advanced",
            per_mode_detailed="PerGame",
            last_n_games=last_n,
            timeout=config.NBA_TIMEOUT,
        ).get_normalized_dict()
    return parse_team_form(raw, season, last_n)


def parse_team_form(raw: dict, season: str, last_n: int) -> list[dict]:
    now = config.utc_now_iso()
    out = []
    for r in raw.get("LeagueDashTeamStats", []):
        out.append({
            "team_id": r.get("TEAM_ID"),
            "team_name": r.get("TEAM_NAME"),
            "season": season,
            "last_n": last_n,
            "gp": r.get("GP"),
            "w": r.get("W"),
            "l": r.get("L"),
            "off_rating": _num(r.get("OFF_RATING")),
            "def_rating": _num(r.get("DEF_RATING")),
            "net_rating": _num(r.get("NET_RATING")),
            "pace": _num(r.get("PACE")),
            "updated_at": now,
        })
    return out


# ---------- 3. Player game logs (bulk) ----------

def fetch_player_logs(season: str, date_from: date) -> list[dict]:
    if config.FIXTURES:
        raw = _fixtures.load("nba_player_logs.json")
    else:
        from nba_api.stats.endpoints import leaguegamelog

        _pause()
        raw = leaguegamelog.LeagueGameLog(
            season=season,
            player_or_team_abbreviation="P",
            date_from_nullable=date_from.strftime("%m/%d/%Y"),
            timeout=config.NBA_TIMEOUT,
        ).get_normalized_dict()
    return parse_player_logs(raw)


def parse_player_logs(raw: dict) -> list[dict]:
    now = config.utc_now_iso()
    out = []
    for r in raw.get("LeagueGameLog", []):
        if r.get("PLAYER_ID") is None:
            continue
        out.append({
            "player_id": r["PLAYER_ID"],
            "game_id": str(r.get("GAME_ID")),
            "player_name": r.get("PLAYER_NAME"),
            "team_id": r.get("TEAM_ID"),
            "team_tricode": r.get("TEAM_ABBREVIATION"),
            "game_date": str(r.get("GAME_DATE", ""))[:10],
            "matchup": r.get("MATCHUP"),
            "minutes": _num(r.get("MIN")),
            "pts": _num(r.get("PTS")),
            "reb": _num(r.get("REB")),
            "ast": _num(r.get("AST")),
            "fg3m": _num(r.get("FG3M")),
            "updated_at": now,
        })
    return out
