"""NBA official injury report connector.

The league publishes the report as a PDF several times on game days. This
module finds the newest one, reads it with pdfplumber, and returns one row per
listed player: team, status (Out, Doubtful, Questionable, Probable, Available)
and reason.

URL pattern (verify on the first live run; override with INJURY_REPORT_URL in .env):
  https://ak-static.cms.nba.com/referee/injury/Injury-Report_YYYY-MM-DD_HH_MMPM.pdf  (15-minute reports)
  https://ak-static.cms.nba.com/referee/injury/Injury-Report_YYYY-MM-DD_HHPM.pdf     (hourly reports)

If no report is found the refresh logs an error and everything else still works.
"""
import io
import re
from datetime import date, datetime, timedelta

import httpx

from .. import config
from ..pipeline.markets import name_key
from . import _fixtures

BASE = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_"
STATUSES = ("Out", "Doubtful", "Questionable", "Probable", "Available")
SEARCH_HOURS = 14

PLAYER_RE = re.compile(
    r"([A-Z][A-Za-z'\.\-]+(?: [A-Z][A-Za-z'\.\-]+)*(?: (?:Jr\.?|Sr\.?|II|III|IV))?),\s*"
    r"([A-Z][A-Za-z'\.\-]+(?: [A-Z][A-Za-z'\.\-]+)*)\s+(" + "|".join(STATUSES) + r")\b\s*(.*)"
)


def team_names() -> dict[str, str]:
    """Full team name -> tricode, including names the report uses ('LA Clippers')."""
    from nba_api.stats.static import teams

    out = {t["full_name"]: t["abbreviation"] for t in teams.get_teams()}
    out["LA Clippers"] = "LAC"
    return out


def candidate_urls(now_et: datetime) -> list[str]:
    """Newest-first guesses for report URLs over the last SEARCH_HOURS hours."""
    urls, t = [], now_et.replace(minute=now_et.minute - now_et.minute % 15, second=0, microsecond=0)
    for _ in range(SEARCH_HOURS * 4):
        d = t.strftime("%Y-%m-%d")
        hh, ampm = t.strftime("%I"), t.strftime("%p")
        urls.append(f"{BASE}{d}_{hh}_{t.strftime('%M')}{ampm}.pdf")
        if t.minute == 0:
            urls.append(f"{BASE}{d}_{hh}{ampm}.pdf")
        t -= timedelta(minutes=15)
    return urls


def find_report_url(client: httpx.Client) -> str | None:
    if config.INJURY_REPORT_URL:
        return config.INJURY_REPORT_URL
    for url in candidate_urls(datetime.now(config.NBA_TZ)):
        try:
            r = client.head(url)
        except httpx.HTTPError:
            continue
        if r.status_code == 200:
            return url
    return None


def parse_report_text(text: str, names: dict[str, str]) -> list[dict]:
    """Turn the PDF's text into rows. Team names carry over to following lines."""
    rows, team = [], None
    for line in text.splitlines():
        rest = line.strip()
        # A team name on the line starts a new team block; the player (if any) follows it.
        found = [(rest.rfind(n) + len(n), n) for n in names if n in rest]
        if found:
            end, team = max(found)
            rest = rest[end:].strip()
        m = PLAYER_RE.match(rest)
        if not m or not team:
            continue
        last, first, status, reason = m.groups()
        rows.append({"team": team, "player": f"{last}, {first}", "status": status, "reason": reason.strip()})
    return rows


def _rows_to_records(raw_rows: list[dict], game_date: date, games: list[dict], url: str) -> list[dict]:
    names = team_names()
    playing = {g["home_tricode"] for g in games} | {g["away_tricode"] for g in games}
    now = config.utc_now_iso()
    out = {}
    for r in raw_rows:
        tri = names.get(r["team"])
        if not tri or (playing and tri not in playing):
            continue
        last, _, first = r["player"].partition(",")
        player = f"{first.strip()} {last.strip()}".strip()
        key = name_key(player)
        out[(key, tri)] = {"name_key": key, "team_tricode": tri, "game_date": game_date.isoformat(),
                           "player_name": player, "status": r["status"], "reason": r.get("reason") or None,
                           "report_url": url, "updated_at": now}
    return list(out.values())


def fetch_injuries(game_date: date, games: list[dict]) -> list[dict]:
    if config.FIXTURES:
        raw = _fixtures.load("injury_report.json")
        return _rows_to_records(raw["rows"], game_date, games, raw["report_url"])

    import pdfplumber

    with httpx.Client(timeout=20, follow_redirects=True,
                      headers={"User-Agent": "Mozilla/5.0 (NBAbets student project)"}) as client:
        url = find_report_url(client)
        if not url:
            raise RuntimeError(f"no injury report found in the last {SEARCH_HOURS} hours "
                               "(set INJURY_REPORT_URL in .env to point at one)")
        pdf_bytes = client.get(url).raise_for_status().content
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    return _rows_to_records(parse_report_text(text, team_names()), game_date, games, url)
