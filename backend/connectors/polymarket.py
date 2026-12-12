"""Polymarket connector (Gamma API, public, no key needed).

Fetches open NBA events, keeps the ones whose games are on the requested NBA
date, flattens their markets, labels each market with a normalized type and
links it to an NBA game_id.

Prices are implied probabilities: 0.62 on "Over" means the market gives the
over a 62% chance.
"""
import json
import time
from datetime import date, datetime

import httpx

from .. import config
from . import _fixtures

GAMMA_URL = "https://gamma-api.polymarket.com"
PAGE_SIZE = 100
MAX_PAGES = 10


# ---------- fetch ----------

def _get(client: httpx.Client, path: str, params: dict, retries: int = 3):
    for attempt in range(retries):
        try:
            resp = client.get(f"{GAMMA_URL}{path}", params=params)
            if resp.status_code == 429 and attempt < retries - 1:
                time.sleep(2 * (attempt + 1))
                continue
            resp.raise_for_status()
            return resp.json()
        except httpx.TransportError:
            if attempt == retries - 1:
                raise
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Polymarket request failed: {path}")


def game_slugs(game: dict, game_date: date) -> list[str]:
    """Polymarket names game pages like 'nba-uta-phx-2026-10-16' (away-home-date). Try both orders."""
    a, h = (game.get("away_tricode") or "").lower(), (game.get("home_tricode") or "").lower()
    d = game_date.isoformat()
    return [f"nba-{a}-{h}-{d}", f"nba-{h}-{a}-{d}"] if a and h else []


def fetch_nba_events(games: list[dict] | None = None, game_date: date | None = None) -> list[dict]:
    """Tonight's NBA game events.

    1. Direct lookup by each game's slug (fast, exact).
    2. If any game wasn't found that way (Polymarket may abbreviate a team
       differently), scan the open NBA events list as a fallback.
    """
    if config.FIXTURES:
        return _fixtures.load("polymarket_events.json")
    events: dict[str, dict] = {}
    found_games = 0
    with httpx.Client(timeout=30, headers={"User-Agent": "NBAbets/0.1 (student project)"}) as client:
        for g in games or []:
            for slug in game_slugs(g, game_date):
                batch = [ev for ev in (_get(client, "/events", {"slug": slug}) or [])
                         if str(ev.get("slug", "")).lower() == slug]
                if batch:
                    for ev in batch:
                        events[str(ev.get("id"))] = ev
                    found_games += 1
                    break
                time.sleep(0.15)
        if not games or found_games < len(games):
            for page in range(MAX_PAGES):
                batch = _get(client, "/events", {
                    "tag_slug": "nba", "active": "true", "closed": "false",
                    "limit": PAGE_SIZE, "offset": page * PAGE_SIZE,
                })
                if not batch:
                    break
                for ev in batch:
                    events.setdefault(str(ev.get("id")), ev)
                if len(batch) < PAGE_SIZE:
                    break
                time.sleep(0.3)
    return list(events.values())


# ---------- parse ----------

def parse_dt(value) -> datetime | None:
    """Parse Polymarket timestamps such as '2026-12-03T00:30:00Z' or '2026-12-03 00:30:00+00'."""
    if not value:
        return None
    s = str(value).strip().replace(" ", "T").replace("Z", "+00:00")
    if len(s) >= 3 and s[-3] in "+-" and s[-2:].isdigit():  # '+00' -> '+00:00'
        s = s + ":00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=config.UTC)


def _json_list(value) -> list:
    if isinstance(value, list):
        return value
    if not value:
        return []
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, list) else []
    except (TypeError, ValueError):
        return []


def _float(v):
    try:
        return None if v is None or v == "" else float(v)
    except (TypeError, ValueError):
        return None


# Polymarket's sportsMarketType labels are mapped to our own types.
# Unrecognized labels are kept as 'other:<label>' so nothing is silently lost.
_TYPE_RULES = [
    ("first_half", None), ("1h", None),          # period markets: out of scope for v1
    ("team_total", None),                        # team totals: out of scope for v1
    ("moneyline", "moneyline"),
    ("spread", "spread"),
    ("total", "total"),
    ("point", "player_points"),
    ("rebound", "player_rebounds"),
    ("assist", "player_assists"),
    ("three", "player_threes"),
]


def normalize_type(raw_type: str | None, question: str = "") -> str:
    label = (raw_type or "").strip().lower()
    if label:
        for needle, mapped in _TYPE_RULES:
            if needle in label:
                return mapped or f"other:{label}"
        return f"other:{label}"
    # No label: fall back to the question text.
    q = question.lower()
    if "o/u" in q or "over/under" in q:
        for needle, mapped in (("point", "player_points"), ("rebound", "player_rebounds"),
                               ("assist", "player_assists")):
            if needle in q:
                return mapped
        return "total"
    if "spread" in q:
        return "spread"
    return "other:unlabeled"


def event_start(event: dict) -> datetime | None:
    for m in event.get("markets") or []:
        dt = parse_dt(m.get("gameStartTime"))
        if dt:
            return dt
    return parse_dt(event.get("startTime"))


def match_game(event: dict, games: list[dict]) -> str | None:
    """Link a Polymarket event to an NBA game by team nicknames or tricodes."""
    title = (event.get("title") or "").lower()
    slug = (event.get("slug") or "").lower()
    for g in games:
        home, away = (g.get("home_name") or "").lower(), (g.get("away_name") or "").lower()
        if home and away and home in title and away in title:
            return g["game_id"]
        h3, a3 = (g.get("home_tricode") or "").lower(), (g.get("away_tricode") or "").lower()
        if h3 and a3 and (f"-{a3}-{h3}-" in f"-{slug}-" or f"-{h3}-{a3}-" in f"-{slug}-"):
            return g["game_id"]
    return None


def parse_markets(events: list[dict], game_date: date, games: list[dict]) -> list[dict]:
    """Flatten events into market rows for games on game_date (NBA/Eastern date)."""
    now = config.utc_now_iso()
    rows = []
    for ev in events:
        start = event_start(ev)
        if not start or start.astimezone(config.NBA_TZ).date() != game_date:
            continue  # futures, awards, other days
        game_id = match_game(ev, games)
        for m in ev.get("markets") or []:
            if m.get("closed"):
                continue
            mtype = normalize_type(m.get("sportsMarketType"), m.get("question") or "")
            prices = [_float(p) for p in _json_list(m.get("outcomePrices"))]
            rows.append({
                "market_id": str(m.get("id")),
                "event_id": str(ev.get("id")),
                "event_title": ev.get("title"),
                "event_slug": ev.get("slug"),
                "game_id": game_id,
                "game_date": game_date.isoformat(),
                "market_type": mtype,
                "raw_market_type": m.get("sportsMarketType"),
                "question": m.get("question"),
                "group_item_title": m.get("groupItemTitle"),
                "line": _float(m.get("line")),
                "outcomes": json.dumps(_json_list(m.get("outcomes"))),
                "prices": json.dumps(prices),
                "volume": _float(m.get("volumeNum", m.get("volume"))),
                "liquidity": _float(m.get("liquidityNum", m.get("liquidity"))),
                "best_bid": _float(m.get("bestBid")),
                "best_ask": _float(m.get("bestAsk")),
                "game_start_utc": start.astimezone(config.UTC).isoformat(timespec="seconds"),
                "updated_at": now,
            })
    return rows
