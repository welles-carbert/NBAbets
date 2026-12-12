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
