"""Offline tests for P4: levels, direction, position and signals."""

import math

import numpy as np
import pandas as pd
import pytest

from hsagent.analysis import levels as L
from hsagent.analysis.direction import add_composite, direction, trailing_z
from hsagent.analysis.position import suggest
from hsagent.analysis.signals import channel_agreement, divergence, hype_index, quote_cards


def _bars(closes, spread=1.0) -> pd.DataFrame:
    c = np.asarray(closes, dtype=float)
    return pd.DataFrame({"high": c + spread, "low": c - spread, "close": c})


def _levels(**kw) -> L.Levels:
    base = dict(close=100.0, atr=2.0, pivot=100.0, r1=102.0, r2=104.0, s1=98.0, s2=96.0,
                support=95.0, resistance=110.0, support_touches=2, resistance_touches=2,
                dist_support_atr=2.5, dist_resistance_atr=5.0)
    base.update(kw)
    return L.Levels(**base)


# --- levels -----------------------------------------------------------------

def test_floor_pivots() -> None:
    p = L.floor_pivots(110, 90, 100)
    assert p["pivot"] == 100 and p["r1"] == 110 and p["s1"] == 90
    assert p["r2"] == 120 and p["s2"] == 80


def test_swing_points_need_bars_on_both_sides() -> None:
    df = _bars([1, 2, 5, 2, 1, 2, 3, 4, 9])  # 9 at the end is not confirmed yet
    highs, lows = L.swing_points(df)
    assert 6.0 in highs  # high of the 5 at index 2
    assert 10.0 not in highs  # last bar can't be a swing (would need future bars)
    assert 0.0 in lows  # low of the 1 at index 4


def test_cluster_is_anchored_not_chained() -> None:
    # gaps of 0.8 with tol 1.0: chaining would merge all five into one cluster
    out = L.cluster([10.0, 10.8, 11.6, 12.4, 13.2], tol=1.0)
    assert [n for _, n in out] == [2, 2, 1]
    assert out[0][0] == pytest.approx(10.4)


def test_compute_levels_brackets_price() -> None:
    wave = [100 + 10 * math.sin(i / 3) for i in range(70)]
    lv = L.compute_levels(_bars(wave))
    assert lv is not None
    assert lv.support < lv.close < lv.resistance
    assert lv.dist_support_atr > 0 and lv.dist_resistance_atr > 0
    assert L.compute_levels(_bars(wave[:10])) is None  # too little history


def test_compute_levels_ignores_future_bars() -> None:
    wave = [100 + 10 * math.sin(i / 3) for i in range(70)]
    upto = L.compute_levels(_bars(wave[:50]))
    again = L.compute_levels(_bars(wave[:50] + [500.0] * 20).iloc[:50])
    assert upto == again


# --- direction --------------------------------------------------------------

def test_direction_thresholds() -> None:
    assert direction(0.6) == "Bullish"
    assert direction(-0.6) == "Bearish"
    assert direction(0.5) == "Neutral"
    assert direction(float("nan")) == "Neutral"


def test_direction_trailing_z_prior_only() -> None:
    z = trailing_z(pd.Series([0.1, np.nan, 0.3, 0.2, 0.9]))
    assert z[:4].isna().all()  # only 3 non-null priors exist at index 4
    prior = np.array([0.1, 0.3, 0.2])
    assert z[4] == pytest.approx(min(3.0, (0.9 - prior.mean()) / prior.std()))


def test_add_composite_skips_missing_components() -> None:
    f = pd.DataFrame({
        "exchange": "KR", "ticker": "x", "session_date": pd.date_range("2026-11-24", periods=5),
        "sent_social": [np.nan] * 5, "sent_news": [np.nan] * 5,
        "ret_5d": [0.0, 0.0, 0.0, 0.0, 0.10], "atr_pct": [0.02] * 5,
    })
    out = add_composite(f)
    last = out.iloc[-1]
    assert last["n_components"] == 1
    assert last["composite"] == pytest.approx(min(3.0, 0.10 / (0.02 * math.sqrt(5))))
    assert last["direction"] == "Bullish"


# --- position ---------------------------------------------------------------

def test_long_with_stop_and_target() -> None:
    p = suggest(1.0, _levels())
    assert p.action == "Long"
    assert p.stop == pytest.approx(95.0 - 1.0) and p.target == 110.0
    assert p.reward_risk == pytest.approx(10 / 6, abs=0.01)


def test_no_long_near_resistance() -> None:
    p = suggest(1.0, _levels(resistance=100.8, dist_resistance_atr=0.4))
    assert p.action == "Flat" and "resistance" in p.reason


def test_short_avoid_and_low_reward_risk() -> None:
    p = suggest(-1.0, _levels(support=90.0, dist_support_atr=5.0, resistance=102.0,
                              dist_resistance_atr=1.0))
    assert p.action == "Short / avoid" and p.target == 90.0 and p.stop == 103.0
    weak = suggest(-1.0, _levels(support=98.5, dist_support_atr=0.75, resistance=104.0))
    assert weak.action == "Flat" and "reward/risk" in weak.reason


def test_flat_cases() -> None:
    assert suggest(0.2, _levels()).action == "Flat"
    assert suggest(float("nan"), _levels()).action == "Flat"
    assert suggest(1.0, None).action == "Flat"


# --- signals ----------------------------------------------------------------

def test_divergence() -> None:
    assert divergence(0.2, -0.1) == "Retail bullish / news bearish"
    assert divergence(-0.15, 0.1) == "Retail bearish / news bullish"
    assert divergence(0.2, 0.1) is None  # same sign
    assert divergence(0.2, -0.01) is None  # news too close to 0
    assert divergence(float("nan"), 0.3) is None


def test_hype_index() -> None:
    assert hype_index(4.0, -0.5) == 2.0
    assert hype_index(float("nan"), 0.5) is None


def _posts(rows) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["post_id", "author_id", "score", "views", "text"])
    df["exchange"], df["ticker"], df["likes"], df["replies"] = "HK", "0700", None, None
    df["author_reach"], df["url"] = 1000, "u"
    df["created_utc"] = pd.Timestamp("2026-12-02T00:00:00Z")
    return df


def test_quote_cards_pick_most_weighted() -> None:
    q = quote_cards(_posts([
        ("1", "a", 0.5, 10, "small bull"), ("2", "a", 0.3, 50000, "big bull"),
        ("3", "b", -0.4, 100, "bear"), ("4", "b", 0.05, 10**6, "neutral, ignored"),
    ]))
    assert q["bullish"]["text"] == "big bull"
    assert q["bearish"]["text"] == "bear"
    assert quote_cards(_posts([("1", "a", 0.0, 1, "meh")]))["bullish"] is None


def test_channel_agreement() -> None:
    share, n = channel_agreement(_posts([
        ("1", "a", 0.5, 10, "x"), ("2", "a", 0.4, 10, "x"),
        ("3", "b", 0.3, 10, "x"), ("4", "b", 0.2, 10, "x"),
        ("5", "c", -0.6, 10, "x"), ("6", "c", -0.5, 10, "x"),
        ("7", "d", -0.1, 10, "x"),  # 1 post: in the overall mean, not counted as a channel
    ]))
    assert n == 3 and share == pytest.approx(0.67, abs=0.01)
