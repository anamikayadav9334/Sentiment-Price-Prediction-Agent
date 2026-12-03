# Decision log (ADRs)

Each entry: **context → options → decision → why → consequences.** New decisions are appended, never rewritten.

---

## ADR-001: Interpret the brief as two exchanges (HKEX + KRX)
- **Context:** The title says "HengSeng", but the source list includes Korean platforms, and the brief repeats "per each exchange".
- **Options:** (a) HK only; (b) HK + KR.
- **Decision:** (b), with 5 tickers per exchange.
- **Why:** The brief explicitly says "5 different assets in each exchange" and "2 different sources … per each exchange". Doing only HK risks missing half the task. Doing both costs little extra, because the pipeline is source-agnostic.
- **Consequences:** Two languages (Traditional Chinese/Cantonese, Korean) → need a multilingual sentiment model (ADR-005).

## ADR-002: Ticker universe
- **Decision:** HK: Tencent, Alibaba, Meituan, Xiaomi, HSBC. KR: Samsung Electronics, SK Hynix, NAVER, Kakao, Hyundai Motor.
- **Why:** These have the highest retail chatter and liquid, clean price data. Low-chatter stocks would give empty 10-day windows.
- **Consequences:** Results are biased toward large caps. Stated in the README.

## ADR-003: Social sources
- **Options (HK):** LIHKG, Telegram, Futu/Moomoo, AAStocks/ETNet. **(KR):** Naver, Daum, Kakao/Telegram, Blind.
- **Decision:** HK = LIHKG + AAStocks; KR = Naver 종목토론실 + Daum. Telegram is the fallback for both.
- **Why rejected:** Futu/Moomoo is mostly behind a login (ToS and fragility). KakaoTalk open chats are closed groups (privacy). Blind is login-only and is about employees rather than stocks.
- **Why chosen:** Public, no login, and ticker-specific boards, so mapping posts to tickers is reliable.
- **Consequences:** No "follower" field on forums. We map user level/post count to `author_reach` and keep nulls honest.

## ADR-004: Custom Apify actors where the Store has none
- **Context:** On 2 Dec 2026 a community LIHKG actor existed (low usage; it warns about IP blocks). No Store actor was found for the Naver or Daum stock boards.
- **Decision:** Use Store actors where they work. Otherwise write small Python Apify actors in `actors/` and deploy them to our account.
- **Why:** This still uses Apify as the brief requires, is reproducible by actor ID, and shows agent/scraper engineering skill.
- **Consequences:** More work in P2. A test run happens on day 2 to find failures early.

## ADR-005: Sentiment model is local multilingual XLM-R, no paid LLM
- **Options:** (a) paid LLM zero-shot; (b) FinBERT (English only); (c) KR-FinBERT + a separate Chinese model; (d) `cardiffnlp/twitter-xlm-roberta-base-sentiment`.
- **Decision:** (d) plus a small slang lexicon adjustment, checked against ~50 hand-labelled posts per exchange.
- **Why:** Free (the owner wants the project to stay free), runs on CPU, one model for both languages, trained on social text, and reviewers need no extra key.
- **Consequences:** Weaker on finance slang than an LLM. Mitigated by the lexicon and measured by the label set.

## ADR-006: News via Exa (not Tavily)
- **Decision:** Exa `search_and_contents` with `start_published_date` = run date − 10 days and highlights on.
- **Why:** Required by the brief. Date filtering + highlights fit the job. Tavily would only duplicate it.

## ADR-007: Prices via yfinance
- **Why:** Free; `.HK`/`.KS` daily and 60-minute bars; enough for n+1 and S/R. A paid feed isn't justified for an assessment.
- **Risk:** Unofficial API. Fallback = quote pages, documented if used.

## ADR-008: Alignment at the market close in UTC
- **Decision:** A post belongs to trading day t if it falls in (close t−1, close t]. The target is close t+1.
- **Why:** This prevents look-ahead, the most common way sentiment backtests overstate results.
- **Consequences:** Weekend posts roll into Monday. Enforced by a test.

## ADR-009: Model = simple, pooled, walk-forward
- **Options:** LSTM/transformer; gradient boosting; regularised linear.
- **Decision:** Ridge (price) + Logistic (direction), pooled per exchange with ticker effects, expanding walk-forward, judged against naive and momentum baselines.
- **Why:** About 50 rows per exchange; complex models would overfit and look better than they are.
- **Consequences:** Modest accuracy, honestly reported, plus live n+1 checks on real days.

## ADR-010: Rule-based position and S/R
- **Decision:** Pivots + clustered swing levels (ATR tolerance). Position = threshold rules with stop/target at S/R.
- **Why:** Transparent and explainable to a trading reviewer; no hidden fitting.

## ADR-011: Static HTML report
- **Options:** Streamlit/Dash app vs static Plotly HTML.
- **Decision:** Static HTML (Plotly + Jinja2), committed to `reports/`.
- **Why:** Opens anywhere with no server or setup, and a reviewer can see it straight from the repo.

## ADR-012: Secrets & cost policy
- **Decision:** Keys live only in `.env`. Capped, dedicated keys are emailed to the reviewer and revoked afterwards. Every Apify run is capped and cached.
- **Why:** The brief asks for tokens, and this is the safe way to provide them.

## ADR-013: Python 3.13 and the version-pinning policy
- **Context:** The plan said Python 3.11. The machine has 3.13.1, and as of 2 Dec 2026 most pinned libraries (pandas 3, transformers 5, typer, apify-client) require Python ≥ 3.11.
- **Options:** (a) install 3.11; (b) use 3.13.
- **Decision:** (b) Python 3.13. Pin each package to its newest release that is at least 2 weeks old.
- **Why:** 3.13 is already installed, and every package has macOS arm64 wheels for it. Same-day releases are where most breakage happens.
- **Consequences:** pandas 3.x, transformers 5.x and plotly 7.x are new major versions, so their APIs get checked in the phase that first uses them.

## ADR-014: Add sentencepiece + protobuf; pyproject.toml with an editable install
- **Context:** The XLM-R tokenizer needs `sentencepiece` (and usually `protobuf`). The src layout cannot be imported as `python -m hsagent` without being installed.
- **Decision:** Add `sentencepiece` and `protobuf` to requirements.txt. Add `pyproject.toml` (setuptools backend) and install with `pip install -e . --no-deps`.
- **Why:** The sentiment model fails without them. The editable install is the standard way to run a src-layout package.
- **Consequences:** Two packages beyond the original §5 list, approved by the owner on 3 Dec 2026. setuptools is fetched only into pip's isolated build environment.

## ADR-015: No machine translation on quote cards
- **Context:** §8.3 promised a "short machine translation", but nothing in the stack translates, and a paid LLM is ruled out.
- **Options:** (a) original text only; (b) a local translation model (300 MB–1 GB); (c) Exa highlights (news only).
- **Decision:** (a) Show the original text with its sentiment score and engagement.
- **Why:** This avoids another large model download and keeps the scope tight for the deadline.
- **Consequences:** Reviewers who don't read Chinese or Korean get the score but not the meaning. A local model can be added later if time allows.

## ADR-016: 10-day report window, longer training history
- **Context:** 10 calendar days ≈ 7–8 trading days ≈ 40 rows per exchange, which leaves about 20 walk-forward predictions.
- **Decision:** The report and the "last 10 days" view stay at 10 days. For training, try to scrape about 30–60 days if the boards keep that history and the Apify cost stays within the caps. The final value is set in P2 (`history_days` in the config).
- **Why:** More rows make walk-forward results less noisy while still meeting the brief.
- **Consequences:** Higher scrape cost, still capped and cached. If the history isn't available, we stay at 10 days and say so.

## ADR-017: mention_z uses only past days
- **Context:** §7.1 defined mention_z against the ticker's 10-day mean. That mean would include days after t, which is look-ahead.
- **Decision:** mention_z(t) = (mentions_t − mean of the prior days) / std of the prior days, using a trailing window that excludes t. It is null until 3 prior days exist.
- **Why:** Same rule as ADR-008: nothing after close t.
- **Consequences:** The first days have a null mention_z. The leakage test covers it.

## ADR-018: Early live prediction logger
- **Context:** The deadline is around 7–9 Dec, and §7.5 needs 2–3 real days of n+1 checks. P5 would come too late for that.
- **Decision:** At the end of P1, add a minimal `predict → predictions_log.csv` step using the naive and momentum baselines (price-only). P5 adds the sentiment model to the same log.
- **Why:** Live days start counting from about 4 Dec.
- **Consequences:** The log has a `model` column so baselines and the sentiment model can be compared on the same days.

## ADR-019: Tighter key-leak check
- **Decision:** The pre-commit grep matches only real-looking values: `apify_api_[A-Za-z0-9]{10,}|(EXA_API_KEY|APIFY_TOKEN)\s*=\s*['"]?[A-Za-z0-9_-]{16,}`.
- **Why:** The old pattern flagged harmless code like `APIFY_TOKEN = os.environ[...]`.

## ADR-020: Exa `search()` instead of `search_and_contents()`; log location
- **Context:** In exa-py 2.28, `search_and_contents` is deprecated, and `highlights_per_url` is ignored by the API.
- **Decision:** Use `search(..., category="news", contents={"highlights": {"num_sentences": 3}})`. Exa now returns 1 highlight per article. The live prediction log lives at `data/predictions_log.csv` and is committed so live results are visible in the repo.
- **Why:** Avoids a deprecated call that may be removed. Committing the log makes the live n+1 check auditable.
- **Consequences:** News sentiment in P3 scores title + 1 highlight per article.


## ADR-021: Free and permitted sources only → Telegram public channels (replaces ADR-003/004)
- **Context:** The owner asked for free and safe tools only. P2 tests (3 Dec 2026): the Naver Store actor works but costs $0.0025/post (10 days for busy stocks ≈ $50+ against a $5/month free plan), and Naver's robots.txt disallows all bots. The LIHKG Store actor is paid and uses API paths LIHKG's robots.txt disallows. AAStocks has no retail comments. Daum has no actor. Apify's free generic scrapers need full account access.
- **Options:** (a) paid Store actors with tight caps; (b) custom Naver/Daum actors (free, but against Naver's robots.txt); (c) Telegram public channel previews via our own actor.
- **Decision:** (c). Our own actor `telegram-public-scraper` reads only `t.me/s/<channel>` public preview pages, politely (1.5 s between requests, page caps). Per exchange: Telegram channels (social) + Exa news = 2 sentiment sources, which meets the brief's "≥ 2 sources".
- **Why:** Free (≈ $0.004 per exchange run), public pages meant for viewing without login, still uses Apify as the brief requires, and gives a full 10-day history with views and subscriber counts.
- **Consequences:** Telegram stock channels are retail-facing commentary and fast news, not forum chatter, so "retail sentiment" is weaker than Naver/LIHKG would be. HK volume is lower than KR. Likes/replies are null; engagement uses views and subscribers. Channels are listed in `config/universe.yaml` and can be changed there. The report must say this plainly. Repeated broadcasts (same text ≥ 3 times) are dropped as adverts. Market-wrap posts that name many tickers count for each one; P3 should down-weight them. Kakao gets very few mentions (2 in the first run), so it will be flagged as low-volume.
\n

## ADR-022: P3 scoring, weighting and alignment details
- **Sentiment:** local `cardiffnlp/twitter-xlm-roberta-base-sentiment`, first 1,000 characters, max 256 tokens. `score = p(pos) − p(neg)`, then a slang-lexicon nudge of ±0.15 per net hit (capped at ±2 hits) and clipped to [−1, 1]. Scores are cached by text hash in `data/processed/sentiment_cache.parquet`.
- **Weight cap 20, not 10:** with `log1p` scaling, real Telegram posts weigh 6–17 (views up to ~15K, channels up to 129K subscribers). A cap of 10 would flatten almost every post to the same weight.
- **Market-wide posts:** a post's weight is divided by the number of tickers it mentions, so one market wrap doesn't count fully for every stock.
- **Alignment:** posts at or after the last known close get no session (they belong to a day that hasn't closed). The feature grid starts at the first session whose full post window is covered by the scrape, so uncovered days aren't read as "0 mentions".
- **News** is scored the same way on title + highlight and kept as a separate feature (`sent_news`).
- **Ticker exclusions:** `exclude:` phrases in the config remove known false positives before matching (e.g. 阿里· for people named Ali). Posts are always re-mapped from the cached raw actor output, so config changes apply without re-scraping.
- **Known limitation:** the first scrape used 3 pages per term, which oversampled recent days and inflates `mention_z` on 3 Dec for HK. Later runs use 5 pages, and daily runs capture each day fully.

## ADR-023: P4 levels, direction and position details
- **Clustering:** swing levels are grouped within 1 × ATR of the cluster's *first* level, not its nearest neighbour. Chaining merged 19 Kakao swings into one level spanning far more than 1 ATR.
- **Direction composite:** mean of the components that exist: `social_z` and `news_z` (today vs. the ticker's own prior days, needing ≥ 3 prior values) and `mom_z = ret_5d / (ATR% × √5)`. Clipped to ±3. Missing components are skipped and `n_components` is reported.
- **Minimum reward/risk 1.0:** a Long or Short/avoid whose target is closer than its stop becomes Flat, with the reason shown. Not in the original §7.4; added after Xiaomi produced a 0.42 reward/risk short.
- **Divergence** compares 10-day mention-weighted social sentiment with 10-day news sentiment, which is more stable than a single day. **Hype index** = today's `mention_z × |sentiment|`, flagged at ≥ 2.
- **Source agreement → channel agreement:** with one social source (ADR-021), §8.5 is measured as the share of Telegram channels (≥ 2 posts) whose sentiment sign matches the overall weighted sign.
- **Output:** `data/processed/snapshot.json`, per exchange ranked by 10-day mentions, then sentiment, with a per-day series for the P6 charts.

## ADR-024: P5 models, validation and metrics
- **Models:** `naive` (return 0), `momentum5` (mean of the last 5 daily log returns), `ridge_price` (price features only), `ridge_sent` (price + sentiment), `logit_sent` (direction only). Ridge and logit are pooled per exchange with ticker dummies, standardised on training rows only, and strongly regularised (Ridge α = 10, logistic C = 0.5). Missing sentiment = 0 plus a `has_social` flag.
- **Two walk-forward runs:** (A) the sentiment window (all models, first 3 sessions as training); (B) 90 days of prices (price-only models, first 20 sessions as training), for a longer and less noisy check of the baselines.
- **Errors in return terms:** MAE/RMSE are on the next-day log return (≈ % price error), not raw price, because HKD and KRW prices can't be pooled. `mae_vs_naive_pct` > 0 means better than naive. `pnl_long_flat_pct` is the summed next-day log return of all long calls (pooled across tickers, no costs).
- **No tuning on the test days:** with 3 test sessions in (A), choosing α or features from those results would be data snooping. Settings are fixed in advance.
- **Live log:** `predict` adds `ridge_price` and `ridge_sent` when features are up to date with the latest price bar. `logit_sent` is evaluated in walk-forward only. `evaluate` fills `target_date`/`actual_close` from price bars once the next session closes. `run` chains ingest → score → analyze → predict → evaluate.
- **First results (3 Dec 2026):** naive has the lowest error in every run; `ridge_sent` is worst in (A) (~2× naive's MAE), driven by 15–25 training rows and inflated `mention_z` on 3 Dec (ADR-022). Over 90 days, price-only directional accuracy is 45–53%, about a coin flip. Reported as is.

## ADR-025: Report layout and offline sample
- **One page, two tabs:** `reports/index.html` has HKEX and KRX tabs (§9). Charts are Plotly divs sharing one local `reports/plotly.min.js`, so the page opens offline without a server and stays small (~200 KB + 4.8 MB JS once).
- **No dual axes:** the per-ticker panel is two stacked charts sharing the date axis (price + S/R on top, daily sentiment below). The chart shows 30 sessions; S/R are still computed from 60.
- **Colour:** sentiment uses a diverging red → grey → blue scale (±0.4). Price uses the neutral ink so blue only ever means positive sentiment. Positions and directions are badges with text labels, never colour alone. Light and dark modes follow the OS.
- **Offline sample:** `data/sample/` holds the 3 Dec 2026 raw run, the sentiment cache and the prediction log (2.8 MB). `python -m hsagent run --offline` rebuilds features, snapshot, walk-forward and the report into `reports/sample/` with no API keys and without loading the 1.1 GB model, because every text is already in the cache. `reports/sample/` is git-ignored.

## ADR-026: Free deployment on GitHub Pages with a daily GitHub Actions run
- **Context:** The owner asked for a deployed UI that costs nothing.
- **Options:** (a) polish the static report + GitHub Pages; (b) Streamlit dashboard + Streamlit Cloud (new package, needs a server); (c) Claude artifact (a snapshot, no updates).
- **Decision:** (a). Report polish: summary tiles, a "past reports" selector (each run is archived in `reports/archive/<date>/`), right/wrong marks in the live log, phone layout fixes. `.github/workflows/daily.yml` runs `hsagent run` at 09:30 UTC Mon–Fri, commits the data and report, and deploys `reports/` to Pages. `pages.yml` redeploys on manual report pushes.
- **Why:** Free for public repos, no new runtime packages, and it also automates the daily live check P7 needs.
- **Consequences:** The keys live as GitHub Actions secrets (added by the owner). CI installs the CPU-only torch wheel and caches the model. Raw scrapes are not committed, so each CI run re-scrapes the 10-day window (≈ $0.01–0.02 Apify). Local runs and CI both commit data, so `git pull` before working locally. Yahoo may rate-limit GitHub runner IPs; a failed price fetch is reported, never invented.

## ADR-027: No keys in the submission
- **Context:** The plan (§14) said to put a capped Apify token and an Exa key in the submission email.
- **Decision:** No keys are sent. Reviewers use their own free Apify and Exa keys (README "Using your own keys") or the keyless `run --offline`. If a reviewer asks, the owner can issue a short-lived capped key and revoke it afterwards.
- **Why:** The owner's choice. It removes the risk of a leaked or over-used key, and the offline sample plus the live GitHub Pages report already let a reviewer see results without keys.

