"""Daily and hourly price bars from yfinance, normalised to UTC PriceBar rows."""

import math
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf
from tenacity import retry, stop_after_attempt, wait_exponential

from hsagent.config import ExchangeCfg, ExchangeCode, Universe
from hsagent.ingest.cache import raw_path, read_jsonl, write_jsonl
from hsagent.schemas import PriceBar

DAILY = "1d"
HOURLY = "60m"


class PriceFetchError(RuntimeError):
    """yfinance returned no usable rows for a symbol."""


def session_close_utc(day: date, ex: ExchangeCfg) -> datetime:
    """The UTC timestamp of an exchange's close on a given local date."""
    h, m = (int(x) for x in ex.close_local.split(":"))
    return datetime.combine(day, time(h, m), tzinfo=ZoneInfo(ex.timezone)).astimezone(UTC)


@retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=8), reraise=True)
def download(symbol: str, interval: str, start: date, end: date) -> pd.DataFrame:
    """Fetch raw bars from yfinance (adjusted). Raises if nothing comes back."""
    df = yf.Ticker(symbol).history(
        start=start.isoformat(),
        end=end.isoformat(),
        interval=interval,
        auto_adjust=True,
        actions=False,
    )
    if df is None or df.empty:
        raise PriceFetchError(f"no {interval} bars for {symbol}")
    return df


def to_bars(
    df: pd.DataFrame,
    *,
    exchange: ExchangeCode,
    ex: ExchangeCfg,
    ticker: str,
    interval: str,
    now_utc: datetime,
) -> list[PriceBar]:
    """Normalise a yfinance frame into UTC bars, dropping bars not yet complete.

    Daily bars are stamped at the session close; a bar whose close is still in
    the future (market open today) is dropped so it can never leak into features.
    """
    tz = ZoneInfo(ex.timezone)
    bars: list[PriceBar] = []
    for idx, row in df.iterrows():
        ts = pd.Timestamp(idx)
        ts = ts.tz_localize(tz) if ts.tzinfo is None else ts.tz_convert(tz)
        local = ts.to_pydatetime()
        close = float(row["Close"])
        if math.isnan(close):
            continue
        day = local.date()
        close_utc = session_close_utc(day, ex)
        if interval == DAILY:
            ts_utc = close_utc
            done_at = close_utc
        else:
            ts_utc = local.astimezone(UTC)
            done_at = min(ts_utc + timedelta(hours=1), close_utc)
        if done_at > now_utc:
            continue
        vol = row.get("Volume")
        bars.append(
            PriceBar(
                exchange=exchange,
                ticker=ticker,
                interval=interval,  # type: ignore[arg-type]
                ts_utc=ts_utc,
                session_date=day,
                open=float(row["Open"]),
                high=float(row["High"]),
                low=float(row["Low"]),
                close=close,
                volume=None if vol is None or pd.isna(vol) else float(vol),
            )
        )
    return bars


def fetch_exchange_prices(
    universe: Universe,
    exchange: ExchangeCode,
    interval: str,
    *,
    data_dir: Path,
    now_utc: datetime,
    refresh: bool = False,
) -> tuple[list[PriceBar], list[str]]:
    """All bars for one exchange and interval, using the dated cache.

    Returns (bars, failed_tickers). Failed tickers are reported, never filled in.
    """
    path = raw_path(data_dir, now_utc.date(), f"prices_{interval}_{exchange}")
    if path.exists() and not refresh:
        return read_jsonl(path, PriceBar), []

    ex = universe.exchanges[exchange]
    days = (
        universe.price.daily_period_days
        if interval == DAILY
        else universe.price.intraday_period_days
    )
    start = now_utc.date() - timedelta(days=days)
    end = now_utc.date() + timedelta(days=1)

    bars: list[PriceBar] = []
    failed: list[str] = []
    for t in ex.tickers:
        try:
            df = download(t.yf, interval, start, end)
        except Exception as e:  # report and continue with the other tickers
            failed.append(f"{t.code} ({type(e).__name__})")
            continue
        bars.extend(
            to_bars(df, exchange=exchange, ex=ex, ticker=t.code, interval=interval, now_utc=now_utc)
        )
    if bars:
        write_jsonl(path, bars)
    return bars, failed
