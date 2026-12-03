"""Score, align and aggregate everything in data/raw/ into features.parquet."""

from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from hsagent.config import ExchangeCode, Universe
from hsagent.features.aggregate import build_features
from hsagent.features.align import assign_session, session_calendar
from hsagent.features.sentiment import Scorer, model_scorer, score_texts
from hsagent.ingest.cache import read_jsonl
from hsagent.schemas import NewsItem, Post, PriceBar


def _run_dirs(data_dir: Path) -> list[Path]:
    root = data_dir / "raw"
    return sorted(p for p in root.iterdir() if p.is_dir()) if root.exists() else []


def load_posts(data_dir: Path, exchange: ExchangeCode) -> list[Post]:
    """Posts from every cached run, latest copy per (source, post_id, ticker)."""
    best: dict[tuple[str, str, str], Post] = {}
    for d in _run_dirs(data_dir):
        for f in d.glob(f"posts_*_{exchange}.jsonl"):
            for p in read_jsonl(f, Post):
                k = (p.source, p.post_id, p.ticker)
                if k not in best or p.fetched_utc > best[k].fetched_utc:
                    best[k] = p
    return list(best.values())


def load_news(data_dir: Path, exchange: ExchangeCode) -> list[NewsItem]:
    """News from every cached run, one per (url, ticker)."""
    best: dict[tuple[str, str], NewsItem] = {}
    for d in _run_dirs(data_dir):
        f = d / f"news_exa_{exchange}.jsonl"
        if f.exists():
            for n in read_jsonl(f, NewsItem):
                best.setdefault((n.url, n.ticker), n)
    return list(best.values())


def load_daily(data_dir: Path, exchange: ExchangeCode) -> list[PriceBar]:
    """Daily bars from the most recent run that has them."""
    for d in reversed(_run_dirs(data_dir)):
        f = d / f"prices_1d_{exchange}.jsonl"
        if f.exists():
            return read_jsonl(f, PriceBar)
    return []


def first_full_session(calendar, coverage_start) -> date | None:
    """First session whose whole post window (from the previous close) is covered."""
    for (_, prev_close), (day, _) in zip(calendar, calendar[1:], strict=False):
        if prev_close >= coverage_start:
            return day
    return None


def news_text(n: NewsItem) -> str:
    return " ".join([n.title or "", *n.highlights]).strip()


def build_exchange(
    universe: Universe, exchange: ExchangeCode, data_dir: Path, scorer: Scorer = model_scorer
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(scored posts, daily features) for one exchange."""
    daily = load_daily(data_dir, exchange)
    if not daily:
        raise RuntimeError(f"no daily prices cached for {exchange}; run `ingest` first")
    cal = session_calendar(daily)
    cache = data_dir / "processed" / "sentiment_cache.parquet"

    posts = load_posts(data_dir, exchange)
    pdf = pd.DataFrame([p.model_dump() for p in posts])
    if len(pdf):
        sc = score_texts(pdf["text"].tolist(), cache, scorer)
        pdf = pd.concat([pdf.reset_index(drop=True), sc.drop(columns="key")], axis=1)
        pdf["session_date"] = [assign_session(t, cal) for t in pdf["created_utc"]]
        coverage = min(pdf["fetched_utc"]) - timedelta(days=universe.lookback_days)
    else:
        coverage = None

    news = [n for n in load_news(data_dir, exchange) if n.published_utc is not None]
    ndf = pd.DataFrame([n.model_dump() for n in news])
    if len(ndf):
        sc = score_texts([news_text(n) for n in news], cache, scorer)
        ndf = pd.concat([ndf.reset_index(drop=True), sc.drop(columns="key")], axis=1)
        ndf["session_date"] = [assign_session(t, cal) for t in ndf["published_utc"]]

    start = first_full_session(cal, coverage) if coverage is not None else None
    feats = build_features(pdf, ndf, daily, window_start=start)
    return pdf, feats


def build_all(
    universe: Universe, exchanges: list[ExchangeCode], data_dir: Path,
    scorer: Scorer = model_scorer,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build and save posts_scored.parquet and features.parquet."""
    posts, feats = zip(*(build_exchange(universe, ex, data_dir, scorer) for ex in exchanges),
                       strict=True)
    posts_df = pd.concat([p for p in posts if len(p)], ignore_index=True)
    feats_df = pd.concat(feats, ignore_index=True)
    out = data_dir / "processed"
    out.mkdir(parents=True, exist_ok=True)
    posts_df.to_parquet(out / "posts_scored.parquet", index=False)
    feats_df.to_parquet(out / "features.parquet", index=False)
    return posts_df, feats_df
