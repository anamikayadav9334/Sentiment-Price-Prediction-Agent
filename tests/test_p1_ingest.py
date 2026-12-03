"""Offline tests for P1: schemas, prices, news, cache and the baseline logger."""

import csv
import math
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from pydantic import ValidationError

from hsagent.config import load_universe, resolve_exchanges
from hsagent.ingest import news as news_mod
from hsagent.ingest import prices as prices_mod
from hsagent.ingest.cache import raw_path, read_jsonl, write_jsonl
from hsagent.model.logger import append_log, baseline_predictions
from hsagent.schemas import NewsItem, PriceBar

U = load_universe()
HK = U.exchanges["HK"]
KR = U.exchanges["KR"]


def _bar(day: int, close: float, ticker: str = "0700") -> PriceBar:
    d = date(2026, 11, day)
    return PriceBar(
        exchange="HK", ticker=ticker, interval="1d",
        ts_utc=prices_mod.session_close_utc(d, HK), session_date=d,
        open=close, high=close, low=close, close=close, volume=1.0,
    )


# --- config / schemas -------------------------------------------------------

def test_resolve_exchanges() -> None:
    assert resolve_exchanges("all") == ["HK", "KR"]
    assert resolve_exchanges("kr") == ["KR"]
    with pytest.raises(ValueError):
        resolve_exchanges("US")


def test_naive_timestamp_rejected() -> None:
    with pytest.raises(ValidationError):
        NewsItem(exchange="HK", ticker="0700", url="u", fetched_utc=datetime(2026, 12, 1))


def test_aware_timestamp_converted_to_utc() -> None:
    hkt = datetime(2026, 12, 1, 16, 0, tzinfo=ZoneInfo("Asia/Hong_Kong"))
    item = NewsItem(exchange="HK", ticker="0700", url="u", fetched_utc=hkt)
    assert item.fetched_utc == datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    assert item.published_utc is None  # missing stays None


# --- prices -----------------------------------------------------------------

def test_session_close_utc_matches_config() -> None:
    d = date(2026, 12, 1)
    assert prices_mod.session_close_utc(d, HK).strftime("%H:%M") == HK.close_utc
    assert prices_mod.session_close_utc(d, KR).strftime("%H:%M") == KR.close_utc


def _daily_frame(tz: str) -> pd.DataFrame:
    idx = pd.DatetimeIndex(
        [pd.Timestamp("2026-12-01", tz=tz), pd.Timestamp("2026-12-02", tz=tz)]
    )
    return pd.DataFrame(
        {"Open": [1.0, 2.0], "High": [1.5, 2.5], "Low": [0.5, 1.5],
         "Close": [1.2, 2.2], "Volume": [10, float("nan")]},
        index=idx,
    )


def test_daily_bars_stamped_at_close_and_incomplete_dropped() -> None:
    now = datetime(2026, 12, 2, 7, 0, tzinfo=UTC)  # HK still open on 2 Dec (closes 08:00 UTC)
    bars = prices_mod.to_bars(
        _daily_frame("Asia/Hong_Kong"), exchange="HK", ex=HK, ticker="0700",
        interval="1d", now_utc=now,
    )
    assert [b.session_date for b in bars] == [date(2026, 12, 1)]
    assert bars[0].ts_utc == datetime(2026, 12, 1, 8, 0, tzinfo=UTC)

    later = datetime(2026, 12, 2, 8, 30, tzinfo=UTC)
    bars = prices_mod.to_bars(
        _daily_frame("Asia/Hong_Kong"), exchange="HK", ex=HK, ticker="0700",
        interval="1d", now_utc=later,
    )
    assert len(bars) == 2
    assert bars[1].volume is None  # NaN volume -> None, not 0


def test_hourly_bars_in_utc_and_incomplete_dropped() -> None:
    tz = "Asia/Seoul"
    idx = pd.DatetimeIndex(
        [pd.Timestamp("2026-12-02 09:00", tz=tz), pd.Timestamp("2026-12-02 10:00", tz=tz)]
    )
    df = pd.DataFrame(
        {"Open": [1, 1], "High": [1, 1], "Low": [1, 1], "Close": [1, 1], "Volume": [1, 1]},
        index=idx,
    )
    now = datetime(2026, 12, 2, 1, 30, tzinfo=UTC)  # 10:30 KST: second bar not finished
    bars = prices_mod.to_bars(df, exchange="KR", ex=KR, ticker="005930", interval="60m",
                              now_utc=now)
    assert len(bars) == 1
    assert bars[0].ts_utc == datetime(2026, 12, 2, 0, 0, tzinfo=UTC)


def test_fetch_prices_uses_cache_and_reports_failures(tmp_path, monkeypatch) -> None:
    calls = []

    def fake_download(symbol, interval, start, end):
        calls.append(symbol)
        if symbol == "9988.HK":
            raise prices_mod.PriceFetchError("boom")
        return _daily_frame("Asia/Hong_Kong")

    monkeypatch.setattr(prices_mod, "download", fake_download)
    now = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
    bars, failed = prices_mod.fetch_exchange_prices(U, "HK", "1d", data_dir=tmp_path, now_utc=now)
    assert failed == ["9988 (PriceFetchError)"]
    assert len(bars) == 8  # 4 tickers x 2 bars
    assert raw_path(tmp_path, now.date(), "prices_1d_HK").exists()

    calls.clear()
    cached, failed = prices_mod.fetch_exchange_prices(U, "HK", "1d", data_dir=tmp_path,
                                                      now_utc=now)
    assert calls == [] and cached == bars and failed == []


# --- news -------------------------------------------------------------------

def _result(url: str, published: str | None) -> SimpleNamespace:
    return SimpleNamespace(url=url, title="T", published_date=published, author="",
                           highlights=["h1", "h2"])


def test_parse_published() -> None:
    assert news_mod.parse_published("2026-11-30T01:02:03.000Z") == datetime(
        2026, 11, 30, 1, 2, 3, tzinfo=UTC)
    assert news_mod.parse_published("2026-11-30") == datetime(2026, 11, 30, tzinfo=UTC)
    assert news_mod.parse_published(None) is None
    assert news_mod.parse_published("garbage") is None


def test_fetch_news_maps_dedupes_and_drops_future(tmp_path) -> None:
    now = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
    seen_queries = []

    class FakeExa:
        def search(self, query, **kw):
            seen_queries.append((query, kw))
            return SimpleNamespace(results=[
                _result("a", "2026-12-01T00:00:00Z"),
                _result("a", "2026-12-01T00:00:00Z"),      # duplicate
                _result("b", "2026-12-04T00:00:00Z"),      # future
                _result("c", None),                         # unknown date kept as None
            ])

    items, failed = news_mod.fetch_exchange_news(U, "KR", data_dir=tmp_path, now_utc=now,
                                                 client=FakeExa())
    assert failed == []
    assert len(items) == 2 * 5
    assert {i.url for i in items} == {"a", "c"}
    assert all(i.author is None for i in items)  # "" -> None
    q, kw = seen_queries[0]
    assert "Samsung Electronics" in q
    assert kw["category"] == "news"
    assert kw["start_published_date"].startswith("2026-11-23")


def test_missing_exa_key(monkeypatch) -> None:
    monkeypatch.setattr(news_mod, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    with pytest.raises(news_mod.MissingKeyError):
        news_mod.make_client()


# --- cache ------------------------------------------------------------------

def test_cache_roundtrip(tmp_path) -> None:
    bars = [_bar(1, 10.0), _bar(2, 11.0)]
    p = raw_path(tmp_path, date(2026, 12, 3), "x")
    assert write_jsonl(p, bars) == 2
    assert read_jsonl(p, PriceBar) == bars


# --- baseline logger --------------------------------------------------------

def test_baseline_predictions() -> None:
    closes = [100, 101, 102, 101, 103, 104, 105]
    bars = [_bar(20 + i, c) for i, c in enumerate(closes)]
    run = datetime(2026, 12, 3, 9, tzinfo=UTC)
    preds = {p.model: p for p in baseline_predictions(bars, run)}
    assert preds["naive"].pred_close == 105 and preds["naive"].pred_direction == "flat"
    expected_r = math.log(105 / 101) / 5
    m = preds["momentum5"]
    assert m.pred_return == pytest.approx(expected_r, abs=1e-6)
    assert m.pred_close == pytest.approx(105 * math.exp(expected_r), abs=1e-3)
    assert m.pred_direction == "up"
    assert m.asof_date == date(2026, 11, 26)


def test_momentum_needs_enough_history() -> None:
    bars = [_bar(1, 10.0), _bar(2, 11.0)]
    preds = baseline_predictions(bars, datetime(2026, 12, 3, tzinfo=UTC))
    assert [p.model for p in preds] == ["naive"]


def test_append_log_dedupes(tmp_path) -> None:
    bars = [_bar(20 + i, 100.0 + i) for i in range(7)]
    run = datetime(2026, 12, 3, 9, tzinfo=UTC)
    log = tmp_path / "predictions_log.csv"
    assert append_log(log, baseline_predictions(bars, run)) == 2
    assert append_log(log, baseline_predictions(bars, run + timedelta(hours=1))) == 0
    with log.open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2
    assert rows[0]["actual_close"] == ""  # filled by `evaluate` later
