# AI usage documentation

IDSC 3102 requires documenting all AI use, including AI-assisted coding. This file covers both:
(1) AI used to **build** the app, and (2) AI used **inside** the app.

The group should fill in the blanks marked ✏️ (who reviewed what, and any changes made).

## 1. AI-assisted coding

**Tool:** Claude (Anthropic), used through Claude's chat app with a cloud coding workspace connected
to this GitHub repository.

**How it was used:** the group wrote the requirements in conversation: a free, local NBA betting
analytics app with fresh data on launch, AI-evaluated picks, paper betting, results tracking,
taking picks to other apps, and a chat. Claude turned them into a system spec (shared as a doc), then
wrote the code milestone by milestone. Each milestone is one commit with its own tests.

| Milestone | What the AI generated | Key instructions given | Reviewed by ✏️ | Changes made by the group ✏️ |
|---|---|---|---|---|
| Spec | System spec doc: APIs, tech stack, backend and frontend architecture, user flow, pick logic, build order | "Plan the architecture for backend and frontend, what APIs are used, all free, the app's flow; get a full spec lined up" | | |
| 1 Data layer | FastAPI app, SQLite schema, NBA stats and Polymarket connectors, refresh pipeline, launchers, sample data, tests | "Get something in the repo"; use free APIs only; run locally | | |
| 2 Projections | Market interpretation, team-rating and player-prop projection models | Python computes the numbers, not the AI | | |
| 3 AI evaluation | Data packets, Gemini connector with output schema, ranking, risk filters, Kelly stakes, take-at odds, paper placement | "Find optimal bets; it bets its picks on paper and you can use its picks on your apps" | | |
| 4 Picks UI | Frontend: Tonight, Picks, Results screens, chat panel | Select games, then bet types, then budget and risk; show the best picks | | |
| 5 Injuries | Injury report PDF connector and parser | Use the official NBA report | | |
| 6 Grading | Box-score connector, settlement rules, bankroll, Results data | "Real results" | | |
| 7 Chat | Grounded, streamed chat endpoint | "A spot to chat with the AI" | | |
| 8 Ship | README, instructor guide, this file | Instructor must be able to run and reproduce it | | |

**How AI output was checked:** every milestone shipped with automated tests (49 at the end), all run
on sample data, and the UI was checked with screenshots in a headless browser. Live NBA and
Polymarket data could not be reached from the AI's cloud workspace, so live behavior was checked by
the group on a laptop ✏️ (date and result).

**Known AI limitations in the code:** the projection formulas and thresholds are reasonable defaults,
not calibrated models. Polymarket's exact market labels and spread convention, and the injury-report
URL pattern, were written from documentation and need confirming on a live run (see README, "Known
unknowns").

## 2. AI inside the product

**Model:** Gemini (`gemini-3.5-flash` by default) through the Google AI Studio free tier, called with
the `google-genai` Python SDK. Free-tier prompts may be used by Google to improve its products; the
app only sends public NBA data and market prices.

**Where it's used**

1. **Pick evaluation** (`backend/connectors/gemini.py`, `backend/pipeline/evaluate.py`): one call per
   selected game. Input: a compact JSON packet (team form, rest days, injuries, key absences,
   candidate bets with market and model probabilities, player last-10 logs). Output, enforced by a
   JSON schema: adjusted probability, confidence, pros and cons per candidate.
2. **Chat** (`backend/pipeline/chat.py`): answers questions using the same packets plus the latest
   picks and bankroll.

**Guardrails**

- **Projection first:** Python computes every probability; the AI may move one by at most 10
  percentage points, and the code clamps anything outside that.
- **Data only:** both prompts tell the model to use only the supplied JSON and to say when
  something isn't in it.
- **Validated output:** malformed or missing AI output falls back to the projection.
- **Works without AI:** no key or an AI error still produces picks, labeled "AI offline".
- **Transparency:** every pick stores the exact packet the AI saw, viewable in the app.
- **No real money:** picks are paper bets; the app never connects to a sportsbook.

**Prompt rules (verbatim summary):** start from `model_prob`; adjust at most ±0.10 for injuries, rest,
form, pace, sample size and flags; "high" confidence only when the data clearly supports the bet; 1–3
specific pros and cons citing numbers; return an assessment for every candidate id.
