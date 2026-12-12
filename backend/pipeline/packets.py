"""Builds the compact JSON "packet" the AI sees for one game.

The packet is the only information Gemini gets, and it is stored with every
pick so the UI can show exactly what the AI saw.
"""
from datetime import date

from .. import config, db
from . import markets as mk
from .projections import build_log_index, key_absences


def rest_info(conn, tricode: str, today: date) -> dict:
    r = conn.execute(
        "SELECT MAX(game_date) d FROM player_logs WHERE team_tricode = ? AND game_date < ?",
        (tricode, today.isoformat()),
    ).fetchone()
    if not r or not r["d"]:
        return {"days_rest": None, "back_to_back": None}
    last = date.fromisoformat(r["d"])
    days = (today - last).days - 1
    return {"days_rest": days, "back_to_back": days == 0}


def team_form(conn, team_id) -> dict | None:
    r = conn.execute("SELECT * FROM team_form WHERE team_id = ?", (team_id,)).fetchone()
    if not r:
        return None
    return {"last_n": r["last_n"], "record": f"{r['w']}-{r['l']}", "off_rating": r["off_rating"],
            "def_rating": r["def_rating"], "net_rating": r["net_rating"], "pace": r["pace"]}


def game_label(game: dict) -> str:
    return f"{game['away_tricode']} @ {game['home_tricode']}"


def build_game_packet(conn, game: dict, candidates: list[dict], logs_index: dict | None = None) -> dict:
    """candidates: dicts with id, market_type, label, line, side, subject, market_prob, model_prob,
    model_mean, model_sd, volume, flags."""
    today = date.fromisoformat(game["game_date"])
    logs_index = logs_index if logs_index is not None else build_log_index(conn)
    inj_rows = db.rows_to_dicts(conn.execute(
        "SELECT player_name, team_tricode, status, reason FROM injuries WHERE game_date = ? AND team_tricode IN (?, ?)",
        (game["game_date"], game["home_tricode"], game["away_tricode"]),
    ))
    inj = {mk.name_key(r["player_name"]): r for r in inj_rows}

    cands = []
    for c in candidates:
        item = {k: c[k] for k in ("id", "market_type", "label", "line", "market_prob", "model_prob", "volume")}
        item["model_mean"] = c.get("model_mean")
        item["size_kind"] = c.get("size_kind", "traded")
        if c.get("flags"):
            item["flags"] = c["flags"]
        if c["market_type"] in mk.PROP_STAT:
            stat = mk.PROP_STAT[c["market_type"]]
            logs = [r for r in logs_index.get(mk.name_key(c["subject"]), []) if (r["minutes"] or 0) > 0]
            item["player_last10"] = [{"date": r["game_date"], "vs": r["matchup"], "min": r["minutes"], stat: r[stat]}
                                     for r in logs[:config.PROP_LOOKBACK_GAMES]]
        cands.append(item)

    return {
        "game": game_label(game),
        "home": game["home_tricode"],
        "away": game["away_tricode"],
        "tip_utc": game.get("tip_utc"),
        "rest": {game["home_tricode"]: rest_info(conn, game["home_tricode"], today),
                 game["away_tricode"]: rest_info(conn, game["away_tricode"], today)},
        "team_form": {game["home_tricode"]: team_form(conn, game["home_team_id"]),
                      game["away_tricode"]: team_form(conn, game["away_team_id"])},
        "injuries": inj_rows,
        "key_absences": key_absences(logs_index, {k: {**v, "team_tricode": v["team_tricode"]} for k, v in inj.items()}),
        "candidates": cands,
        "notes": "market_prob = the market's implied probability (price). model_prob = our projection. "
                 "Lines are from the bet's own point of view.",
    }
