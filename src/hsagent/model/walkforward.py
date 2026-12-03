"""Expanding-window walk-forward validation (PROJECT_PLAN.md §7.5). No random splits.

For each session s_k (k >= min_train): train on rows with session < s_k, whose
targets (close of the next session, <= s_k) were known by the close of s_k,
then predict the rows of s_k.

Errors are in return terms (|pred - actual| of the next-day log return, about
the % price error) so tickers priced in HKD and KRW can be pooled.
"""

import math

import numpy as np
import pandas as pd

from hsagent.model.train import predict_returns

WINDOW_MODELS = ["naive", "momentum5", "ridge_price", "ridge_sent", "logit_sent"]
PRICE_MODELS = ["naive", "momentum5", "ridge_price"]


def walk_forward(df: pd.DataFrame, models: list[str], tickers: list[str],
                 min_train: int = 3) -> pd.DataFrame:
    """Out-of-sample predictions for every test session and model."""
    data = df.dropna(subset=["target_ret", "ret_1d"]).sort_values(["session_date", "ticker"])
    sessions = sorted(data["session_date"].unique())
    rows = []
    for k in range(min_train, len(sessions)):
        s = sessions[k]
        train = data[data["session_date"] < s]
        test = data[data["session_date"] == s]
        for m in models:
            pred = predict_returns(train, test, m, tickers)
            for (_, r), p in zip(test.iterrows(), pred, strict=True):
                if m == "logit_sent":
                    pred_ret, pred_dir = math.nan, (1 if p > 0.5 else -1)
                else:
                    pred_ret, pred_dir = float(p), int(np.sign(p))
                rows.append({
                    "exchange": r["exchange"], "ticker": r["ticker"], "session_date": s,
                    "model": m, "n_train": len(train), "pred_ret": pred_ret,
                    "pred_dir": pred_dir, "actual_ret": r["target_ret"],
                })
    return pd.DataFrame(rows)


def metrics(preds: pd.DataFrame) -> pd.DataFrame:
    """Per-model MAE/RMSE (return terms), directional accuracy, gain vs naive,
    and a long/flat signal P&L (sum of next-day log returns when pred_dir > 0)."""
    if preds.empty:
        return pd.DataFrame()
    out = []
    for m, g in preds.groupby("model", sort=False):
        err = (g["pred_ret"] - g["actual_ret"]).dropna()
        called = g[g["pred_dir"] != 0]
        out.append({
            "model": m, "n": len(g), "test_days": g["session_date"].nunique(),
            "mae_pct": 100 * err.abs().mean() if len(err) else math.nan,
            "rmse_pct": 100 * math.sqrt((err ** 2).mean()) if len(err) else math.nan,
            "dir_acc": (np.sign(called["actual_ret"]) == called["pred_dir"]).mean()
            if len(called) else math.nan,
            "pnl_long_flat_pct": 100 * g.loc[g["pred_dir"] > 0, "actual_ret"].sum(),
        })
    res = pd.DataFrame(out).set_index("model")
    if "naive" in res.index:
        res["mae_vs_naive_pct"] = 100 * (1 - res["mae_pct"] / res.loc["naive", "mae_pct"])
    return res
