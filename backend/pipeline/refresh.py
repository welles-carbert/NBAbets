"""Refresh pipeline: pull every source, save to SQLite, record what happened.

Each source runs independently, so one failure (for example stats.nba.com
timing out) never blocks the others. The refresh_log table keeps the last
success and last error per source; the UI shows these as freshness stamps.
"""
import sqlite3
import threading
from datetime import datetime, timedelta

from .. import config, db
from ..connectors import injuries, nba_stats, polymarket
from . import projections

SOURCES = ("nba_games", "nba_team_form", "nba_player_logs", "injuries", "polymarket")
# Only these decide staleness; a missing injury report should not force a refresh on every launch.
CORE_SOURCES = ("nba_games", "polymarket")
_lock = threading.Lock()


def is_stale(conn: sqlite3.Connection) -> bool:
    rows = {r["source"]: r["last_success"] for r in conn.execute("SELECT source, last_success FROM refresh_log")}
    cutoff = config.utc_now() - timedelta(minutes=config.STALE_MINUTES)
    for source in CORE_SOURCES:
        ts = rows.get(source)
        if not ts or datetime.fromisoformat(ts) < cutoff:
            return True
    return False


def _step(conn, source: str, fn, summary: dict):
    try:
        result = fn()
        summary[source] = {"ok": True, "rows": len(result)}
        return result
    except Exception as exc:  # recorded and shown in the UI, never crashes the app
        msg = f"{type(exc).__name__}: {exc}"
        db.record_refresh(conn, source, ok=False, error=msg)
        summary[source] = {"ok": False, "error": msg}
        return None


def run_refresh(conn: sqlite3.Connection, force: bool = False) -> dict:
    if not force and not is_stale(conn):
        return {"skipped": True, "reason": f"data is newer than {config.STALE_MINUTES} minutes"}
    if not _lock.acquire(blocking=False):
        return {"skipped": True, "reason": "a refresh is already running"}
    try:
        game_date = config.nba_today()
        season = config.season_for(game_date)
        summary: dict = {"game_date": game_date.isoformat(), "season": season, "fixtures": config.FIXTURES}

        games = _step(conn, "nba_games", lambda: nba_stats.fetch_games(game_date), summary)
        if games is not None:
            db.upsert(conn, "games", games, ["game_id"])
            db.record_refresh(conn, "nba_games", ok=True, rows=len(games))
        else:  # fall back to whatever we already have for today
            games = db.rows_to_dicts(conn.execute("SELECT * FROM games WHERE game_date = ?", (game_date.isoformat(),)))

        inj = _step(conn, "injuries", lambda: injuries.fetch_injuries(game_date, games), summary)
        if inj is not None:
            conn.execute("DELETE FROM injuries WHERE game_date = ?", (game_date.isoformat(),))
            conn.commit()
            db.upsert(conn, "injuries", inj, ["name_key", "team_tricode", "game_date"])
            db.record_refresh(conn, "injuries", ok=True, rows=len(inj))

        form = _step(conn, "nba_team_form", lambda: nba_stats.fetch_team_form(season), summary)
        if form is not None:
            db.upsert(conn, "team_form", form, ["team_id"])
            db.record_refresh(conn, "nba_team_form", ok=True, rows=len(form))

        date_from = config.days_ago(game_date, config.LOG_LOOKBACK_DAYS)
        logs = _step(conn, "nba_player_logs", lambda: nba_stats.fetch_player_logs(season, date_from), summary)
        if logs is not None:
            db.upsert(conn, "player_logs", logs, ["player_id", "game_id"])
            db.record_refresh(conn, "nba_player_logs", ok=True, rows=len(logs))

        markets = _step(
            conn, "polymarket",
            lambda: polymarket.parse_markets(polymarket.fetch_nba_events(games, game_date), game_date, games),
            summary,
        )
        if markets is not None:
            # Replace today's markets so closed/removed markets don't linger.
            conn.execute("DELETE FROM markets WHERE game_date = ?", (game_date.isoformat(),))
            conn.commit()
            db.upsert(conn, "markets", markets, ["market_id"])
            db.record_refresh(conn, "polymarket", ok=True, rows=len(markets))
            summary["polymarket"]["unmatched"] = sum(1 for m in markets if not m["game_id"])

        try:
            summary["projections"] = {"ok": True, "rows": projections.run_projections(conn)}
        except Exception as exc:
            summary["projections"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

        summary["ok"] = all(v.get("ok") for k, v in summary.items() if k in SOURCES)
        return summary
    finally:
        _lock.release()
