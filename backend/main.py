"""NBAbets API. One local process serves the API (/api/...) and the frontend (/).

Run:  python -m uvicorn backend.main:app --port 8000   (or use start.bat / start.sh)
Docs: http://localhost:8000/docs
"""
import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, db
from .connectors import gemini
from .pipeline import chat, evaluate, grade, ledger, refresh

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
    inj: dict[str, list] = {}
    for r in conn.execute(
        "SELECT player_name, team_tricode, status FROM injuries WHERE game_date = ? "
        "AND status IN ('Out', 'Doubtful', 'Questionable') ORDER BY status, player_name", (today,)
    ):
        inj.setdefault(r["team_tricode"], []).append(dict(r))
    for g in games:
        g["markets"] = counts.get(g["game_id"], {})
        g["injuries"] = inj.get(g["home_tricode"], []) + inj.get(g["away_tricode"], [])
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


class EvaluateRequest(BaseModel):
    game_ids: list[str]
    bet_types: list[str] = list(config.BET_TYPES)
    budget_min: float = 10
    budget_max: float = 20
    risk: str = "medium"


@app.get("/api/options")
def options():
    """Bet types and risk levels the UI can offer."""
    return {"bet_types": list(config.BET_TYPES), "risk_levels": config.RISK_LEVELS,
            "budgets": [[1, 10], [10, 20], [20, 30], [30, 40], [40, 50]],
            "ai": "gemini" if gemini.available() else "offline"}


@app.post("/api/evaluate")
def run_evaluate(req: EvaluateRequest):
    """Rank the best bets for the chosen games and types, and place them on paper."""
    try:
        return evaluate.run_evaluation(conn, req.game_ids, req.bet_types, req.budget_min, req.budget_max, req.risk)
    except evaluate.EvaluationError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/runs/latest")
def latest_run():
    run = conn.execute("SELECT * FROM eval_runs ORDER BY run_id DESC LIMIT 1").fetchone()
    if not run:
        return {"run": None, "picks": []}
    picks = db.rows_to_dicts(conn.execute(
        "SELECT p.*, b.bet_id, b.status AS bet_status FROM picks p LEFT JOIN paper_bets b USING (pick_id) "
        "WHERE p.run_id = ? ORDER BY p.rank", (run["run_id"],)))
    for p in picks:
        p.pop("packet", None)
    return {"run": db.rows_to_dicts([run])[0], "picks": picks}


@app.get("/api/picks/{pick_id}/packet")
def pick_packet(pick_id: int):
    """The exact data the AI saw for this pick."""
    r = conn.execute("SELECT packet FROM picks WHERE pick_id = ?", (pick_id,)).fetchone()
    if not r:
        raise HTTPException(404, "pick not found")
    return json.loads(r["packet"] or "null")


@app.get("/api/bankroll")
def bankroll():
    """Paper bankroll: balance, record, ROI and the full balance history."""
    return ledger.summary(conn)


class ChatRequest(BaseModel):
    message: str
    game_ids: list[str] = []
    history: list[dict] = []


@app.post("/api/chat")
def run_chat(req: ChatRequest):
    """Streamed answer grounded in tonight's data and the latest picks."""
    if not req.message.strip():
        raise HTTPException(400, "message is empty")
    return StreamingResponse(chat.answer(conn, req.message, req.history, req.game_ids), media_type="text/plain")


@app.post("/api/grade")
def run_grade():
    """Settle open paper bets whose games are final. Also runs on every launch."""
    return grade.run_grading(conn)


@app.get("/api/bets")
def bets(status: str | None = None, limit: int = 200):
    sql, args = "SELECT * FROM paper_bets", []
    if status:
        sql += " WHERE status = ?"
        args.append(status)
    rows = db.rows_to_dicts(conn.execute(sql + " ORDER BY bet_id DESC LIMIT ?", [*args, limit]))
    return {"bets": rows}


# Frontend (static files). Mounted last so /api routes win.
_frontend = config.ROOT / "frontend"
if _frontend.exists():
    app.mount("/", StaticFiles(directory=_frontend, html=True), name="frontend")
