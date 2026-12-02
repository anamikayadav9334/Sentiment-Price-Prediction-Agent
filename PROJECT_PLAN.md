# HengSeng / KRX Sentiment → Price (n+1) Agent
### Project plan, architecture, decisions & stack

**Assessment:** CrowdWisdomTrading — AI Agents Developer Intern
**Author:** Anamika Yadav (Luck)
**Deadline:** 5–7 days from receipt. Submit to gilad@crowdwisdomtrading.com
**Status:** Plan v1.2 (P0 updates: ADR-013…019). Implementation happens in VS Code with Claude Code, following `CLAUDE.md`, phase by phase.

**Defaults locked in** (change them in `config/universe.yaml` / §13 if you disagree):
- Tickers: the 5 + 5 in §3.
- No paid LLM. Sentiment uses only the free local multilingual model.
- Sources: LIHKG + AAStocks (HK), Naver + Daum (KR), Telegram as fallback for either.

---

## 0. TL;DR

A Python pipeline that, for **5 tickers on HKEX and 5 on KRX**:

1. Scrapes **10 days of retail social posts** from **2 sources per exchange**, using Apify.
2. Pulls **recent news** for each ticker with **Exa**.
3. Scores every post and article for sentiment. Posts are weighted by engagement and author reach.
4. Aligns everything to **price bars in UTC**, with no look-ahead.
5. Computes **support/resistance, direction and a suggested position** per ticker.
6. Builds a **visual HTML report** per exchange, ranked by mentions and sentiment.
7. **Predicts the n+1 close** and checks itself with **walk-forward validation against a naive baseline**. A live check compares the prediction with the real next close.

Everything runs from one command: `python -m hsagent run --exchange all`.

---

## 1. Requirements in the brief → where each is handled

| # | Requirement in the PDF | How we satisfy it | Module |
|---|---|---|---|
| R1 | Python sentiment pipeline predicting price at n+1 | Daily n+1 close prediction (hourly as a stretch goal) | `model/` |
| R2 | ≥ 2 sentiment sources | 2 social sources per exchange + Exa news = 3 per exchange | `ingest/` |
| R3 | Apify for scraping | All social scraping goes through Apify actors (store actors or our own) | `ingest/apify_*.py` |
| R4 | Exa for news | `exa-py`, `search_and_contents` with a published-date window | `ingest/news_exa.py` |
| R5 | 2 different sources per exchange from the list | HK: LIHKG + AAStocks (fallback: Telegram). KR: Naver 종목토론실 + Daum (fallback: Telegram) | §4 |
| R6 | 5 assets per exchange; ticker, cashtag and keyword search | Ticker universe in `config/universe.yaml`, with search terms per language | §3 |
| R7 | Last 10 days | `lookback_days: 10` in config | `config/` |
| R8 | Timestamp (UTC), text, engagement, follower count | One normalised `Post` schema for every source | `schemas.py` |
| R9 | Align with price bars | Market-close cutoff alignment (§7.2) | `features/align.py` |
| R10 | Per ticker: ticker, name, price, sentiment, direction, position, S/R | `TickerSnapshot` output object | `analysis/` |
| R11 | "Creativity" | Divergence signal, author-reach weighting, hype index, bull/bear quote cards (§8) | `analysis/` |
| R12 | Visual report sorted by mentions/sentiment, per exchange | Static Plotly HTML report | `report/` |
| R13 | Predict n+1 and check the results | Walk-forward backtest + live prediction log + `evaluate` command | `model/` |
| R14 | Reproducible: tokens + actor IDs | `ACTORS.md` + `.env.example`; real keys sent by email only | root |

---

## 2. Architecture

```
                 ┌──────────────────── config/universe.yaml ────────────────────┐
                 │  exchanges → tickers → names, search terms, sources           │
                 └───────────────────────────────┬───────────────────────────────┘
                                                 │
   ┌────────────── INGEST ──────────────┐        │
   │ apify_lihkg   apify_aastocks       │  HK    │
   │ apify_naver   apify_daum           │  KR    ▼
   │ news_exa      prices_yf            │──► data/raw/{date}/*.jsonl   (immutable)
   └────────────────────────────────────┘
                     │ normalise → Post / NewsItem / PriceBar (pydantic)
                     ▼
   ┌────────────── FEATURES ────────────┐
   │ sentiment scoring (multilingual)   │──► data/processed/posts_scored.parquet
   │ UTC → trading-session alignment    │
   │ daily aggregates per ticker        │──► data/processed/features.parquet
   └────────────────────────────────────┘
                     │
        ┌────────────┴─────────────┐
        ▼                          ▼
 ┌──── ANALYSIS ────┐       ┌───── MODEL ──────┐
 │ S/R levels       │       │ naive baseline   │
 │ direction        │       │ ridge / logistic │
 │ position         │       │ walk-forward CV  │
 │ creative signals │       │ live n+1 + log   │
 └────────┬─────────┘       └────────┬─────────┘
          └────────────┬─────────────┘
                       ▼
              ┌──── REPORT ────┐
              │ reports/HK.html │
              │ reports/KR.html │
              │ reports/index.html │
              └────────────────┘
```

Design principles:
- **Raw data is immutable.** Each run writes to a dated folder, so a reviewer can re-run features and the model without re-scraping or spending credits.
- **Every source has one adapter** that returns the same `Post` schema. Adding Telegram later is one file.
- **No look-ahead.** Every feature for day *t* uses only information timestamped before the close of day *t*.

---

## 3. Ticker universe (proposed, editable)

Chosen for **high retail discussion volume**, so the boards have enough posts in 10 days, and for liquid price data.

**HKEX (Hang Seng constituents)**

| Ticker | yfinance | Name | Search terms |
|---|---|---|---|
| 0700 | 0700.HK | Tencent | 騰訊, 700, Tencent |
| 9988 | 9988.HK | Alibaba | 阿里, 阿里巴巴, 9988, BABA |
| 3690 | 3690.HK | Meituan | 美團, 3690 |
| 1810 | 1810.HK | Xiaomi | 小米, 1810 |
| 0005 | 0005.HK | HSBC | 匯豐, 滙豐, 5號仔, HSBC |

**KRX (KOSPI)**

| Ticker | yfinance | Name | Search terms |
|---|---|---|---|
| 005930 | 005930.KS | Samsung Electronics | 삼성전자, 삼전 |
| 000660 | 000660.KS | SK Hynix | SK하이닉스, 하이닉스, 하닉 |
| 035420 | 035420.KS | NAVER | 네이버, NAVER |
| 035720 | 035720.KS | Kakao | 카카오 |
| 005380 | 005380.KS | Hyundai Motor | 현대차, 현대자동차 |

Retail slang (5號仔, 삼전, 하닉) is included on purpose. Retail traders rarely type the official name.

---

## 4. Data sources: decision & fallbacks

| Exchange | Primary | Secondary | Fallback | Why |
|---|---|---|---|---|
| HK | **LIHKG** (finance channel) | **AAStocks** comment boards | Telegram public channels | LIHKG has the most HK retail debate. AAStocks comments are tied directly to a ticker page, so mapping to a ticker is trivial. |
| KR | **Naver 종목토론실** | **Daum Finance** forum | Telegram public channels | Naver has one board per KRX stock, the highest volume, and the ticker is implicit in the URL. |
| Both | **Exa news** | — | — | Required by the brief. Adds an institutional/news signal next to the retail one. |
| Both | **yfinance** prices | — | Naver/AAStocks quote | Free, adjusted daily and hourly bars for `.HK` and `.KS`. |

**What exists on the Apify Store (checked 2 Dec 2026):**
- A community **LIHKG actor** exists (`claude_code_reviewer/lihkg-scraper-en`), pay-per-event, needs no login. It has very few users, and its README warns LIHKG may block datacenter IPs. It must be tested before we rely on it.
- I found **no Store actor for Naver 종목토론실 or Daum stock forums**. There are actors for Naver Finance *prices*, Blog and Café, but not the discussion board. One actor's notes say Naver retired its classic HTML market pages in Sep 2026 and moved to a JSON API (m.stock.naver.com), so old tutorials may be outdated.

**Decision:** where no reliable Store actor exists, we **write our own small Apify actor** (Python, `apify` SDK, deployed to the user's Apify account). This still meets "use Apify", it is reproducible from an actor ID, and it is the clearest "creativity" signal for an *AI agents developer* role.

**Engagement & follower fields:** forums don't have "followers". Map them honestly and document it:

| Field | LIHKG | AAStocks | Naver board | Daum |
|---|---|---|---|---|
| likes | like_count | (if shown) | 공감 | 추천 |
| dislikes | dislike_count | — | 비공감 | 반대 |
| views | view count | — | 조회 | 조회 |
| replies | no_of_reply | — | 댓글 | 댓글 |
| author_reach (≈ followers) | user level / post count | — | not exposed → null | — |

Missing fields stay `null` (never filled with 0), and the weighting handles nulls (§7.1).

---

## 5. Tech stack

All packages are mainstream, open-source and on PyPI. They are installed **only inside a project virtual environment**, with versions pinned in `requirements.txt`. Nothing is installed system-wide, nothing is run as `curl | bash`, and nothing else gets added without asking you first.

| Layer | Choice | Why this and not the alternative |
|---|---|---|
| Language | **Python 3.13** | The brief asks for Python. Already installed; every pinned library ships 3.13 wheels and most now require ≥ 3.11 (ADR-013). |
| Scraping | **apify-client** (+ `apify` SDK for custom actors) | Required by the brief. Proxies, retries and run history come for free. |
| News | **exa-py** | Required. `search_and_contents` with `start_published_date` gives a dated 10-day window and highlights. |
| Prices | **yfinance** | Free, covers `.HK`/`.KS`, daily + 60-min bars. The alternative, paid data APIs, is unnecessary for an assessment. |
| Data | **pandas**, **pyarrow** (parquet) | Standard. Parquet keeps types (UTC datetimes) and is small to commit. |
| Validation | **pydantic v2** | One strict schema for posts from 4 different sites. Bad rows fail loudly. |
| Sentiment | **transformers** + `cardiffnlp/twitter-xlm-roberta-base-sentiment` (CPU), with **sentencepiece** + **protobuf** for the tokenizer (ADR-014) | Multilingual (Chinese, Cantonese text, Korean), trained on social-media text, free, runs locally, so reviewers need no extra API key. |
| Sentiment check (free) | Hand-label ~50 posts per exchange in `data/labels.csv` | Measures how well the local model handles finance slang, at no cost and with no paid LLM. |
| Model | **scikit-learn** (Ridge, LogisticRegression) | With ~10 days × 10 tickers, simple regularised models are the honest choice. Gradient boosting or deep nets would overfit. |
| Charts/report | **plotly** + **jinja2** → static HTML | Interactive charts in one file that opens in any browser, with no server needed. |
| Config | **PyYAML**, **python-dotenv** | Universe in YAML; secrets in `.env` (git-ignored). |
| Reliability | **tenacity** | Retry with backoff on scraper and API calls. |
| Quality | **pytest**, **ruff** | Tests for alignment, no-leakage and S/R maths; ruff for linting. |
| CLI | **typer** | `hsagent ingest / score / model / report / run / evaluate`. |

`torch` comes in as a dependency of transformers (official wheel, ~80 MB on macOS arm64). The sentiment model itself is a ~1.1 GB one-time download. Packaging: `pyproject.toml`, installed with `pip install -e . --no-deps` (ADR-014). Versions are pinned to the newest release ≥ 2 weeks old (ADR-013).

---

## 6. Repository layout

```
hengseng-sentiment-agent/
├── README.md                 # quick start, results, screenshots
├── PROJECT_PLAN.md           # this file
├── docs/DECISIONS.md         # ADR log (decision, options, why)
├── ACTORS.md                 # Apify actor IDs + Exa usage for reproduction
├── .env.example              # APIFY_TOKEN=, EXA_API_KEY=  (no real values)
├── .gitignore                # .env, .venv, data/raw caches, __pycache__
├── requirements.txt          # pinned
├── config/
│   └── universe.yaml
├── actors/                   # our own Apify actors (if needed)
│   ├── naver-board/
│   └── daum-board/
├── src/hsagent/
│   ├── cli.py
│   ├── schemas.py            # Post, NewsItem, PriceBar, TickerSnapshot
│   ├── ingest/               # apify_lihkg, apify_aastocks, apify_naver, apify_daum, news_exa, prices
│   ├── features/             # sentiment.py, align.py, aggregate.py
│   ├── analysis/             # levels.py, direction.py, position.py, signals.py
│   ├── model/                # baseline.py, train.py, walkforward.py, live.py
│   └── report/               # build.py, templates/
├── data/
│   ├── sample/               # small committed sample so reviewers can run offline
│   └── processed/
├── reports/                  # generated HTML (committed for review)
└── tests/
```

---

## 7. Method details

### 7.1 Sentiment scoring
- Each post gets **p(neg), p(neu), p(pos)**, and `score = p(pos) − p(neg)` ∈ [−1, 1].
- **Post weight** = `log1p(likes + replies) + 0.5·log1p(views) + log1p(author_reach)`, clipped. Null fields add 0. This stops one viral post dominating while still counting reach.
- **Daily ticker sentiment** = weighted mean of post scores, plus:
  - `mentions` (count), `mention_z` (vs. the ticker's own **prior** days only, trailing; ADR-017)
  - `bull_ratio` = share of posts with score > 0.2
  - `disagreement` = weighted std of scores
- **News sentiment** (Exa) is scored the same way on title + highlights and kept as a **separate feature**, not mixed into social.

### 7.2 Time alignment (the most important correctness detail)
- All timestamps are converted to **UTC** at ingest.
- Market close: HKEX 16:00 HKT (08:00 UTC); KRX 15:30 KST (06:30 UTC).
- A post belongs to trading day *t* if it was posted **after close t−1 and before close t**. Weekend and holiday posts roll forward to the next session (trading calendar taken from the price data itself).
- The target for day *t* is the **close of day t+1**. Features for *t* never see anything after close *t*.
- A unit test enforces this: shuffling post timestamps after the cutoff must not change features.

### 7.3 Support & resistance
Computed from ~60 trading days of daily bars, a longer window than sentiment because levels need history:
1. **Classic floor pivots** (P, S1/S2, R1/R2) from the last session.
2. **Swing highs/lows** (fractal, window = 5), clustered with a 1×ATR tolerance → the nearest level above = resistance, the nearest below = support.
3. Report the nearest S and R plus **distance in ATRs**.

### 7.4 Direction & position
- **Direction:** `Bullish / Bearish / Neutral` from a composite of social sentiment (z-scored), news sentiment, and 5-day price momentum.
- **Position** (rule-based, transparent):
  - Long if the composite > +0.5σ and price is not within 0.5 ATR of resistance. Stop = support − 0.5 ATR; target = resistance.
  - Short if the composite < −0.5σ and price is not within 0.5 ATR of support. Shown as "Short / avoid", because short selling is limited to designated stocks in HK and is hard for retail traders to do in either market.
  - Otherwise **Flat**.
- Shown with a clear "educational, not investment advice" note.

### 7.5 Prediction & validation
- **Target:** next-day log return → converted back to an n+1 price.
- **Features:** social sentiment, mention_z, bull_ratio, disagreement, news sentiment, 1d/5d returns, ATR%.
- **Models:**
  1. **Naive baseline**: tomorrow = today (return 0). Every model must beat this.
  2. **Momentum baseline**: uses only price features (to see whether sentiment adds anything).
  3. **Sentiment model**: Ridge regression (price) + Logistic regression (direction), **pooled across the 5 tickers per exchange** with ticker fixed effects. Pooling turns ~10 rows per ticker into ~50 per exchange.
- **Validation:** **expanding-window walk-forward**: train on days 1..k, predict k+1, step forward. No random splits, ever.
- **Metrics:** MAE and RMSE on price, **directional accuracy**, **improvement over naive**, plus a simple long/flat P&L of the signal.
- **Live check:** `hsagent run` saves today's n+1 predictions to `predictions_log.csv`. `hsagent evaluate` (run after the next close) fills in the actual price and the error. **We will run it on at least 2–3 real days before submitting**, so the README shows real out-of-sample results.
- **Honesty statement in the README:** 10 days is a tiny sample, so the results are indicative rather than statistically significant, and we show the numbers either way.

---

## 8. "Creativity" extras (per the brief's invitation)

1. **Retail vs. News divergence flag**: retail euphoric while news is negative (or the reverse). These are the most interesting tickers for a trader.
2. **Hype index**: mention_z × |sentiment|. Flags unusual attention spikes.
3. **Quote cards**: the most-engaged bullish and bearish post per ticker (original language, with score and engagement; no machine translation per ADR-015) so the report reads like a desk note.
4. **Sentiment-vs-price overlay chart** per ticker with S/R lines.
5. **Source agreement**: whether the two social sources agree on direction (a confidence signal).

---

## 9. Report (visual deliverable)

`reports/index.html` → tabs for **HKEX** and **KRX**:
- Ranked table: ticker, name, price, mentions, sentiment, direction, position, S, R, n+1 prediction, divergence flag.
- Bar chart: mentions per ticker, coloured by sentiment.
- Scatter: sentiment (x) vs. mentions (y), bubble size = engagement.
- Per-ticker panel: price + S/R + daily sentiment line + quote cards.
- Model panel: walk-forward metrics vs. the baselines, plus the live prediction log.

Static HTML: no server, opens offline, screenshots go into the README.

---

## 10. Security, safety & cost

- **Secrets:** only in `.env` (git-ignored). `.env.example` holds placeholders. A pre-commit check greps for key patterns before every commit.
- **Tokens for the reviewer:** create a **separate Apify token and Exa key with a spending cap** just for this submission, send them **by email only** (never in the repo), and revoke them after review.
- **Installs:** only the pinned PyPI packages listed in §5, inside `.venv`. No system packages, no unknown scripts, no browser extensions.
- **Scraping ethics:** public pages only, no logins, polite rate limits, no personal data beyond what the brief requires. Author IDs are hashed in the committed sample data.
- **Cost:** cap each actor run (`maxItems`, `maxCharges`) and cache raw data, so re-runs cost nothing. Check your Apify plan's free monthly credit before the first full run.

---

## 11. Work phases & commits (each phase = approval gate)

I'll stop after each phase, show what changed, and wait for your "go" before the next one.

| Phase | Day | Deliverable | Commit message |
|---|---|---|---|
| P0 | 1 | Repo scaffold, README stub, this plan, DECISIONS.md, `.gitignore`, `.env.example`, config | `chore: scaffold project, plan and decision log` |
| P1 | 1–2 | Prices (yfinance) + Exa news ingestion + schemas + tests + minimal baseline predictions_log (ADR-018) | `feat(ingest): prices and Exa news` |
| P2 | 2–3 | Apify: test LIHKG/AAStocks actors; build custom Naver/Daum actors if needed; ACTORS.md | `feat(ingest): Apify social scrapers for HK and KR` |
| P3 | 3–4 | Sentiment scoring + UTC alignment + daily features + leakage test | `feat(features): multilingual sentiment and alignment` |
| P4 | 4 | S/R, direction, position, creative signals | `feat(analysis): levels, direction, position, signals` |
| P5 | 5 | Baselines + walk-forward + live prediction log | `feat(model): walk-forward n+1 prediction` |
| P6 | 5–6 | HTML report | `feat(report): visual per-exchange report` |
| P7 | 6–7 | 2–3 days of live evaluation, README results, final polish, submission email draft | `docs: results and submission` |

---

## 12. Risks & mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| LIHKG blocks datacenter IPs | HK source 1 fails | Apify residential proxy, or switch to Telegram (allowed in the list) |
| Naver page structure changed (2026 JSON API move) | KR scraper breaks | Custom actor targets the current mobile JSON endpoints; test on day 2 |
| Low post volume for some tickers | Noisy sentiment | Tickers chosen for volume; flag low-volume days in the report |
| Cantonese/Korean slang hurts model accuracy | Mis-scored sentiment | Slang-aware search terms; small hand-labelled check set; slang lexicon boost (e.g. 上車/떡상 = bullish, 割韭菜/떡락 = bearish) |
| Tiny sample → overfitting | Misleading accuracy | Pooled panel, regularisation, naive baseline, honest reporting |
| Apify credit runs out | Pipeline stops | Caps per run + cached raw data |
| Holidays / half-days | Misaligned bars | Trading calendar derived from actual price bars |

---

## 13. Decisions taken (were open questions)

| Question | Decision | How to change |
|---|---|---|
| Where is code written & committed? | In your own repo, from VS Code with Claude Code, one commit per phase | — |
| Tickers | The 5 + 5 in §3 | Edit `config/universe.yaml` |
| Sources | LIHKG + AAStocks (HK), Naver + Daum (KR), Telegram fallback | Edit `sources:` in the config |
| Paid LLM | **Not used, by choice.** The project stays free: local model only; Apify and Exa run within their free tiers | — |
| Keys | You paste them into `.env` yourself. Claude Code never needs to print them | — |

## 13b. Before you open VS Code: setup checklist (do these yourself)

- [ ] Create an empty **GitHub repo** (e.g. `hengseng-sentiment-agent`), clone it, and open the folder in VS Code.
- [ ] Copy `PROJECT_PLAN.md`, `CLAUDE.md` and `docs/DECISIONS.md` into the repo root (DECISIONS into `docs/`).
- [ ] Install **Python 3.11** if missing (`python --version`).
- [ ] Create an **Apify** account → Settings → API & Integrations → copy the token. Check your free monthly credit.
- [ ] Create an **Exa** account → dashboard → API key.
- [ ] Keep both keys handy. Claude Code will create `.env.example`; you create `.env` and paste the keys yourself.
- [ ] Start Claude Code in the repo and say: *"Read CLAUDE.md and PROJECT_PLAN.md, then do Phase P0 only."*

## 13c. Things the brief mentions that are easy to miss

- **Cashtag search:** include `$0700`, `$9988`, `#삼성전자`-style tokens in search terms for Telegram and any source that supports them.
- **Tavily:** the submission line says "apify/tavily/exa". Tavily isn't required (Exa covers news). Mention in the README that it was considered and why Exa alone was enough.
- **Holidays in the 10-day window:** HKEX and KRX close around 25 Dec, and KRX also closes on 31 Dec. Take the calendar from the price bars, never hard-code it.
- **Reproducibility:** the reviewer must be able to run the pipeline with *their* keys, or with **none** using `data/sample/`. Add a `--offline` flag.
- **Data timestamp in the report:** show "data as of <UTC time>" at the top of every report.

---

## 14. Submission checklist

- [ ] Public GitHub repo link
- [ ] README with quick start, architecture, results, screenshots
- [ ] `ACTORS.md` with every Apify actor ID + input JSON
- [ ] Capped Apify token + Exa key **in the email body only**
- [ ] Generated `reports/index.html` committed
- [ ] Walk-forward metrics + ≥ 2 days of live n+1 checks
- [ ] Email to gilad@crowdwisdomtrading.com
