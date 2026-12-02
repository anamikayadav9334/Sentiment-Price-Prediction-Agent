# CLAUDE.md: rules for Claude Code in this repo

Project: HengSeng / KRX social-sentiment → n+1 price agent (CrowdWisdomTrading intern task).
The source of truth is **PROJECT_PLAN.md**. Decision history is in **docs/DECISIONS.md**. Read both before any work.

## How to work
1. **One phase at a time** (P0 → P7 in PROJECT_PLAN.md §11). Do only the phase the user names.
2. At the start of a phase, list the files you'll create or change and any package you'll install, then **wait for "go"**.
3. At the end of a phase: run `ruff check .` and `pytest -q`, show a short summary, then **commit** with the phase's commit message from §11. Never push without asking.
4. Then stop and wait. Don't start the next phase on your own.

## Hard rules
- **Ask before installing anything.** Allowed packages are only those in PROJECT_PLAN.md §5 (+ sentencepiece, protobuf per ADR-014), installed into `.venv` with `pip install -r requirements.txt && pip install -e . --no-deps`. No global installs, no `sudo`, no `curl | bash`, no packages that aren't on that list.
- **Never read, print, log or commit `.env`** or any real key. Use `os.environ` via python-dotenv. `.env` must be in `.gitignore` from P0.
- Before every commit, run: `git diff --cached | grep -Ein "apify_api_[A-Za-z0-9]{10,}|(EXA_API_KEY|APIFY_TOKEN)\s*=\s*['\"]?[A-Za-z0-9_-]{16,}"` (ADR-019) and check that nothing real matches (placeholders in `.env.example` must be empty).
- **No paid LLM APIs.** Sentiment = local `cardiffnlp/twitter-xlm-roberta-base-sentiment` only.
- **Cap Apify spend:** always pass `maxItems` and, for pay-per-event actors, `maxTotalChargeUsd` (or the actor's charge cap). Cache raw outputs in `data/raw/{date}/` and reuse them. Never re-scrape when a cache exists unless `--refresh` is passed.
- **No look-ahead.** Features for trading day t only use data timestamped before the close of day t (PROJECT_PLAN.md §7.2). Keep the leakage test passing.
- **No random train/test splits.** Walk-forward only.
- Never invent results. If a scraper returns nothing, say so and record it in the report.
- Don't delete user files. Ask first.

## Conventions
- Python 3.13 (ADR-013), package in `src/hsagent/`, CLI via typer: `python -m hsagent <cmd>`.
- All timestamps are timezone-aware **UTC** inside the pipeline. Convert only for display.
- Pydantic v2 models in `schemas.py`. Missing source fields = `None`, never 0.
- Every Apify actor used goes into `ACTORS.md` (actor ID, input JSON, cost note).
- Type hints + short docstrings. Small functions. Tests in `tests/`.
- Any new decision (library swap, source swap, method change) gets an entry in `docs/DECISIONS.md` in the same commit.

## Phase prompts (copy-paste to Claude Code)
- **P0:** "Do Phase P0: scaffold the repo per PROJECT_PLAN.md §6, with .gitignore, .env.example, requirements.txt (pinned, not installed yet), config/universe.yaml from §3, README stub. No installs. Then commit."
- **P1:** "Do Phase P1: create .venv, install requirements (show me the list first), implement schemas.py, prices (yfinance daily 90d + 60m 30d) and Exa news (10-day window, highlights), plus a minimal naive/momentum predictions_log.csv logger (ADR-018). Add tests. Commit."
- **P2:** "Do Phase P2: test the LIHKG Store actor with a 20-item capped run on one ticker. Check AAStocks options. For Naver 종목토론실 and Daum, build our own Apify actors in actors/ if no Store actor works. Fill ACTORS.md. Commit."
- **P3:** "Do Phase P3: sentiment scoring + slang lexicon, UTC alignment per §7.2, daily features per §7.1, leakage test. Commit."
- **P4:** "Do Phase P4: S/R (§7.3), direction & position (§7.4), creative signals (§8). Commit."
- **P5:** "Do Phase P5: naive + momentum baselines, pooled ridge/logistic, expanding walk-forward, metrics, predictions_log.csv, `evaluate` command. Commit."
- **P6:** "Do Phase P6: static Plotly + Jinja2 report per §9 with a 'data as of' timestamp and an --offline sample run. Commit."
- **P7:** "Do Phase P7: run evaluate on the logged days, write README results + screenshots, draft the submission email (no keys in the repo). Commit."
