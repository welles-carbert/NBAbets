"""Grades open paper bets from final box scores and updates the bankroll.

Runs on every launch (the frontend calls it after refreshing) and from the
Grade button. Only games whose tip-off has passed are checked; a game that
isn't final yet stays open.

Rules
  moneyline  the bet's team scored more
  spread     team margin + line > 0 wins, = 0 pushes (void, stake back)
  total      final total vs the line; equal = push
  props      the player's stat vs the line; did not play = void
"""
from datetime import datetime, timedelta

from .. import config, db
from ..connectors import nba_live
from . import ledger
from .markets import PROP_STAT, PROP_WORD, name_key


def _compare(value: float, line: float, side: str) -> str:
    if value == line:
        return "void"
    over = value > line
    return "won" if (over if side == "over" else not over) else "lost"


def settle_one(bet: dict, box: dict) -> tuple[str, str]:
    home, away = box["home"], box["away"]
    final = f"Final {away['tricode']} {away['score']} - {home['tricode']} {home['score']}"
    mtype = bet["market_type"]

    if mtype in ("moneyline", "spread"):
        mine, other = (home, away) if bet["side"] == home["tricode"] else (away, home)
        if bet["side"] not in (home["tricode"], away["tricode"]):
            return "void", f"team {bet['side']} not in this game"
        margin = mine["score"] - other["score"]
        if mtype == "moneyline":
            return ("won" if margin > 0 else "lost"), final
        adj = margin + bet["line"]
        return ("void" if adj == 0 else "won" if adj > 0 else "lost"), f"{final} (margin {margin:+d}, line {bet['line']:+g})"

    if mtype == "total":
        total = home["score"] + away["score"]
        return _compare(total, bet["line"], bet["side"]), f"{final} (total {total}, line {bet['line']:g})"

    if mtype in PROP_STAT:
        key = name_key(bet["subject"])
        player = next((p for t in (home, away) for p in t["players"] if name_key(p["name"]) == key), None)
        if not player or not player["played"]:
            return "void", f"{bet['subject']} did not play (stake returned)"
        stat = PROP_STAT[mtype]
        value = player[stat]
        return _compare(value, bet["line"], bet["side"]), f"{bet['subject']}: {value} {PROP_WORD[mtype]} (line {bet['line']:g})"

    return "void", f"unknown market type {mtype}"


def _tipped_off(game: dict | None, bet: dict, now: datetime) -> bool:
    if config.FIXTURES:
        return True
    if bet["game_date"] < config.nba_today().isoformat():
        return True
    if game and game.get("tip_utc"):
        try:
            tip = datetime.fromisoformat(game["tip_utc"].replace("Z", "+00:00"))
            return now >= tip + timedelta(hours=2)
        except ValueError:
            return False
    return False


def run_grading(conn) -> dict:
    ledger.ensure_bankroll(conn)
    open_bets = db.rows_to_dicts(conn.execute("SELECT * FROM paper_bets WHERE status = 'open' ORDER BY bet_id"))
    now = config.utc_now()
    by_game: dict[str, list[dict]] = {}
    for b in open_bets:
        by_game.setdefault(b["game_id"], []).append(b)

    settled, errors, details = 0, [], []
    for gid, bets in by_game.items():
        game = conn.execute("SELECT * FROM games WHERE game_id = ?", (gid,)).fetchone()
        if not _tipped_off(dict(game) if game else None, bets[0], now):
            continue
        try:
            box = nba_live.fetch_boxscore(gid)
        except Exception as exc:
            errors.append(f"{gid}: {type(exc).__name__}")
            continue
        if not box or box.get("status") != 3:
            continue
        for b in bets:
            result, note = settle_one(b, box)
            credit = ledger.settle_bet(conn, b, result, note)
            settled += 1
            details.append({"bet_id": b["bet_id"], "label": b["label"], "result": result, "credit": credit, "note": note})

    still_open = conn.execute("SELECT COUNT(*) FROM paper_bets WHERE status = 'open'").fetchone()[0]
    db.record_refresh(conn, "grading", ok=not errors, rows=settled, error="; ".join(errors) or None)
    return {"settled": settled, "still_open": still_open, "errors": errors, "details": details,
            "balance": ledger.balance(conn)}
