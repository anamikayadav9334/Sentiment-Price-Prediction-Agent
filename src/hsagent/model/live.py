"""Live n+1 predictions from the pooled models, and evaluation of the log.

`live_predictions` trains on every row whose target is already known and
predicts the latest closed session. `evaluate_log` fills in the real next
close for logged predictions once that session has closed.
"""

import csv
import math
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from hsagent.model.logger import COLUMNS
from hsagent.model.train import predict_returns
from hsagent.schemas import Prediction, PriceBar

LIVE_MODELS = ["ridge_price", "ridge_sent"]


def live_predictions(feats: pd.DataFrame, tickers: list[str], run_utc: datetime,
                     models: list[str] = LIVE_MODELS) -> list[Prediction]:
    """Predict the next close for the latest session of one exchange."""
    f = feats.dropna(subset=["ret_1d"])
    asof = f["session_date"].max()
    train = f[f["target_ret"].notna() & (f["session_date"] < asof)]
    test = f[f["session_date"] == asof]
    if train.empty or test.empty:
        return []
    out = []
    for m in models:
        for (_, r), p in zip(test.iterrows(), predict_returns(train, test, m, tickers),
                             strict=True):
            ret = float(p)
            out.append(Prediction(
                run_utc=run_utc, exchange=r["exchange"], ticker=r["ticker"], model=m,
                asof_date=r["session_date"], asof_close=round(float(r["close"]), 4),
                pred_return=round(ret, 6), pred_close=round(float(r["close"]) * math.exp(ret), 4),
                pred_direction="up" if ret > 0 else "down" if ret < 0 else "flat",
            ))
    return out


def next_closes(daily: list[PriceBar]) -> dict[tuple[str, str, date], tuple[date, float]]:
    """(exchange, ticker, session) -> (next session date, its close)."""
    by: dict[tuple[str, str], list[PriceBar]] = {}
    for b in daily:
        if b.interval == "1d":
            by.setdefault((b.exchange, b.ticker), []).append(b)
    out = {}
    for (ex, t), bars in by.items():
        bars.sort(key=lambda b: b.session_date)
        for a, b in zip(bars, bars[1:], strict=False):
            out[(ex, t, a.session_date)] = (b.session_date, b.close)
    return out


def evaluate_log(path: Path, daily: list[PriceBar]) -> pd.DataFrame:
    """Fill target_date/actual_close where the next session has closed.
    Rewrites the CSV and returns it as a DataFrame."""
    if not path.exists():
        return pd.DataFrame(columns=COLUMNS)
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    nxt = next_closes(daily)
    for r in rows:
        if r["actual_close"]:
            continue
        hit = nxt.get((r["exchange"], r["ticker"], date.fromisoformat(r["asof_date"])))
        if hit:
            r["target_date"], r["actual_close"] = hit[0].isoformat(), str(round(hit[1], 4))
    tmp = path.with_suffix(".csv.tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)
    return pd.DataFrame(rows, columns=COLUMNS)


def live_metrics(log: pd.DataFrame) -> pd.DataFrame:
    """Per-model results on evaluated live rows: abs % error and direction hit rate."""
    done = log[log["actual_close"].astype(str) != ""].copy()
    if done.empty:
        return pd.DataFrame()
    for c in ("asof_close", "pred_close", "actual_close"):
        done[c] = done[c].astype(float)
    done["abs_err_pct"] = 100 * (done["pred_close"] - done["actual_close"]).abs() / done[
        "actual_close"]
    actual = np.sign(done["actual_close"] - done["asof_close"])
    pred = done["pred_direction"].map({"up": 1, "down": -1, "flat": 0})
    done["hit"] = np.where(pred == 0, np.nan, (pred == actual).astype(float))
    return done.groupby("model").agg(
        n=("ticker", "size"), days=("asof_date", "nunique"), mae_pct=("abs_err_pct", "mean"),
        dir_acc=("hit", "mean"),
    )
