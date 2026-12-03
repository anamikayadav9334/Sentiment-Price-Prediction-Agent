"""Direction from a composite of social sentiment, news sentiment and momentum (§7.4).

Each component is put on a z-like scale using only data up to day t:
- social_z / news_z: today's sentiment vs. the ticker's own PRIOR days
  (trailing, t excluded; needs 3 prior non-null days)
- mom_z: 5-day log return / (ATR% x sqrt(5)), a volatility-scaled momentum
The composite is the mean of the components that exist; NaN ones are skipped.
"""

import math

import numpy as np
import pandas as pd

THRESHOLD = 0.5  # composite > +0.5 sigma -> Bullish, < -0.5 sigma -> Bearish
MIN_PRIOR = 3
CLIP = 3.0


def trailing_z(s: pd.Series, min_prior: int = MIN_PRIOR) -> pd.Series:
    """(x_t - mean(prior non-null)) / std(prior non-null); NaN if too little history."""
    out = []
    vals = s.to_list()
    for i, x in enumerate(vals):
        prior = [v for v in vals[:i] if v is not None and not math.isnan(v)]
        if x is None or math.isnan(x) or len(prior) < min_prior:
            out.append(np.nan)
            continue
        sd = float(np.std(prior))
        out.append(np.nan if sd == 0 else (x - float(np.mean(prior))) / sd)
    return pd.Series(out, index=s.index).clip(-CLIP, CLIP)


def add_composite(features: pd.DataFrame) -> pd.DataFrame:
    """Add social_z, news_z, mom_z, composite, n_components, direction per row."""
    f = features.sort_values(["exchange", "ticker", "session_date"]).copy()
    g = f.groupby(["exchange", "ticker"])
    f["social_z"] = g["sent_social"].transform(trailing_z)
    f["news_z"] = g["sent_news"].transform(trailing_z)
    f["mom_z"] = (f["ret_5d"] / (f["atr_pct"] * math.sqrt(5))).clip(-CLIP, CLIP)
    comps = f[["social_z", "news_z", "mom_z"]]
    f["n_components"] = comps.notna().sum(axis=1)
    f["composite"] = comps.mean(axis=1, skipna=True)
    f["direction"] = [direction(c) for c in f["composite"]]
    return f


def direction(composite: float) -> str:
    if composite is None or math.isnan(composite):
        return "Neutral"
    if composite > THRESHOLD:
        return "Bullish"
    if composite < -THRESHOLD:
        return "Bearish"
    return "Neutral"
