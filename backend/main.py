"""NBAbets API. One local process serves the API (/api/...) and the frontend (/).

Run:  python -m uvicorn backend.main:app --port 8000   (or use start.bat / start.sh)
Docs: http://localhost:8000/docs
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles

from . import config, db
from .pipeline import refresh

conn = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global conn
    conn = db.connect()
    db.init_db(conn)
    yield
    conn.close()


app = FastAPI(title="NBAbets", version="0.1.0", lifespan=lifespan)


@app.get("/api/health")
def health():
    return {"ok": True, "fixtures": config.FIXTURES, "nba_date": config.nba_today().isoformat()}


@app.post("/api/refresh")
def run_refresh(force: bool = Query(False, description="Refresh even if data is fresh")):
    """Pull stats + markets. Skips automatically if data is newer than NBABETS_STALE_MINUTES."""
    return refresh.run_refresh(conn, force=force)


@app.get("/api/status")
def status():
    """Freshness per data source (last success, last error, row count)."""
    sources = db.rows_to_dicts(conn.execute("SELECT * FROM refresh_log ORDER BY source"))
    return {"stale": refresh.is_stale(conn), "stale_after_minutes": config.STALE_MINUTES, "sources": sources}


@app.get("/api/games/today")
def games_today():
    """Tonight's games, each with a count of available markets by type."""
    today = config.nba_today().isoformat()
    games = db.rows_to_dicts(conn.execute("SELECT * FROM games WHERE game_date = ? ORDER BY tip_utc", (today,)))
    counts: dict[str, dict[str, int]] = {}
    for r in conn.execute(
        "SELECT game_id, market_type, COUNT(*) n FROM markets WHERE game_date = ? GROUP BY game_id, market_type",
        (today,),
    ):
        counts.setdefault(r["game_id"], {})[r["market_type"]] = r["n"]
    for g in games:
        g["markets"] = counts.get(g["game_id"], {})
    unmatched = counts.get(None, {})
    return {"game_date": today, "games": games, "unmatched_markets": unmatched}


@app.get("/api/games/{game_id}/markets")
def game_markets(game_id: str, market_type: str | None = None):
    sql, args = "SELECT * FROM markets WHERE game_id = ?", [game_id]
    if market_type:
        sql += " AND market_type = ?"
        args.append(market_type)
    rows = db.rows_to_dicts(conn.execute(sql + " ORDER BY market_type, line", args))
    if not rows and not conn.execute("SELECT 1 FROM games WHERE game_id = ?", (game_id,)).fetchone():
        raise HTTPException(404, "game not found")
    return {"game_id": game_id, "markets": rows}


# Frontend (static files). Mounted last so /api routes win.
_frontend = config.ROOT / "frontend"
if _frontend.exists():
    app.mount("/", StaticFiles(directory=_frontend, html=True), name="frontend")
