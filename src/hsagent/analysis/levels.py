"""Support & resistance (PROJECT_PLAN.md §7.3).

1. Classic floor pivots from the last session.
2. Swing highs/lows (5-bar fractal), clustered within 1 x ATR; nearest
   cluster above = resistance, below = support (pivot R1/S1 as fallback).
3. Distances in ATRs.

Uses only bars up to and including the as-of session.
"""

from dataclasses import dataclass

import pandas as pd

FRACTAL = 5  # bars in the swing window (2 each side)
ATR_WINDOW = 14
SR_LOOKBACK = 60  # trading days


@dataclass(frozen=True)
class Levels:
    close: float
    atr: float
    pivot: float
    r1: float
    r2: float
    s1: float
    s2: float
    support: float
    resistance: float
    support_touches: int
    resistance_touches: int
    dist_support_atr: float
    dist_resistance_atr: float


def atr(df: pd.DataFrame, window: int = ATR_WINDOW) -> pd.Series:
    """Average true range (simple mean of true range)."""
    prev = df["close"].shift(1)
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev).abs(), (df["low"] - prev).abs()], axis=1
    ).max(axis=1)
    return tr.rolling(window, min_periods=window).mean()


def floor_pivots(high: float, low: float, close: float) -> dict[str, float]:
    p = (high + low + close) / 3
    return {"pivot": p, "r1": 2 * p - low, "s1": 2 * p - high,
            "r2": p + (high - low), "s2": p - (high - low)}


def swing_points(df: pd.DataFrame, window: int = FRACTAL) -> tuple[list[float], list[float]]:
    """Fractal swing highs and lows. A swing needs `window // 2` bars on each
    side, so the newest bars can't be swings yet (no look-ahead)."""
    k = window // 2
    hi, lo = df["high"].to_numpy(), df["low"].to_numpy()
    highs, lows = [], []
    for i in range(k, len(df) - k):
        if hi[i] == hi[i - k:i + k + 1].max():
            highs.append(float(hi[i]))
        if lo[i] == lo[i - k:i + k + 1].min():
            lows.append(float(lo[i]))
    return highs, lows


def cluster(levels: list[float], tol: float) -> list[tuple[float, int]]:
    """Group sorted levels within tol of the cluster's FIRST level -> (mean, touches).

    Anchoring on the first level (not the nearest neighbour) stops long chains
    of small gaps from merging into one cluster wider than tol.
    """
    out: list[list[float]] = []
    for x in sorted(levels):
        if out and x - out[-1][0] <= tol:
            out[-1].append(x)
        else:
            out.append([x])
    return [(sum(g) / len(g), len(g)) for g in out]


def compute_levels(bars: pd.DataFrame, lookback: int = SR_LOOKBACK) -> Levels | None:
    """Levels as of the last row of `bars` (columns: high, low, close; sorted)."""
    if len(bars) < ATR_WINDOW + 1:
        return None
    a = float(atr(bars).iloc[-1])
    last = bars.iloc[-1]
    close = float(last["close"])
    piv = floor_pivots(float(last["high"]), float(last["low"]), close)

    highs, lows = swing_points(bars.tail(lookback))
    clusters = cluster(highs + lows, a)
    above = [(lv, n) for lv, n in clusters if lv > close]
    below = [(lv, n) for lv, n in clusters if lv < close]
    res, res_n = min(above, key=lambda x: x[0]) if above else (piv["r1"], 0)
    sup, sup_n = max(below, key=lambda x: x[0]) if below else (piv["s1"], 0)

    return Levels(
        close=close, atr=a, **piv, support=sup, resistance=res,
        support_touches=sup_n, resistance_touches=res_n,
        dist_support_atr=(close - sup) / a, dist_resistance_atr=(res - close) / a,
    )
