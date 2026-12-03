"""Pooled per-exchange models with ticker fixed effects (PROJECT_PLAN.md §7.5, ADR-009).

Rows = (ticker, session). Target = next-session log return. Small samples, so
models are simple and strongly regularised. Missing sentiment is filled with 0
(neutral) plus a `has_social` indicator; scaling is fit on training rows only.
"""

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

PRICE_FEATURES = ["ret_1d", "ret_5d", "atr_pct"]
SENT_FEATURES = ["sent_social", "mention_z", "bull_ratio", "disagreement", "sent_news"]
RIDGE_ALPHA = 10.0
LOGIT_C = 0.5


def design(df: pd.DataFrame, features: list[str], tickers: list[str]) -> np.ndarray:
    """Feature matrix: numeric features (NaN -> 0), has_social flag when sentiment
    is used, and ticker dummies (first ticker is the reference)."""
    cols = [df[f].astype(float).fillna(0.0).to_numpy() for f in features]
    if any(f in SENT_FEATURES for f in features):
        cols.append((df["mentions"].fillna(0) > 0).astype(float).to_numpy())
    for t in tickers[1:]:
        cols.append((df["ticker"] == t).astype(float).to_numpy())
    return np.column_stack(cols) if cols else np.zeros((len(df), 0))


class ConstantClassifier:
    """Fallback when the training labels have only one class."""

    def __init__(self, p_up: float) -> None:
        self.p_up = p_up

    def predict_proba(self, x: np.ndarray) -> np.ndarray:
        return np.column_stack([np.full(len(x), 1 - self.p_up), np.full(len(x), self.p_up)])


def fit_ridge(train: pd.DataFrame, features: list[str], tickers: list[str]):
    model = make_pipeline(StandardScaler(), Ridge(alpha=RIDGE_ALPHA))
    model.fit(design(train, features, tickers), train["target_ret"].to_numpy())
    return model


def fit_logit(train: pd.DataFrame, features: list[str], tickers: list[str]):
    y = (train["target_ret"] > 0).astype(int).to_numpy()
    if len(set(y)) < 2:
        return ConstantClassifier(float(y.mean()))
    model = make_pipeline(StandardScaler(), LogisticRegression(C=LOGIT_C, max_iter=1000))
    model.fit(design(train, features, tickers), y)
    return model


def predict_returns(train: pd.DataFrame, test: pd.DataFrame, model_name: str,
                    tickers: list[str]) -> np.ndarray:
    """Predicted next-session log return (or P(up) for logit_sent) for test rows."""
    if model_name == "naive":
        return np.zeros(len(test))
    if model_name == "momentum5":
        return (test["ret_5d"] / 5).fillna(0.0).to_numpy()
    if model_name == "ridge_price":
        return fit_ridge(train, PRICE_FEATURES, tickers).predict(
            design(test, PRICE_FEATURES, tickers))
    if model_name == "ridge_sent":
        feats = PRICE_FEATURES + SENT_FEATURES
        return fit_ridge(train, feats, tickers).predict(design(test, feats, tickers))
    if model_name == "logit_sent":
        feats = PRICE_FEATURES + SENT_FEATURES
        return fit_logit(train, feats, tickers).predict_proba(design(test, feats, tickers))[:, 1]
    raise ValueError(f"unknown model {model_name}")
