"""Chat about tonight's slate, grounded in the same data the picks use.

Context sent with every message: a packet per selected game (all of today's
games when none are selected), the latest picks, and the paper bankroll. The
system prompt tells Gemini to answer only from that data. Without a key, the
reply is a plain summary of the same data so the panel still helps.
"""
from typing import Iterator

from .. import config, db
from ..connectors import gemini
from . import evaluate, ledger, packets, projections

MAX_GAMES = 6
CANDIDATES_FOR_CHAT = 6


def build_context(conn, game_ids: list[str] | None) -> dict:
    today = config.nba_today().isoformat()
    games = db.rows_to_dicts(conn.execute("SELECT * FROM games WHERE game_date = ? ORDER BY tip_utc", (today,)))
    if game_ids:
        games = [g for g in games if g["game_id"] in set(game_ids)] or games
    games = games[:MAX_GAMES]
    logs_index = projections.build_log_index(conn)
    game_packets = []
    for g in games:
        cands = evaluate.gather_candidates(conn, g, set(config.BET_TYPES), 0)
        cands.sort(key=lambda c: c["model_prob"] - c["market_prob"], reverse=True)
        game_packets.append(packets.build_game_packet(conn, g, cands[:CANDIDATES_FOR_CHAT], logs_index))

    run = conn.execute("SELECT run_id, created_at, params, ai_status FROM eval_runs ORDER BY run_id DESC LIMIT 1").fetchone()
    picks = []
    if run:
        picks = db.rows_to_dicts(conn.execute(
            "SELECT rank, label, game_id, market_type, market_price, model_prob, ai_prob, edge, ev, confidence, "
            "stake, take_at, pros, cons FROM picks WHERE run_id = ? ORDER BY rank", (run["run_id"],)))
    bank = ledger.summary(conn)
    return {
        "date": today,
        "games": game_packets,
        "latest_picks": picks,
        "paper_bankroll": {k: bank[k] for k in ("balance", "won", "lost", "void", "open", "profit", "roi")},
        "app_rules": "Picks are simulated paper bets. Edge = AI probability - market probability. "
                     "EV = AI probability / market price - 1.",
    }


def offline_reply(context: dict) -> str:
    lines = ["AI chat is offline (no GEMINI_API_KEY in .env), so here is a summary of tonight's data instead."]
    picks = context.get("latest_picks") or []
    if picks:
        lines.append("\nLatest picks:")
        for p in picks:
            lines.append(f"  #{p['rank']} {p['label']}: market {p['market_price']:.0%}, model {p['ai_prob']:.0%}, "
                         f"edge +{p['edge'] * 100:.1f} pts, stake ${p['stake']:.0f}, take at {p['take_at']} or better")
    for g in context.get("games", []):
        inj = [f"{i['player_name']} ({i['status']})" for i in g.get("injuries", []) if i["status"] != "Available"]
        lines.append(f"\n{g['game']}: injuries: {', '.join(inj) if inj else 'none listed'}")
    lines.append("\nAdd a free key from Google AI Studio to .env as GEMINI_API_KEY to ask questions in plain English.")
    return "\n".join(lines)


def answer(conn, message: str, history: list[dict], game_ids: list[str] | None) -> Iterator[str]:
    context = build_context(conn, game_ids)
    if not gemini.available():
        yield offline_reply(context)
        return
    try:
        yield from gemini.chat_stream(message, history, context)
    except Exception as exc:
        yield f"\n[The AI could not answer: {type(exc).__name__}. Picks and data are unaffected.]"
