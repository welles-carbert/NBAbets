# NBAbets

A free NBA betting analytics web app that runs on your laptop. When you start it, it pulls fresh
NBA stats, injuries and live market lines, finds the bets with the highest expected value for the
games and bet types you choose, places its picks as **paper bets**, and grades them against real
final scores.

**Paper betting only.** The app never places real wagers or touches real money. Each pick shows a
"take at" price you can compare against your own sportsbook app if you choose to bet yourself.
Follow your state's laws and age limits.

## Quick start

Needs **Python 3.11+** ([download](https://www.python.org/downloads/); on Windows, tick
"Add Python to PATH" during install).

```
git clone https://github.com/welles-carbert/NBAbets.git
cd NBAbets
```

- **Windows:** double-click `start.bat`
- **macOS/Linux:** `chmod +x start.sh && ./start.sh`

The first run creates a virtual environment, installs packages, copies `.env.example` to `.env`
and opens http://localhost:8000.

**Turn on the AI (free, optional):** get a key at https://aistudio.google.com, paste it into `.env`
as `GEMINI_API_KEY=...`, and restart. Don't link a billing account to that key's project. Without a
key the app still works and labels picks "AI offline".

## Using it

1. **Tonight**: the app refreshes data older than 30 minutes and grades any finished paper bets.
2. Pick games, then bet types (Moneyline, Spread, Total, Points, Rebounds, Assists, Threes).
3. Choose a stake range and a risk level (Low, Medium, High), then press **Find best bets**.
4. **Picks**: the top 5 bets by expected value, each with market vs model vs AI probability, edge,
   stake, "take at" odds, pros and cons, and **What the AI saw**. They're placed on paper
   automatically. **Copy slip** copies them as text.
5. **Results**: record, ROI, profit and a settled-bankroll chart. Bets settle once games are final.
6. **Chat**: ask about tonight's games and picks. Answers come only from the app's data.

## Instructor guide: reproduce the results

Live data depends on the day's NBA schedule, so the app includes a **sample-data mode** that runs
the same way on any day with no keys and no internet:

1. Install Python 3.11+, clone the repo, run `start.bat` (or `./start.sh`) once, then close it.
2. Open `.env`, set `NBABETS_FIXTURES=1`, save, and start the app again.
3. Click **Select all**, then **Find best bets**: picks appear and are placed on paper.
4. Open **Results** and click **Grade finished games**: the bets settle against the sample final
   scores (a mixed record), and the bankroll chart updates.
5. To start over, delete the `data/` folder.
6. Run the automated tests: `.venv\Scripts\python -m pytest -q` (Windows) or
   `.venv/bin/python -m pytest -q` (macOS/Linux). They run offline on the sample data.

The sample data (invented players, prices and scores) is in `backend/fixtures/` and labeled
SAMPLE in every file.

## Tech stack

| Layer | Technology | Used for |
|---|---|---|
| **Frontend** | HTML5 + CSS3 | Layout and dark dashboard styling (`frontend/index.html`, `styles.css`) |
| **Frontend** | Vanilla JavaScript (ES2020, `fetch`) | Screens, selections, API calls, streamed chat, SVG chart (`frontend/app.js`) |
| **Backend** | Python 3.11+ | All server code |
| **Backend** | FastAPI | REST API under `/api` and serving the frontend |
| **Backend** | Uvicorn | Local web server on localhost:8000 |
| **Backend** | Pydantic | Validating requests and the AI's JSON output |
| **Backend** | httpx | Polymarket calls, injury report download |
| **Backend** | nba_api | Client for stats.nba.com and the NBA live feed |
| **Backend** | pdfplumber | Reading the injury report PDF |
| **Backend** | google-genai | Gemini SDK for evaluation and chat |
| **Data store** | SQLite (built into Python) | One local file, `data/nbabets.db` |
| **Dev tools** | Git/GitHub, pytest, Claude (AI coding assistant, see `AI_USAGE.md`) | Version control, tests, code generation |

No Node.js, React or npm: one language and one process keep installation to a double-click. The
frontend only talks to the backend through the JSON API, so it could be swapped for React later
without backend changes.

### External APIs (all free)

| API | Provides | Key? |
|---|---|---|
| stats.nba.com (via `nba_api`) | Tonight's slate, team ratings and pace (last 10), player game logs | No |
| cdn.nba.com live feed (via `nba_api`) | Final box scores for grading | No |
| NBA official injury report (PDF) | Out / Doubtful / Questionable / Probable | No |
| Polymarket Gamma API | Moneyline, spread, total and player-prop lines as probabilities | No |
| Gemini API (Google AI Studio) | AI adjustment, pros/cons, chat | Free key |

stats.nba.com doesn't answer most cloud-server IP addresses, so the app is built to run on a laptop
on a home or campus network.

## How picks are made

1. **Projections (Python, no AI).** Team markets: expected points from both teams' last-10 offense,
   defense and pace plus home court, then normal-curve probabilities for moneyline, spread and total.
   Props: recency-weighted average of the player's last 10 games, adjusted for the opponent's pace
   (and defense for points). Out players are skipped; key absences are flagged.
2. **AI adjustment (Gemini).** For each selected game the AI gets a compact data packet and may move
   each probability by at most 10 points, with a confidence level, pros and cons. It must use only
   the packet. Errors or no key fall back to the projections.
3. **Ranking.** Edge = AI probability − market price; expected value = probability ÷ price − 1.
   Risk level sets the allowed bet types, minimum edge, market volume and confidence. Top 5 by
   expected value, at most 2 per game.
4. **Stakes.** Fractional Kelly on the paper bankroll (10% / 25% / 50% for Low / Medium / High),
   clamped to your stake range.
5. **Take-at odds.** The worst American odds still worth betting, with a 2-point safety margin.

All thresholds live in `backend/config.py` and are starting defaults to tune against graded results.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | App up, NBA date, sample-data mode |
| GET | `/api/options` | Bet types, risk levels, stake ranges, AI on/off |
| POST | `/api/refresh?force=` | Pull every source (skips fresh data unless `force=true`) |
| GET | `/api/status` | Freshness and last error per source |
| GET | `/api/games/today` | Tonight's games with market counts and injuries |
| GET | `/api/games/{id}/markets` | Markets for one game |
| POST | `/api/evaluate` | `{game_ids, bet_types, budget_min, budget_max, risk}` → top picks, placed on paper |
| GET | `/api/runs/latest` | The last evaluation and its picks |
| GET | `/api/picks/{id}/packet` | The exact data the AI saw |
| POST | `/api/grade` | Settle finished paper bets |
| GET | `/api/bankroll` | Balance, record, ROI, history |
| GET | `/api/bets?status=` | Paper bets |
| POST | `/api/chat` | `{message, game_ids, history}` → streamed answer |

Interactive docs: http://localhost:8000/docs

## Project layout

```
backend/
  config.py              settings and pick-engine defaults (.env overrides)
  db.py                  SQLite schema and helpers
  main.py                FastAPI routes; serves frontend/
  connectors/            one module per external source (fetch + shape only)
    nba_stats.py  nba_live.py  injuries.py  polymarket.py  gemini.py
  pipeline/
    refresh.py           pulls every source, logs freshness
    markets.py           what each market outcome means (team, side, line, player)
    projections.py       fair probabilities, no AI
    packets.py           the data packet the AI sees
    evaluate.py          AI adjustment, ranking, risk filters, stakes, paper placement
    ledger.py            paper bankroll and bets
    grade.py             settles bets from final box scores
    chat.py              grounded chat
  fixtures/              SAMPLE data for offline demos and tests
frontend/                index.html, styles.css, app.js
tests/                   pytest suite (runs offline)
```

## Known unknowns (check on the first live run)

- **Polymarket labels:** unrecognized market types show up as `other:<label>` in the game cards
  instead of being dropped.
- **Polymarket spreads:** the code assumes the line applies to the first outcome's team
  (`backend/pipeline/markets.py`). Compare one spread pick with polymarket.com.
- **Injury report URL:** found automatically from the published pattern; if the status bar shows
  an injury-report error, set `INJURY_REPORT_URL` in `.env`.
- **Projections:** starting heuristics, not calibrated. The Results page measures how they really do.
