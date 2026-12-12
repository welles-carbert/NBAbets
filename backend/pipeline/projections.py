"""Projection engine: a fair probability for every market outcome. No AI.

Team markets
    expected points = shared pace x (own offense + opponent defense) / 2 / 100,
    plus half the home-court edge each way. Moneyline, spread and total
    probabilities come from normal curves around the expected margin and total.

Player props
    recency-weighted mean of the last 10 games with minutes, scaled by the
    opponent's pace (and defense, for points) against the league average. The
    chance of going over the line comes from a normal curve.

The spread values and home-court size are stated defaults in config.py; they
are tuned later against graded results, not claimed to be accurate.
"""
import json
import math
import sqlite3
from statistics import mean as avg, pstdev

from .. import config, db
from . import markets as mk


def phi(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _clip(p: float) -> float:
    return min(0.99, max(0.01, p))


def league_averages(conn) -> dict:
    rows = conn.execute("SELECT off_rating, def_rating, pace FROM team_form").fetchall()
    vals = [r for r in rows if r["off_rating"] and r["def_rating"] and r["pace"]]
    if not vals:
        return {"off": 114.0, "def": 114.0, "pace": 99.0}
    return {"off": avg(r["off_rating"] for r in vals),
            "def": avg(r["def_rating"] for r in vals),
            "pace": avg(r["pace"] for r in vals)}


def team_ratings(conn, team_id, lg) -> tuple[dict, bool]:
    r = conn.execute("SELECT off_rating, def_rating, pace FROM team_form WHERE team_id = ?", (team_id,)).fetchone()
    if r and r["off_rating"] and r["def_rating"] and r["pace"]:
        return {"off": r["off_rating"], "def": r["def_rating"], "pace": r["pace"]}, True
    return dict(lg), False


def injuries_for(conn, game: dict) -> dict:
    """name_key -> injury row, for both teams in the game."""
    rows = conn.execute(
        "SELECT * FROM injuries WHERE game_date = ? AND team_tricode IN (?, ?)",
        (game["game_date"], game["home_tricode"], game["away_tricode"]),
    ).fetchall()
    return {r["name_key"]: dict(r) for r in rows}


def key_absences(logs_index: dict, inj: dict) -> list[str]:
    """Players listed Out who average >= KEY_PLAYER_MINUTES over their recent games."""
    out = []
    for key, row in inj.items():
        if row["status"] != "Out":
            continue
        logs = logs_index.get(key, [])
        mins = [r["minutes"] for r in logs[:config.PROP_LOOKBACK_GAMES] if r["minutes"]]
        if mins and avg(mins) >= config.KEY_PLAYER_MINUTES:
            out.append(f"{row['player_name']} ({row['team_tricode']}) out, {avg(mins):.0f} min/game")
    return out


def game_model(conn, game: dict, lg: dict) -> dict:
    home, h_ok = team_ratings(conn, game["home_team_id"], lg)
    away, a_ok = team_ratings(conn, game["away_team_id"], lg)
    pace = (home["pace"] + away["pace"]) / 2
    hca = config.HOME_COURT_POINTS
    pts_home = pace * (home["off"] + away["def"]) / 2 / 100 + hca / 2
    pts_away = pace * (away["off"] + home["def"]) / 2 / 100 - hca / 2
    flags = [] if (h_ok and a_ok) else ["team form missing, league average used"]
    return {"pts": {game["home_tricode"]: pts_home, game["away_tricode"]: pts_away},
            "home": home, "away": away, "flags": flags}


def build_log_index(conn) -> dict[str, list[sqlite3.Row]]:
    """All player logs grouped by normalized name, newest game first. Built once per run."""
    index: dict[str, list[sqlite3.Row]] = {}
    for r in conn.execute("SELECT * FROM player_logs ORDER BY game_date DESC"):
        index.setdefault(mk.name_key(r["player_name"]), []).append(r)
    return index


def project_market(logs_index: dict, market: dict, game: dict, lg: dict, gm: dict, inj: dict) -> dict | None:
    outs = mk.interpret(market, game)
    if not outs:
        return None
    mtype = market["market_type"]
    flags = list(gm["flags"])
    now = config.utc_now_iso()
    base = {"market_id": market["market_id"], "game_id": game["game_id"], "market_type": mtype, "updated_at": now}

    if mtype in config.GAME_TYPES:
        pts = gm["pts"]
        if mtype == "total":
            mu, sd = sum(pts.values()), config.SD_TOTAL
            probs = [_clip(1 - phi((o["line"] - mu) / sd)) if o["side"] == "over" else _clip(phi((o["line"] - mu) / sd))
                     for o in outs]
        else:
            sd = config.SD_MARGIN
            probs = []
            for o in outs:
                other = [t for t in pts if t != o["side"]][0]
                margin = pts[o["side"]] - pts[other]          # from this outcome's team's view
                line = o["line"] or 0.0
                probs.append(_clip(phi((margin + line) / sd)))
            mu = pts[game["home_tricode"]] - pts[game["away_tricode"]]
            # moneyline outcomes must sum to 1
            if mtype == "moneyline":
                s = sum(probs)
                probs = [p / s for p in probs]
        return {**base, "subject": "game", "mean": round(mu, 2), "sd": sd, "probs": json.dumps([round(p, 4) for p in probs]),
                "flags": json.dumps(flags), "method": "team-ratings-normal"}

    # ---- player props ----
    stat = mk.PROP_STAT[mtype]
    player = outs[0]["subject"]
    key = mk.name_key(player)
    status = inj.get(key, {}).get("status")
    if status == "Out":
        return {**base, "subject": player, "mean": None, "sd": None, "probs": json.dumps([None, None]),
                "flags": json.dumps(flags + [f"{player} listed Out"]), "method": "skipped-out"}
    if status in ("Doubtful", "Questionable"):
        flags.append(f"{player} listed {status}")

    logs = [r for r in logs_index.get(key, []) if (r["minutes"] or 0) > 0][:config.PROP_LOOKBACK_GAMES]
    if len(logs) < config.PROP_MIN_GAMES:
        return {**base, "subject": player, "mean": None, "sd": None, "probs": json.dumps([None, None]),
                "flags": json.dumps(flags + [f"only {len(logs)} recent games for {player}"]), "method": "skipped-sample"}

    team = logs[0]["team_tricode"]
    if team not in (game["home_tricode"], game["away_tricode"]):
        return {**base, "subject": player, "mean": None, "sd": None, "probs": json.dumps([None, None]),
                "flags": json.dumps(flags + [f"{player}'s latest team ({team}) is not in this game"]), "method": "skipped-team"}
    opp = gm["away"] if team == game["home_tricode"] else gm["home"]

    vals = [float(r[stat] or 0) for r in logs]
    n = len(vals)
    weights = [n - i for i in range(n)]                      # newest game weighs most
    mu = sum(w * v for w, v in zip(weights, vals)) / sum(weights)
    factor = opp["pace"] / lg["pace"]
    if stat == "pts":
        factor *= opp["def"] / lg["def"]
    mu *= factor
    sd = max(pstdev(vals), config.PROP_SD_FLOOR[stat])
    probs = []
    for o in outs:
        p_over = 1 - phi((o["line"] - mu) / sd)
        probs.append(_clip(p_over if o["side"] == "over" else 1 - p_over))
    return {**base, "subject": player, "mean": round(mu, 2), "sd": round(sd, 2),
            "probs": json.dumps([round(p, 4) for p in probs]), "flags": json.dumps(flags),
            "method": f"last{n}-weighted-normal"}


def run_projections(conn, game_ids: list[str] | None = None) -> int:
    """Project every market for today's games (or the given games) and save them."""
    today = config.nba_today().isoformat()
    games = {g["game_id"]: g for g in db.rows_to_dicts(conn.execute("SELECT * FROM games WHERE game_date = ?", (today,)))}
    if game_ids:
        games = {k: v for k, v in games.items() if k in set(game_ids)}
    if not games:
        return 0
    lg = league_averages(conn)
    logs_index = build_log_index(conn)
    rows = []
    for gid, game in games.items():
        gm = game_model(conn, game, lg)
        inj = injuries_for(conn, game)
        absences = key_absences(logs_index, inj)
        gm["flags"] = gm["flags"] + absences
        for m in db.rows_to_dicts(conn.execute("SELECT * FROM markets WHERE game_id = ?", (gid,))):
            if m["market_type"] not in config.BET_TYPES:
                continue
            proj = project_market(logs_index, m, game, lg, gm, inj)
            if proj:
                rows.append(proj)
    if rows:
        db.upsert(conn, "projections", rows, ["market_id"])
    return len(rows)
