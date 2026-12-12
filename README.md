# NBAbets

A free, local NBA analytics web app. It pulls tonight's games, team and player stats, and live
market lines, then (in later milestones) uses AI to evaluate bets and track simulated "paper bets."

**Paper betting only.** No real money, no sportsbook accounts.

## Quick start

Needs **Python 3.11+** ([download](https://www.python.org/downloads/); on Windows, tick "Add Python to PATH").

```
git clone https://github.com/welles-carbert/NBAbets.git
cd NBAbets
```

- **Windows:** double-click `start.bat`
- **macOS/Linux:** `chmod +x start.sh && ./start.sh`

The first run sets up a virtual environment and installs packages, then opens
http://localhost:8000. The page refreshes data automatically when it's older than 30 minutes.

**Offline demo:** set `NBABETS_FIXTURES=1` in `.env` to use the bundled *sample* data
(invented players and prices) instead of live APIs.

API docs (auto-generated): http://localhost:8000/docs

## Why it runs locally

stats.nba.com doesn't answer most cloud-server IP addresses, so the app is designed to run on a
laptop on a home or campus network. If a source fails, the status panel shows the error and the
rest of the app keeps working.

## Architecture

One FastAPI process serves both the API (`/api/...`) and the frontend (`/`). Data lives in one
SQLite file (`data/nbabets.db`, not committed).

```
backend/
  config.py            settings (.env overrides)
  db.py                SQLite schema + helpers
  main.py              FastAPI routes + serves frontend/
  connectors/          one module per data source; fetch + shape only
    nba_stats.py       today's games, team form (last 10), bulk player game logs
    polymarket.py      NBA markets: moneyline, spread, total, player props
  pipeline/
    refresh.py         pulls every source, saves, logs freshness per source
  fixtures/            SAMPLE data for offline demos and tests
frontend/index.html    milestone 1 status page (full UI in milestone 7)
tests/                 pytest suite, runs offline on the fixtures
```

| Source | What | Cost |
|---|---|---|
| `nba_api` (stats.nba.com) | Schedule, team ratings/pace, player game logs | Free, no key |
| Polymarket Gamma API | Market lines as implied probabilities | Free, no key |
| Gemini (milestone 4) | Evaluates bets, powers chat | Free tier, key in `.env` |

### API (milestone 1)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | App is up; shows NBA date and fixture mode |
| POST | `/api/refresh?force=` | Pull all sources (skips if data is fresh unless `force=true`) |
| GET | `/api/status` | Freshness and last error per source |
| GET | `/api/games/today` | Tonight's games + market counts by type |
| GET | `/api/games/{game_id}/markets?market_type=` | Markets for one game |

## Roadmap

| # | Milestone | Status |
|---|---|---|
| 1 | Scaffold + data layer (NBA stats, Polymarket, SQLite, refresh) | ✅ done |
| 2 | Injury report connector | ⏳ |
| 3 | Projection engine (fair lines in Python) | ⏳ |
| 4 | Gemini evaluation + ranking (budget / risk filters) | ⏳ |
| 5 | AI chat panel | ⏳ |
| 6 | Paper bets, grading, bankroll | ⏳ |
| 7 | Full frontend | ⏳ |
| 8 | End-to-end test + polish | ⏳ |

## Tests

```
python -m pytest -q
```

## Known unknowns (verify on first live run)

- Polymarket's exact `sportsMarketType` labels. Unrecognized ones show up as `other:<label>`
  in the status page instead of being dropped, so they're easy to spot and map.
- How many player props Polymarket lists per game on a given night.
