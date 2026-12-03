"""Recent news per ticker from Exa (10-day window, highlights)."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from tenacity import retry, stop_after_attempt, wait_exponential

from hsagent.config import ROOT, ExchangeCode, TickerCfg, Universe
from hsagent.ingest.cache import raw_path, read_jsonl, write_jsonl
from hsagent.schemas import NewsItem

NUM_RESULTS = 10


class MissingKeyError(RuntimeError):
    """A required API key is not set in the environment / .env."""


def make_client() -> Any:
    """Create an Exa client from EXA_API_KEY (loaded from .env, never printed)."""
    from exa_py import Exa

    load_dotenv(ROOT / ".env")
    key = os.environ.get("EXA_API_KEY", "").strip()
    if not key:
        raise MissingKeyError("EXA_API_KEY is not set. Add it to .env (see .env.example).")
    return Exa(api_key=key)


def build_query(t: TickerCfg) -> str:
    """News search query for a ticker."""
    return f"{t.name} ({t.code}) stock news"


@retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=8), reraise=True)
def search(client: Any, query: str, start: datetime, end: datetime) -> list[Any]:
    """One Exa news search with highlights, limited to [start, end]."""
    resp = client.search(
        query,
        num_results=NUM_RESULTS,
        category="news",
        start_published_date=start.isoformat(),
        end_published_date=end.isoformat(),
        contents={"highlights": {"num_sentences": 3}},
    )
    return list(resp.results)


def parse_published(raw: str | None) -> datetime | None:
    """Parse Exa's published_date; naive values are treated as UTC."""
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def to_news(result: Any, *, exchange: ExchangeCode, ticker: str, fetched: datetime) -> NewsItem:
    """Map one Exa result to a NewsItem."""
    return NewsItem(
        exchange=exchange,
        ticker=ticker,
        url=result.url,
        title=getattr(result, "title", None) or None,
        published_utc=parse_published(getattr(result, "published_date", None)),
        author=getattr(result, "author", None) or None,
        highlights=list(getattr(result, "highlights", None) or []),
        fetched_utc=fetched,
    )


def fetch_exchange_news(
    universe: Universe,
    exchange: ExchangeCode,
    *,
    data_dir: Path,
    now_utc: datetime,
    refresh: bool = False,
    client: Any = None,
) -> tuple[list[NewsItem], list[str]]:
    """News for every ticker of one exchange, using the dated cache.

    Returns (items, failed_tickers). Items published after now are dropped.
    """
    path = raw_path(data_dir, now_utc.date(), f"news_exa_{exchange}")
    if path.exists() and not refresh:
        return read_jsonl(path, NewsItem), []

    client = client or make_client()
    start = now_utc - timedelta(days=universe.lookback_days)
    items: list[NewsItem] = []
    failed: list[str] = []
    for t in universe.exchanges[exchange].tickers:
        try:
            results = search(client, build_query(t), start, now_utc)
        except Exception as e:  # report and continue with the other tickers
            failed.append(f"{t.code} ({type(e).__name__})")
            continue
        seen: set[str] = set()
        for r in results:
            item = to_news(r, exchange=exchange, ticker=t.code, fetched=now_utc)
            if item.url in seen:
                continue
            if item.published_utc and item.published_utc > now_utc:
                continue
            seen.add(item.url)
            items.append(item)
    if items:
        write_jsonl(path, items)
    return items, failed
