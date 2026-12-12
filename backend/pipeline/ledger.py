"""Paper bankroll and bet ledger. Simulated money only."""
from .. import config


def ensure_bankroll(conn) -> None:
    if not conn.execute("SELECT 1 FROM bankroll_events LIMIT 1").fetchone():
        add_event(conn, "deposit", config.STARTING_BANKROLL)


def balance(conn) -> float:
    r = conn.execute("SELECT balance_after FROM bankroll_events ORDER BY id DESC LIMIT 1").fetchone()
    return float(r["balance_after"]) if r else 0.0


def add_event(conn, kind: str, amount: float, bet_id: int | None = None) -> float:
    new_balance = round(balance(conn) + amount, 2)
    conn.execute(
        "INSERT INTO bankroll_events (ts, kind, amount, bet_id, balance_after) VALUES (?, ?, ?, ?, ?)",
        (config.utc_now_iso(), kind, round(amount, 2), bet_id, new_balance),
    )
    conn.commit()
    return new_balance


def place_bet(conn, pick: dict, game_date: str) -> int:
    cur = conn.execute(
        """INSERT INTO paper_bets (pick_id, game_id, game_date, market_type, label, side, subject, line,
                                   price, stake, potential_payout, status, placed_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)""",
        (pick["pick_id"], pick["game_id"], game_date, pick["market_type"], pick["label"], pick["side"],
         pick["subject"], pick["line"], pick["market_price"], pick["stake"],
         round(pick["stake"] / pick["market_price"], 2), config.utc_now_iso()),
    )
    bet_id = cur.lastrowid
    add_event(conn, "stake", -pick["stake"], bet_id)
    return bet_id


def settle_bet(conn, bet: dict, result: str, note: str) -> float:
    """result: won, lost or void. Returns the amount credited back."""
    if result == "won":
        credit = round(bet["stake"] / bet["price"], 2)
        kind = "payout"
    elif result == "void":
        credit = bet["stake"]
        kind = "refund"
    else:
        credit = 0.0
        kind = None
    conn.execute(
        "UPDATE paper_bets SET status = ?, payout = ?, result_note = ?, settled_at = ? WHERE bet_id = ?",
        (result, credit, note, config.utc_now_iso(), bet["bet_id"]),
    )
    conn.commit()
    if kind:
        add_event(conn, kind, credit, bet["bet_id"])
    return credit


def summary(conn) -> dict:
    ensure_bankroll(conn)
    rows = conn.execute(
        "SELECT status, COUNT(*) n, COALESCE(SUM(stake),0) staked, COALESCE(SUM(payout),0) returned "
        "FROM paper_bets GROUP BY status"
    ).fetchall()
    by = {r["status"]: dict(r) for r in rows}
    settled = [s for s in ("won", "lost") if s in by]
    staked = sum(by[s]["staked"] for s in settled)
    returned = sum(by[s]["returned"] for s in settled)
    # Settled bankroll over time: start + profit of each bet when it settles (open stakes not counted as losses)
    history, running = [{"ts": None, "balance_after": config.STARTING_BANKROLL}], config.STARTING_BANKROLL
    for r in conn.execute("SELECT settled_at, stake, payout FROM paper_bets WHERE status IN ('won','lost','void') "
                          "ORDER BY settled_at, bet_id"):
        running = round(running + (r["payout"] or 0) - r["stake"], 2)
        history.append({"ts": r["settled_at"], "balance_after": running})
    return {
        "balance": balance(conn),
        "starting": config.STARTING_BANKROLL,
        "open": by.get("open", {}).get("n", 0),
        "open_stake": round(by.get("open", {}).get("staked", 0), 2),
        "won": by.get("won", {}).get("n", 0),
        "lost": by.get("lost", {}).get("n", 0),
        "void": by.get("void", {}).get("n", 0),
        "profit": round(returned - staked, 2),
        "roi": round((returned - staked) / staked, 4) if staked else None,
        "history": history,
    }
