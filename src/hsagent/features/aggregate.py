"""Daily per-ticker features (PROJECT_PLAN.md §7.1, §7.5; ADR-017).

Every feature for session t uses only rows assigned to sessions <= t.
The label columns (``target_*``) are the only ones that look at t+1.
"""

import math

import numpy as np
import pandas as pd

from hsagent.schemas import PriceBar

BULL_THRESHOLD = 0.2
MIN_PRIOR_DAYS = 3
LOW_VOLUME = 3
ATR_WINDOW = 14
WEIGHT_MIN, WEIGHT_MAX = 0.1, 20.0

FEATURE_COLUMNS = [
    "mentions", "mention_z", "sent_social", "bull_ratio", "disagreement",
    "news_count", "sent_news", "ret_1d", "ret_5d", "atr_pct",
]


def _log1p(x: float | None) -> float:
    return 0.0 if x is None or (isinstance(x, float) and math.isnan(x)) else math.log1p(max(x, 0))


def post_weight(likes, replies, views, author_reach, n_tickers: int) -> float:
    """Engagement/reach weight, clipped; nulls add 0. Split across the tickers
    a post mentions, so market-wide wraps don't dominate any one ticker."""
    eng = sum(v for v in (likes, replies) if v is not None and not pd.isna(v))
    w = _log1p(eng) + 0.5 * _log1p(views) + _log1p(author_reach)
    w = min(WEIGHT_MAX, max(WEIGHT_MIN, w))
    return w / max(1, n_tickers)


def _wstats(g: pd.DataFrame) -> pd.Series:
    w, s = g["weight"].to_numpy(), g["score"].to_numpy()
    mean = float(np.average(s, weights=w))
    std = float(math.sqrt(np.average((s - mean) ** 2, weights=w)))
    return pd.Series({
        "mentions": len(g), "sent_social": mean,
        "bull_ratio": float((s > BULL_THRESHOLD).mean()), "disagreement": std,
    })


def trailing_z(series: pd.Series, min_prior: int = MIN_PRIOR_DAYS) -> pd.Series:
    """z-score of each value vs. all PRIOR values only (t excluded). NaN until
    min_prior prior values exist or when the prior std is 0."""
    prior = series.shift(1)
    mean = prior.expanding(min_periods=min_prior).mean()
    std = prior.expanding(min_periods=min_prior).std(ddof=0)
    return (series - mean) / std.replace(0, np.nan)


def price_frame(daily: list[PriceBar]) -> pd.DataFrame:
    """Price features + n+1 targets per (exchange, ticker, session_date)."""
    df = pd.DataFrame([b.model_dump() for b in daily if b.interval == "1d"])
    df = df.sort_values(["exchange", "ticker", "session_date"])
    out = []
    for _, g in df.groupby(["exchange", "ticker"], sort=False):
        g = g.copy()
        c = g["close"]
        prev = c.shift(1)
        tr = pd.concat([g["high"] - g["low"], (g["high"] - prev).abs(), (g["low"] - prev).abs()],
                       axis=1).max(axis=1)
        g["ret_1d"] = np.log(c / prev)
        g["ret_5d"] = np.log(c / c.shift(5))
        g["atr_pct"] = tr.rolling(ATR_WINDOW, min_periods=ATR_WINDOW).mean() / c
        g["target_close"] = c.shift(-1)
        g["target_ret"] = np.log(g["target_close"] / c)
        out.append(g)
    cols = ["exchange", "ticker", "session_date", "close", "ret_1d", "ret_5d", "atr_pct",
            "target_close", "target_ret"]
    return pd.concat(out)[cols]


def build_features(
    posts: pd.DataFrame, news: pd.DataFrame, daily: list[PriceBar], window_start=None
) -> pd.DataFrame:
    """One row per (exchange, ticker, session) on the price calendar.

    posts: exchange, ticker, post_id, session_date, score, likes, replies, views,
           author_reach
    news:  exchange, ticker, session_date, score
    Sessions with no posts get mentions=0 and NaN sentiment (never invented).
    """
    grid = price_frame(daily)
    if window_start is not None:
        grid = grid[grid["session_date"] >= window_start]

    keys = ["exchange", "ticker", "session_date"]
    if len(posts):
        p = posts.dropna(subset=["session_date"]).copy()
        n_tickers = p.groupby(["exchange", "post_id"])["ticker"].transform("nunique")
        p["weight"] = [
            post_weight(lk, rp, vw, ar, n)
            for lk, rp, vw, ar, n in zip(p["likes"], p["replies"], p["views"],
                                         p["author_reach"], n_tickers, strict=True)
        ]
        social = p.groupby(keys).apply(_wstats, include_groups=False).reset_index()
        grid = grid.merge(social, on=keys, how="left")
    else:
        for col in ("mentions", "sent_social", "bull_ratio", "disagreement"):
            grid[col] = np.nan
    grid["mentions"] = grid["mentions"].fillna(0).astype(int)

    if len(news):
        nd = news.dropna(subset=["session_date"]).groupby(keys)["score"].agg(
            news_count="count", sent_news="mean").reset_index()
        grid = grid.merge(nd, on=keys, how="left")
    else:
        grid["news_count"], grid["sent_news"] = 0, np.nan
    grid["news_count"] = grid["news_count"].fillna(0).astype(int)

    grid = grid.sort_values(keys).reset_index(drop=True)
    grid["mention_z"] = grid.groupby(["exchange", "ticker"])["mentions"].transform(trailing_z)
    grid["low_volume"] = grid["mentions"] < LOW_VOLUME
    return grid[[*keys, "close", *FEATURE_COLUMNS, "low_volume", "target_close", "target_ret"]]
