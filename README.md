# HengSeng / KRX Sentiment → n+1 Price Agent

Social sentiment from public Telegram stock channels (via our own free Apify actor) + Exa news for 5 HKEX and 5 KRX
tickers, aligned to price bars in UTC, producing support/resistance, direction, a suggested
position and a walk-forward-validated n+1 close prediction. Output: a static HTML report.

> **Live report:** https://anamikayadav9334.github.io/Sentiment-Price-Prediction-Agent/ (updated every trading day by GitHub Actions)  
> **Status:** complete pipeline, report and daily auto-update. Results below. Plan: [PROJECT_PLAN.md](PROJECT_PLAN.md) ·
> Decisions: [docs/DECISIONS.md](docs/DECISIONS.md) · Actors: [ACTORS.md](ACTORS.md)

## Quick start (Python 3.13)
```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && pip install -e . --no-deps
cp .env.example .env   # add your own APIFY_TOKEN and EXA_API_KEY (see “Using your own keys”)
python -m hsagent deploy-actor              # once: build the Telegram actor in your Apify account
python -m hsagent run                       # daily: ingest -> score -> analyze -> predict -> evaluate -> model -> report
python -m hsagent run --offline             # no keys needed: rebuilds everything from data/sample/ -> reports/sample/index.html
```

Individual steps:
```bash
python -m hsagent deploy-actor                       # once: build the Telegram actor on your Apify account
python -m hsagent ingest --exchange all --what all   # prices + Exa news + Telegram posts -> data/raw/{date}/
python -m hsagent score                              # sentiment (local XLM-R) + daily features -> data/processed/
python -m hsagent analyze                            # S/R, direction, position, signals -> data/processed/snapshot.json
python -m hsagent model                              # walk-forward validation -> data/processed/walkforward_*
python -m hsagent predict --exchange all             # n+1 predictions (baselines + ridge) -> data/predictions_log.csv
python -m hsagent evaluate                           # fill in real next closes, score live predictions
python -m hsagent report                             # static HTML report -> reports/index.html
```
Each run is cached per UTC date; pass `--refresh` to fetch again.

## Automatic daily run
[`.github/workflows/daily.yml`](.github/workflows/daily.yml) runs the full pipeline at 09:30 UTC, Monday to Friday (after both markets close), commits the new data and publishes the report to GitHub Pages. It needs two repository secrets, `APIFY_TOKEN` and `EXA_API_KEY` (Settings → Secrets and variables → Actions). You can also start it by hand from the Actions tab (“daily” → Run workflow).

## Results (as of the 3 Dec 2026 close)

![KRX overview: summary tiles, ranked table, mentions and sentiment charts](docs/screenshots/report_overview_krx.png)

<details><summary>More screenshots</summary>

![HKEX overview](docs/screenshots/report_overview_hkex.png)
![Per-ticker panels: price with support/resistance, daily sentiment, quote cards](docs/screenshots/report_ticker_panels.png)
![Model check: walk-forward vs. baselines](docs/screenshots/report_model_check.png)

</details>

**Data collected (10-day window):** 537 ticker-tagged Telegram posts (HK 286, KR 251) from 11 public channels and ~80 Exa news articles, scored by the local XLM-R model. All 10 tickers have data; Kakao is flagged low-volume (2 mentions).

**Signals today:** KRX: NAVER, SK Hynix and Samsung are Bullish → Long (reward/risk 4.8, 3.1 and 2.5); Samsung also flags *retail bullish / news bearish*. HKEX: mostly Neutral → Flat; Xiaomi is Bearish but stays Flat because its reward/risk (0.42) is below 1.

**Walk-forward validation** (expanding window, no random splits; MAE = mean absolute error of the next-day return ≈ % price error; "vs naive" > 0 is better than *tomorrow = today*):

| Exchange / run | Model | Test days | MAE % | vs naive | Direction hit |
|---|---|---|---|---|---|
| HK, sentiment window | naive | 3 | 1.76 | – | – |
| | momentum5 | 3 | 2.10 | −18.9% | 33% |
| | ridge_price | 3 | 2.21 | −25.2% | 40% |
| | ridge_sent | 3 | 3.77 | −113.4% | 60% |
| | logit_sent | 3 | – | – | 33% |
| HK, 90-day prices | naive | 41 | 2.13 | – | – |
| | momentum5 | 41 | 2.40 | −12.6% | 52% |
| | ridge_price | 41 | 2.20 | −3.2% | 51% |
| KR, sentiment window | naive | 3 | 1.68 | – | – |
| | **momentum5** | 3 | **1.38** | **+17.9%** | **80%** |
| | ridge_price | 3 | 2.23 | −33.0% | 73% |
| | ridge_sent | 3 | 3.43 | −104.4% | 47% |
| | logit_sent | 3 | – | – | 60% |
| KR, 90-day prices | naive | 39 | 3.13 | – | – |
| | momentum5 | 39 | 3.51 | −12.2% | 45% |
| | ridge_price | 39 | 3.37 | −7.9% | 48% |

**Live n+1 check:** 40 predictions (4 models × 10 tickers) were logged for the 3 Dec close. They are checked automatically against the real next close by the daily GitHub Actions run, and the results appear in the *Live prediction log* on the [live report](https://anamikayadav9334.github.io/Sentiment-Price-Prediction-Agent/).

**Honest reading:**
- *Tomorrow = today* is hard to beat on error, as expected for daily prices. Over 90 days the price-only models are close to a coin flip on direction (45–52%).
- The sentiment model (`ridge_sent`) is the worst on error so far. It has only ~7 sessions of sentiment (15–25 training rows), and the first scrape inflated mention spikes on 3 Dec (ADR-022). Settings were fixed in advance and **not** tuned on the test days.
- With 3 test sessions none of this is statistically significant. The pipeline is built so the evidence grows every trading day.

## Using your own keys
No keys are included in this repo or the submission. To run it live:
1. Get a free **Apify** token (console.apify.com → Settings → API & Integrations) and an **Exa** key (dashboard.exa.ai).
2. `cp .env.example .env` and paste both keys.
3. `python -m hsagent deploy-actor` (builds the Telegram actor in *your* Apify account; ≈ $0.01–0.02 of the free credit per daily run).
4. `python -m hsagent run`, then open `reports/index.html`.

Without any keys: `python -m hsagent run --offline` rebuilds everything from `data/sample/`.

## Design choices worth knowing
- **Sources:** Naver, LIHKG, AAStocks and Daum were tested and dropped (paid per post, robots.txt disallows bots, or no retail comments). Public Telegram channels via our own free actor replaced them ([ACTORS.md](ACTORS.md), ADR-021).
- **Tavily** was considered for news; Exa alone covers dated, per-ticker news with highlights, so a second news API wasn't needed.
- **No paid LLM:** sentiment is a local multilingual model plus a Cantonese/Korean slang lexicon.
- **No look-ahead:** posts count toward day *t* only if posted before that day's close (UTC); a test enforces it.
- All decisions with their reasons: [docs/DECISIONS.md](docs/DECISIONS.md).

## Notes
- Educational only, not investment advice.
- 10 trading days is a tiny sample: results are indicative, not statistically significant.
- KRX: since 2025 the Nextrade ATS trades until 20:00 KST; posts after the 15:30 KRX close may
  react to after-hours prices. Alignment still uses the KRX close (ADR-008).
