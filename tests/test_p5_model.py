"""Offline tests for P5: design matrix, walk-forward (no leakage), metrics, live log."""

import csv
import math
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from hsagent.config import load_universe
from hsagent.ingest.prices import session_close_utc
from hsagent.model import train as T
from hsagent.model.live import evaluate_log, live_metrics, live_predictions
from hsagent.model.logger import append_log, baseline_predictions
from hsagent.model.walkforward import WINDOW_MODELS, metrics, walk_forward
from hsagent.schemas import PriceBar

HK = load_universe().exchanges["HK"]
TICKERS = ["A", "B", "C"]


def _frame(n_days: int = 8, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for t in TICKERS:
        close = 100.0
        for i in range(n_days):
            r = rng.normal(0, 0.01)
            rows.append({
                "exchange": "HK", "ticker": t, "session_date": date(2026, 11, 2) + timedelta(i),
                "close": close, "ret_1d": r, "ret_5d": r * 3, "atr_pct": 0.02,
                "mentions": int(rng.integers(0, 5)), "sent_social": rng.normal(0, 0.2),
                "mention_z": rng.normal(), "bull_ratio": 0.5, "disagreement": 0.1,
                "sent_news": np.nan,
            })
            close *= math.exp(r)
    df = pd.DataFrame(rows).sort_values(["ticker", "session_date"])
    df["target_ret"] = df.groupby("ticker")["ret_1d"].shift(-1)
    df["target_close"] = df.groupby("ticker")["close"].shift(-1)
    return df


def test_design_shapes_and_nan_fill() -> None:
    df = _frame()
    x = T.design(df, T.PRICE_FEATURES + T.SENT_FEATURES, TICKERS)
    # 8 numeric + has_social + 2 ticker dummies
    assert x.shape == (len(df), 8 + 1 + 2)
    assert not np.isnan(x).any()
    assert T.design(df, T.PRICE_FEATURES, TICKERS).shape[1] == 3 + 2  # no has_social


def test_constant_classifier_fallback() -> None:
    df = _frame().dropna(subset=["target_ret"])
    df["target_ret"] = 0.01  # only "up" labels
    p = T.predict_returns(df, df.head(2), "logit_sent", TICKERS)
    assert np.allclose(p, 1.0)


def test_walk_forward_has_no_leakage() -> None:
    df = _frame()
    preds = walk_forward(df, ["naive", "ridge_sent"], TICKERS, min_train=3)
    sessions = sorted(df.dropna(subset=["target_ret"])["session_date"].unique())
    assert preds["session_date"].min() == sessions[3]
    # n_train = rows strictly before the test session
    first = preds[preds["session_date"] == sessions[3]]["n_train"].iloc[0]
    assert first == 3 * len(TICKERS)

    # changing the FUTURE (targets of test day and later) must not change earlier predictions
    df2 = df.copy()
    late = df2["session_date"] >= sessions[5]
    df2.loc[late, "target_ret"] = df2.loc[late, "target_ret"] * 50
    p1 = walk_forward(df, ["ridge_sent"], TICKERS, min_train=3)
    p2 = walk_forward(df2, ["ridge_sent"], TICKERS, min_train=3)
    early = lambda p: p[p["session_date"] <= sessions[5]]["pred_ret"].to_numpy()  # noqa: E731
    np.testing.assert_allclose(early(p1), early(p2))


def test_metrics() -> None:
    preds = pd.DataFrame({
        "model": ["naive"] * 2 + ["m"] * 2, "session_date": [1, 2, 1, 2],
        "pred_ret": [0.0, 0.0, 0.01, -0.01], "pred_dir": [0, 0, 1, -1],
        "actual_ret": [0.02, -0.02, 0.02, 0.01],
    })
    m = metrics(preds)
    assert m.loc["naive", "mae_pct"] == pytest.approx(2.0)
    assert m.loc["m", "mae_pct"] == pytest.approx(1.5)
    assert m.loc["m", "dir_acc"] == pytest.approx(0.5)
    assert math.isnan(m.loc["naive", "dir_acc"])  # naive makes no direction call
    assert m.loc["m", "mae_vs_naive_pct"] == pytest.approx(25.0)
    assert m.loc["m", "pnl_long_flat_pct"] == pytest.approx(2.0)


def test_all_window_models_run() -> None:
    preds = walk_forward(_frame(), WINDOW_MODELS, TICKERS, min_train=3)
    assert set(preds["model"]) == set(WINDOW_MODELS)
    assert preds.loc[preds["model"] == "logit_sent", "pred_ret"].isna().all()


def test_live_predictions_train_on_known_targets_only() -> None:
    df = _frame()
    preds = live_predictions(df, TICKERS, datetime(2026, 12, 3, tzinfo=UTC))
    asof = df["session_date"].max()
    assert {p.asof_date for p in preds} == {asof}
    assert {p.model for p in preds} == {"ridge_price", "ridge_sent"}
    assert len(preds) == 2 * len(TICKERS)


def _bar(d: date, close: float) -> PriceBar:
    return PriceBar(exchange="HK", ticker="0700", interval="1d", ts_utc=session_close_utc(d, HK),
                    session_date=d, open=close, high=close, low=close, close=close)


def test_evaluate_log_fills_next_close(tmp_path) -> None:
    days = [date(2026, 11, 24) + timedelta(i) for i in range(7)]
    bars = [_bar(d, 100.0 + i) for i, d in enumerate(days)]
    log = tmp_path / "log.csv"
    append_log(log, baseline_predictions(bars[:-1], datetime(2026, 12, 1, tzinfo=UTC)))
    df = evaluate_log(log, bars)
    assert set(df["target_date"]) == {days[-1].isoformat()}
    assert set(df["actual_close"]) == {"106.0"}
    df2 = evaluate_log(log, bars)  # idempotent
    assert df2.equals(df)
    m = live_metrics(df2)
    assert m.loc["momentum5", "dir_acc"] == 1.0  # predicted up, it went up
    assert math.isnan(m.loc["naive", "dir_acc"])
    with log.open() as f:
        assert len(list(csv.DictReader(f))) == 2


def test_evaluate_log_waits_for_next_session(tmp_path) -> None:
    days = [date(2026, 11, 24) + timedelta(i) for i in range(7)]
    bars = [_bar(d, 100.0 + i) for i, d in enumerate(days)]
    log = tmp_path / "log.csv"
    append_log(log, baseline_predictions(bars, datetime(2026, 12, 1, tzinfo=UTC)))
    df = evaluate_log(log, bars)
    assert (df["actual_close"] == "").all()
    assert live_metrics(df).empty
