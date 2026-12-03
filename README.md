# HengSeng / KRX Sentiment → n+1 Price Agent

Retail social sentiment (LIHKG, AAStocks, Naver 종목토론실, Daum) + Exa news for 5 HKEX and 5 KRX
tickers, aligned to price bars in UTC, producing support/resistance, direction, a suggested
position and a walk-forward-validated n+1 close prediction. Output: a static HTML report.

> **Status:** work in progress (P1: prices, Exa news, baseline prediction log). Plan: [PROJECT_PLAN.md](PROJECT_PLAN.md) ·
> Decisions: [docs/DECISIONS.md](docs/DECISIONS.md) · Actors: [ACTORS.md](ACTORS.md)

## Quick start (Python 3.13)
```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && pip install -e . --no-deps
cp .env.example .env   # add your APIFY_TOKEN and EXA_API_KEY
python -m hsagent run --exchange all        # or: --offline (uses data/sample/)  [P6]
```

Available now (P1):
```bash
python -m hsagent ingest --exchange all --what all   # prices (yfinance) + news (Exa) -> data/raw/{date}/
python -m hsagent predict --exchange all             # naive + momentum n+1 -> data/predictions_log.csv
```
Each run is cached per UTC date; pass `--refresh` to fetch again.

## Results
_Filled in during P7._

## Notes
- Educational only, not investment advice.
- 10 trading days is a tiny sample: results are indicative, not statistically significant.
- KRX: since 2025 the Nextrade ATS trades until 20:00 KST; posts after the 15:30 KRX close may
  react to after-hours prices. Alignment still uses the KRX close (ADR-008).
