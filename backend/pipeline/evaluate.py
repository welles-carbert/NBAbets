"""Finds the best bets for the user's selection and places them on paper.

1. Fresh projections for the selected games.
2. Every outcome of every selected market becomes a candidate:
   q = model probability, p = price to buy it (best ask when known).
3. The best candidates per game go to Gemini, which may move q by up to
   AI_MAX_SHIFT and adds confidence, pros and cons. No key or an error ->
   the projection-only "offline" path with rule-based notes.
4. Filter by the risk level, rank by expected value (q / p - 1), keep the
   top MAX_PICKS with at most MAX_PICKS_PER_GAME from one game.
5. Size each stake with fractional Kelly on the paper bankroll, clamped to
   the chosen budget range; work out "take at" odds for other apps.
6. Save the run and picks, and place every pick as a paper bet.
"""
import json
import math

from .. import config, db
from ..connectors import gemini
from . import ledger, packets, projections
from . import markets as mk

CONF_RANK = {"low": 0, "medium": 1, "high": 2}


class EvaluationError(ValueError):
    pass


def outcome_price(market: dict, index: int) -> float | None:
    prices = market.get("prices") or []
    if index == 0 and market.get("best_ask"):
        return float(market["best_ask"])
    if index == 1 and market.get("best_bid"):
        return round(1 - float(market["best_bid"]), 4)
    return prices[index] if index < len(prices) and prices[index] is not None else None


def american_odds(prob: float) -> str | None:
    if prob <= 0.01 or prob >= 0.99:
        return None
    dec = 1 / prob
    val = (dec - 1) * 100 if dec >= 2 else -100 / (dec - 1)
    val = int(5 * round(val / 5))
    return f"+{val}" if val > 0 else str(val)


def _offline_assessment(c: dict) -> dict:
    edge = c["model_prob"] - c["market_prob"]
    flags = c.get("flags") or []
    conf = "high" if edge >= 0.06 and not flags else "medium" if edge >= 0.03 else "low"
    if conf == "high" and not size_ok(c["volume"], c.get("size_kind", "traded"), 20000):
        conf = "medium"  # thin markets move easily; don't call them high confidence
    if any("Questionable" in f or "Doubtful" in f or "only" in f for f in flags):
        conf = "low"
    pros, cons = [], []
    if c.get("model_mean") is not None:
        if c["market_type"] in mk.PROP_STAT:
            pros.append(f"Projects {c['model_mean']:.1f} vs a line of {c['line']:g}")
        elif c["market_type"] == "total":
            pros.append(f"Projected total {c['model_mean']:.1f} vs a line of {c['line']:g}")
        else:
            margin = c["model_mean"] if c["side"] == c.get("home") else -c["model_mean"]
            verb = "win" if margin >= 0 else "lose"
            pros.append(f"Projects {c['side']} to {verb} by {abs(margin):.1f} points")
    pros.append(f"Model {c['model_prob']:.0%} vs market {c['market_prob']:.0%}")
    cons.extend(flags[:2])
    if c["volume"] is None:
        cons.append("Market size not reported")
    elif not size_ok(c["volume"], c.get("size_kind", "traded"), 10000):
        cons.append(f"Thin market (${c['volume']:,.0f} {c.get('size_kind', 'traded')})")
    if edge < 0.04:
        cons.append("Small edge; within normal model error")
    return {"adjusted_prob": c["model_prob"], "confidence": conf, "pros": pros, "cons": cons or ["No specific risks flagged in the data"]}


def _clamp_ai(model_prob: float, ai: dict) -> dict:
    try:
        q = float(ai.get("adjusted_prob"))
    except (TypeError, ValueError):
        q = model_prob
    if math.isnan(q):
        q = model_prob
    q = min(model_prob + config.AI_MAX_SHIFT, max(model_prob - config.AI_MAX_SHIFT, q))
    conf = str(ai.get("confidence", "low")).lower()
    return {"adjusted_prob": round(min(0.99, max(0.01, q)), 4),
            "confidence": conf if conf in CONF_RANK else "low",
            "pros": [str(x) for x in (ai.get("pros") or [])][:3],
            "cons": [str(x) for x in (ai.get("cons") or [])][:3]}


def market_size(m: dict) -> tuple[float | None, str]:
    """How much money is behind a market. Game markets often report liquidity but no volume."""
    if m.get("volume") is not None:
        return float(m["volume"]), "traded"
    if m.get("liquidity") is not None:
        return float(m["liquidity"]), "liquidity"
    return None, "unknown"


def size_ok(size: float | None, kind: str, min_volume: float) -> bool:
    if size is None:
        return True  # unknown size: don't drop the market, the cons will say so
    return size >= (min_volume / 4 if kind == "liquidity" else min_volume)


def gather_candidates(conn, game: dict, bet_types: set[str], min_volume: float) -> list[dict]:
    rows = db.rows_to_dicts(conn.execute(
        "SELECT m.*, p.probs AS proj_probs, p.mean AS proj_mean, p.flags AS proj_flags "
        "FROM markets m JOIN projections p USING (market_id) WHERE m.game_id = ?",
        (game["game_id"],),
    ))
    out = []
    for m in rows:
        size, size_kind = market_size(m)
        if m["market_type"] not in bet_types or not size_ok(size, size_kind, min_volume):
            continue
        probs = json.loads(m["proj_probs"]) if isinstance(m["proj_probs"], str) else m["proj_probs"]
        flags = json.loads(m["proj_flags"]) if isinstance(m["proj_flags"], str) else (m["proj_flags"] or [])
        outs = mk.interpret(m, game)
        if not outs or not probs:
            continue
        for o in outs:
            q = probs[o["index"]] if o["index"] < len(probs) else None
            p = outcome_price(m, o["index"])
            if q is None or p is None or not (config.MIN_PRICE <= p <= config.MAX_PRICE):
                continue
            out.append({
                "id": f"{m['market_id']}:{o['index']}", "market_id": m["market_id"], "game_id": game["game_id"],
                "market_type": m["market_type"], "label": o["label"], "outcome_index": o["index"],
                "outcome": o["outcome"], "side": o["side"], "subject": o["subject"], "line": o["line"],
                "market_prob": round(p, 4), "model_prob": round(q, 4), "model_mean": m["proj_mean"],
                "volume": size, "size_kind": size_kind, "flags": flags, "home": game["home_tricode"],
            })
    return out


def run_evaluation(conn, game_ids: list[str], bet_types: list[str], budget_min: float, budget_max: float,
                   risk: str, place: bool = True) -> dict:
    risk = (risk or "").lower()
    if risk not in config.RISK_LEVELS:
        raise EvaluationError(f"risk must be one of {list(config.RISK_LEVELS)}")
    if not game_ids:
        raise EvaluationError("pick at least one game")
    if budget_min <= 0 or budget_max < budget_min:
        raise EvaluationError("budget range is invalid")
    rules = config.RISK_LEVELS[risk]
    types = {t for t in (bet_types or config.BET_TYPES) if t in config.BET_TYPES} & set(rules["types"])
    if not types:
        raise EvaluationError("none of the chosen bet types are allowed at this risk level")

    today = config.nba_today().isoformat()
    games = {g["game_id"]: g for g in db.rows_to_dicts(conn.execute(
        f"SELECT * FROM games WHERE game_date = ? AND game_id IN ({','.join('?' * len(game_ids))})",
        [today, *game_ids]))}
    if not games:
        raise EvaluationError("none of the chosen games are on today's slate")

    projections.run_projections(conn, list(games))
    logs_index = projections.build_log_index(conn)
    ai_on = gemini.available()
    ai_notes = []
    finals, packets_by_game, n_candidates = [], {}, 0

    for gid, game in games.items():
        cands = gather_candidates(conn, game, types, rules["min_volume"])
        n_candidates += len(cands)
        cands = [c for c in cands if c["model_prob"] - c["market_prob"] > -0.02]
        cands.sort(key=lambda c: c["model_prob"] / c["market_prob"], reverse=True)
        cands = cands[:config.CANDIDATES_PER_GAME]
        if not cands:
            continue
        packet = packets.build_game_packet(conn, game, cands, logs_index)
        packets_by_game[gid] = packet
        assessed = None
        if ai_on:
            try:
                assessed = gemini.evaluate_game(packet)
            except Exception as exc:  # any AI failure falls back to projections
                ai_notes.append(f"{packets.game_label(game)}: {type(exc).__name__}")
        for c in cands:
            if assessed and c["id"] in assessed:
                a = _clamp_ai(c["model_prob"], assessed[c["id"]])
                a["source"] = "gemini"
            else:
                a = _offline_assessment(c)
                a["source"] = "offline"
            q, p = a["adjusted_prob"], c["market_prob"]
            finals.append({**c, "ai_prob": q, "edge": round(q - p, 4), "ev": round(q / p - 1, 4),
                           "confidence": a["confidence"], "pros": a["pros"], "cons": a["cons"], "ai_source": a["source"]})

    eligible = [f for f in finals if f["edge"] >= rules["min_edge"]
                and CONF_RANK[f["confidence"]] >= CONF_RANK[rules["min_conf"]]]
    eligible.sort(key=lambda f: f["ev"], reverse=True)
    picks, per_game, used_markets = [], {}, set()
    for f in eligible:
        if per_game.get(f["game_id"], 0) >= config.MAX_PICKS_PER_GAME or f["market_id"] in used_markets:
            continue
        picks.append(f)
        per_game[f["game_id"]] = per_game.get(f["game_id"], 0) + 1
        used_markets.add(f["market_id"])
        if len(picks) == config.MAX_PICKS:
            break

    ledger.ensure_bankroll(conn)
    bank = ledger.balance(conn)
    for f in picks:
        p, q = f["market_prob"], f["ai_prob"]
        kelly = (q - p) / (1 - p)
        stake = round(rules["kelly"] * kelly * bank)
        f["stake"] = float(min(budget_max, max(budget_min, stake)))
        f["take_at"] = american_odds(q - config.TAKE_AT_BUFFER)
        f["market_price"] = p

    if ai_on and not ai_notes:
        ai_status = "gemini"
    elif ai_on:
        ai_status = "partial: " + "; ".join(ai_notes)
    else:
        ai_status = "offline: no GEMINI_API_KEY" if not config.GEMINI_API_KEY else "offline: disabled"

    cur = conn.execute(
        "INSERT INTO eval_runs (created_at, game_date, params, ai_status, n_candidates, n_picks) VALUES (?, ?, ?, ?, ?, ?)",
        (config.utc_now_iso(), today,
         json.dumps({"game_ids": list(games), "bet_types": sorted(types), "budget": [budget_min, budget_max], "risk": risk}),
         ai_status, n_candidates, len(picks)),
    )
    run_id = cur.lastrowid
    now = config.utc_now_iso()
    out_picks = []
    for rank, f in enumerate(picks, 1):
        c2 = conn.execute(
            """INSERT INTO picks (run_id, rank, market_id, game_id, market_type, label, outcome_index, outcome, side,
                 subject, line, market_price, model_prob, ai_prob, edge, ev, confidence, stake, take_at, pros, cons,
                 packet, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (run_id, rank, f["market_id"], f["game_id"], f["market_type"], f["label"], f["outcome_index"], f["outcome"],
             f["side"], f["subject"], f["line"], f["market_prob"], f["model_prob"], f["ai_prob"], f["edge"], f["ev"],
             f["confidence"], f["stake"], f["take_at"], json.dumps(f["pros"]), json.dumps(f["cons"]),
             json.dumps(packets_by_game.get(f["game_id"])), now),
        )
        f["pick_id"] = c2.lastrowid
        f["rank"] = rank
        f["game"] = packets.game_label(games[f["game_id"]])
        existing = conn.execute(
            "SELECT bet_id FROM paper_bets WHERE status = 'open' AND game_id = ? AND label = ?",
            (f["game_id"], f["label"]),
        ).fetchone()
        if existing:  # same bet already on paper from an earlier run: don't double it
            f["bet_id"], f["already_placed"] = existing["bet_id"], True
        elif place and ledger.balance(conn) >= f["stake"]:
            f["bet_id"] = ledger.place_bet(conn, f, today)
        out_picks.append({k: v for k, v in f.items() if k not in ("flags",)})
    conn.commit()

    return {"run_id": run_id, "ai_status": ai_status, "risk": risk, "bet_types": sorted(types),
            "games": len(games), "candidates": n_candidates, "picks": out_picks,
            "balance": ledger.balance(conn),
            "message": None if out_picks else "No bets cleared the risk filters. Try a higher risk level or more games."}
