"""Central settings. Values can be overridden in .env (see .env.example)."""
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# The NBA schedules its "day" in Eastern time; we display in local time.
NBA_TZ = ZoneInfo("America/New_York")
LOCAL_TZ = ZoneInfo(os.getenv("LOCAL_TZ", "America/Chicago"))
UTC = ZoneInfo("UTC")

DB_PATH = Path(os.getenv("NBABETS_DB", str(ROOT / "data" / "nbabets.db")))

# Fixture mode: use the sample data in backend/fixtures instead of live APIs.
FIXTURES = os.getenv("NBABETS_FIXTURES", "0") == "1"
FIXTURE_DIR = ROOT / "backend" / "fixtures"

# Data older than this triggers an automatic refresh on launch.
STALE_MINUTES = int(os.getenv("NBABETS_STALE_MINUTES", "30"))
# How far back to pull player game logs (one bulk request).
LOG_LOOKBACK_DAYS = int(os.getenv("NBABETS_LOG_LOOKBACK_DAYS", "45"))
# Pause between stats.nba.com requests; it throttles rapid calls.
NBA_REQUEST_PAUSE = float(os.getenv("NBABETS_NBA_PAUSE", "1.0"))
NBA_TIMEOUT = int(os.getenv("NBABETS_NBA_TIMEOUT", "60"))


# ---------- Pick engine defaults (tuned later from graded results) ----------
HOME_COURT_POINTS = float(os.getenv("NBABETS_HOME_COURT", "2.0"))
SD_MARGIN = float(os.getenv("NBABETS_SD_MARGIN", "12.0"))   # spread of final margins, points
SD_TOTAL = float(os.getenv("NBABETS_SD_TOTAL", "18.0"))     # spread of game totals, points
PROP_LOOKBACK_GAMES = 10
PROP_MIN_GAMES = 5
PROP_SD_FLOOR = {"pts": 3.5, "reb": 2.0, "ast": 1.5, "fg3m": 0.9}
KEY_PLAYER_MINUTES = 24.0  # an "Out" player averaging this many minutes is flagged as key

STARTING_BANKROLL = float(os.getenv("NBABETS_BANKROLL", "1000"))
MAX_PICKS = 5
MAX_PICKS_PER_GAME = 2
CANDIDATES_PER_GAME = 8     # best pre-AI candidates per game sent to Gemini
AI_MAX_SHIFT = 0.10         # Gemini may move a probability at most this much
TAKE_AT_BUFFER = 0.02       # safety margin for "take at" odds
MIN_PRICE, MAX_PRICE = 0.03, 0.97

GAME_TYPES = ("moneyline", "spread", "total")
PROP_TYPES = ("player_points", "player_rebounds", "player_assists", "player_threes")
BET_TYPES = GAME_TYPES + PROP_TYPES

RISK_LEVELS = {
    "low":    {"types": GAME_TYPES, "min_edge": 0.05, "min_volume": 20000, "min_conf": "high",   "kelly": 0.10},
    "medium": {"types": BET_TYPES,  "min_edge": 0.03, "min_volume": 5000,  "min_conf": "medium", "kelly": 0.25},
    "high":   {"types": BET_TYPES,  "min_edge": 0.02, "min_volume": 1000,  "min_conf": "low",    "kelly": 0.50},
}

# ---------- Gemini ----------
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
GEMINI_TIMEOUT_S = int(os.getenv("NBABETS_GEMINI_TIMEOUT", "60"))
FORCE_OFFLINE_AI = os.getenv("NBABETS_OFFLINE_AI", "0") == "1"  # skip Gemini even with a key

# ---------- Injury report ----------
INJURY_REPORT_URL = os.getenv("INJURY_REPORT_URL", "").strip()  # optional manual override


def nba_today() -> date:
    """Today's date on the NBA (Eastern) calendar. NBABETS_DATE=YYYY-MM-DD overrides."""
    override = os.getenv("NBABETS_DATE")
    if override:
        return date.fromisoformat(override)
    return datetime.now(NBA_TZ).date()


def season_for(d: date) -> str:
    """NBA season string for a date, e.g. 2026-12-02 -> '2026-27'."""
    start = d.year if d.month >= 10 else d.year - 1
    return f"{start}-{str(start + 1)[2:]}"


def utc_now() -> datetime:
    return datetime.now(UTC)


def utc_now_iso() -> str:
    return utc_now().isoformat(timespec="seconds")


def days_ago(d: date, n: int) -> date:
    return d - timedelta(days=n)
