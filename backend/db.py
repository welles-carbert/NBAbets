"""SQLite storage. One local file (data/nbabets.db) holds everything."""
import json
import sqlite3
from pathlib import Path
from typing import Iterable

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    game_id        TEXT PRIMARY KEY,
    game_date      TEXT NOT NULL,          -- NBA (Eastern) date, YYYY-MM-DD
    tip_utc        TEXT,
    status         TEXT,
    home_team_id   INTEGER,
    home_tricode   TEXT,
    home_name      TEXT,                   -- nickname, e.g. 'Celtics'
    away_team_id   INTEGER,
    away_tricode   TEXT,
    away_name      TEXT,
    updated_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS team_form (
    team_id        INTEGER PRIMARY KEY,
    team_name      TEXT,
    season         TEXT,
    last_n         INTEGER,
    gp             INTEGER,
    w              INTEGER,
    l              INTEGER,
    off_rating     REAL,
    def_rating     REAL,
    net_rating     REAL,
    pace           REAL,
    updated_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS player_logs (
    player_id      INTEGER NOT NULL,
    game_id        TEXT NOT NULL,
    player_name    TEXT,
    team_id        INTEGER,
    team_tricode   TEXT,
    game_date      TEXT,
    matchup        TEXT,
    minutes        REAL,
    pts            REAL,
    reb            REAL,
    ast            REAL,
    fg3m           REAL,
    updated_at     TEXT NOT NULL,
    PRIMARY KEY (player_id, game_id)
);
CREATE INDEX IF NOT EXISTS idx_logs_player_date ON player_logs (player_id, game_date);
CREATE INDEX IF NOT EXISTS idx_logs_team ON player_logs (team_id);

CREATE TABLE IF NOT EXISTS markets (
    market_id        TEXT PRIMARY KEY,
    event_id         TEXT,
    event_title      TEXT,
    event_slug       TEXT,
    game_id          TEXT,                 -- matched NBA game, NULL if unmatched
    game_date        TEXT,
    market_type      TEXT,                 -- normalized: moneyline, spread, total, player_points, ...
    raw_market_type  TEXT,                 -- Polymarket's own label, kept for debugging
    question         TEXT,
    group_item_title TEXT,
    line             REAL,
    outcomes         TEXT,                 -- JSON list, e.g. ["Over","Under"]
    prices           TEXT,                 -- JSON list of implied probabilities
    volume           REAL,
    liquidity        REAL,
    best_bid         REAL,
    best_ask         REAL,
    game_start_utc   TEXT,
    updated_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_markets_game ON markets (game_id, market_type);

CREATE TABLE IF NOT EXISTS injuries (
    name_key       TEXT NOT NULL,          -- normalized player name
    team_tricode   TEXT NOT NULL,
    game_date      TEXT NOT NULL,
    player_name    TEXT,
    status         TEXT,                   -- Out, Doubtful, Questionable, Probable, Available
    reason         TEXT,
    report_url     TEXT,
    updated_at     TEXT NOT NULL,
    PRIMARY KEY (name_key, team_tricode, game_date)
);

CREATE TABLE IF NOT EXISTS projections (
    market_id      TEXT PRIMARY KEY,
    game_id        TEXT,
    market_type    TEXT,
    subject        TEXT,                   -- player name, or 'game'
    mean           REAL,                   -- projected stat / margin / total
    sd             REAL,
    probs          TEXT,                   -- JSON list aligned with the market's outcomes
    flags          TEXT,                   -- JSON list of notes (injuries, small sample, ...)
    method         TEXT,
    updated_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS eval_runs (
    run_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at     TEXT NOT NULL,
    game_date      TEXT,
    params         TEXT,                   -- JSON: game_ids, bet_types, budget, risk
    ai_status      TEXT,                   -- 'gemini' or 'offline: <reason>'
    n_candidates   INTEGER,
    n_picks        INTEGER
);

CREATE TABLE IF NOT EXISTS picks (
    pick_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id         INTEGER NOT NULL,
    rank           INTEGER,
    market_id      TEXT,
    game_id        TEXT,
    market_type    TEXT,
    label          TEXT,                   -- e.g. 'Bucks -1.5', 'Over 228.5', 'J. Doe Over 27.5 pts'
    outcome_index  INTEGER,
    outcome        TEXT,
    side           TEXT,                   -- team tricode, 'over' or 'under'
    subject        TEXT,
    line           REAL,                   -- line from this outcome's point of view
    market_price   REAL,
    model_prob     REAL,
    ai_prob        REAL,
    edge           REAL,
    ev             REAL,
    confidence     TEXT,
    stake          REAL,
    take_at        TEXT,                   -- American odds, e.g. '-115'
    pros           TEXT,
    cons           TEXT,
    packet         TEXT,                   -- JSON the AI saw
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS paper_bets (
    bet_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    pick_id        INTEGER,
    game_id        TEXT,
    game_date      TEXT,
    market_type    TEXT,
    label          TEXT,
    side           TEXT,
    subject        TEXT,
    line           REAL,
    price          REAL,
    stake          REAL,
    potential_payout REAL,
    status         TEXT NOT NULL,          -- open, won, lost, void
    payout         REAL,
    result_note    TEXT,
    placed_at      TEXT NOT NULL,
    settled_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_bets_status ON paper_bets (status, game_date);

CREATE TABLE IF NOT EXISTS bankroll_events (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    ts             TEXT NOT NULL,
    kind           TEXT NOT NULL,          -- deposit, stake, payout, refund
    amount         REAL NOT NULL,          -- signed
    bet_id         INTEGER,
    balance_after  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS refresh_log (
    source        TEXT PRIMARY KEY,
    last_attempt  TEXT,
    last_success  TEXT,
    rows          INTEGER,
    last_error    TEXT
);
"""


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def upsert(conn: sqlite3.Connection, table: str, rows: Iterable[dict], keys: list[str]) -> int:
    """Insert rows, updating existing ones that share the key columns."""
    rows = list(rows)
    if not rows:
        return 0
    cols = list(rows[0].keys())
    placeholders = ", ".join("?" for _ in cols)
    updates = ", ".join(f"{c}=excluded.{c}" for c in cols if c not in keys)
    sql = (
        f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders}) "
        f"ON CONFLICT ({', '.join(keys)}) DO UPDATE SET {updates}"
    )
    conn.executemany(sql, [tuple(r.get(c) for c in cols) for r in rows])
    conn.commit()
    return len(rows)


def record_refresh(conn: sqlite3.Connection, source: str, ok: bool, rows: int = 0, error: str | None = None) -> None:
    now = config.utc_now_iso()
    conn.execute(
        """INSERT INTO refresh_log (source, last_attempt, last_success, rows, last_error)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT (source) DO UPDATE SET
             last_attempt = excluded.last_attempt,
             last_success = COALESCE(excluded.last_success, refresh_log.last_success),
             rows = CASE WHEN excluded.last_success IS NULL THEN refresh_log.rows ELSE excluded.rows END,
             last_error = excluded.last_error""",
        (source, now, now if ok else None, rows, None if ok else (error or "unknown error")[:500]),
    )
    conn.commit()


JSON_COLUMNS = ("outcomes", "prices", "probs", "flags", "pros", "cons", "params", "packet")


def rows_to_dicts(rows: Iterable[sqlite3.Row]) -> list[dict]:
    out = []
    for r in rows:
        d = dict(r)
        for k in JSON_COLUMNS:
            if isinstance(d.get(k), str):
                try:
                    d[k] = json.loads(d[k])
                except ValueError:
                    pass
        out.append(d)
    return out
