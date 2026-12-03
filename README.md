# HengSeng / KRX Sentiment → n+1 Price Agent

Social sentiment from public Telegram stock channels (via our own free Apify actor) + Exa news for 5 HKEX and 5 KRX
tickers, aligned to price bars in UTC, producing support/resistance, direction, a suggested
position and a walk-forward-validated n+1 close prediction. Output: a static HTML report.

> **Status:** work in progress (P5 done: walk-forward models + live log; report in P6). Plan: [PROJECT_PLAN.md](PROJECT_PLAN.md) ·
> Decisions: [docs/DECISIONS.md](docs/DECISIONS.md) · Actors: [ACTORS.md](ACTORS.md)

## Quick start (Python 3.13)
```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && pip install -e . --no-deps
cp .env.example .env   # add your APIFY_TOKEN and EXA_API_KEY
python -m hsagent run --exchange all        # or: --offline (uses data/sample/)  [P6]
```

Available now:
```bash
python -m hsagent deploy-actor                       # once: build the Telegram actor on your Apify account
python -m hsagent ingest --exchange all --what all   # prices + Exa news + Telegram posts -> data/raw/{date}/
python -m hsagent score                              # sentiment (local XLM-R) + daily features -> data/processed/
python -m hsagent analyze                            # S/R, direction, position, signals -> data/processed/snapshot.json
python -m hsagent model                              # walk-forward validation -> data/processed/walkforward_*
python -m hsagent predict --exchange all             # n+1 predictions (baselines + ridge) -> data/predictions_log.csv
python -m hsagent evaluate                           # fill in real next closes, score live predictions
python -m hsagent run                                # daily: ingest -> score -> analyze -> predict -> evaluate
```
Each run is cached per UTC date; pass `--refresh` to fetch again.

## Results
_Filled in during P7._

## Notes
- Educational only, not investment advice.
- 10 trading days is a tiny sample: results are indicative, not statistically significant.
- KRX: since 2025 the Nextrade ATS trades until 20:00 KST; posts after the 15:30 KRX close may
  react to after-hours prices. Alignment still uses the KRX close (ADR-008).
