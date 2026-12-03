"""Offline tests for P3: sentiment combine/cache, UTC alignment, features, no leakage."""

import math
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from hsagent.config import load_universe
from hsagent.features import sentiment as sent
from hsagent.features.aggregate import build_features, post_weight, trailing_z
from hsagent.features.align import assign_session, session_calendar
from hsagent.ingest.prices import session_close_utc
from hsagent.schemas import PriceBar

HK = load_universe().exchanges["HK"]
DAYS = [date(2026, 11, 24) + timedelta(days=i) for i in range(10)]
SESSIONS = [d for d in DAYS if d.weekday() < 5]  # Tue 24 Nov .. Thu 3 Dec (8 sessions)


def _bars(ticker: str = "0700") -> list[PriceBar]:
    out = []
    for i, d in enumerate(SESSIONS):
        c = 100.0 + i
        out.append(PriceBar(exchange="HK", ticker=ticker, interval="1d",
                            ts_utc=session_close_utc(d, HK), session_date=d,
                            open=c, high=c + 1, low=c - 1, close=c, volume=1.0))
    return out


def _close(d: date) -> datetime:
    return session_close_utc(d, HK)


def fake_scorer(texts):
    """Positive if 'good' in text, negative if 'bad', else neutral."""
    out = []
    for t in texts:
        if "good" in t:
            out.append((0.1, 0.1, 0.8))
        elif "bad" in t:
            out.append((0.8, 0.1, 0.1))
        else:
            out.append((0.1, 0.8, 0.1))
    return out


# --- sentiment --------------------------------------------------------------

def test_lexicon_and_combine() -> None:
    assert sent.lexicon_hits("今日上車，騰訊爆升") == 2
    assert sent.lexicon_hits("하이닉스 떡락 손절") == -2
    assert sent.lexicon_hits("떡상 떡상 떡상 가즈아") == 2  # capped
    assert sent.combine(0.1, 0.8, 0) == pytest.approx(0.7)
    assert sent.combine(0.0, 1.0, 2) == 1.0  # clipped


def test_score_texts_uses_cache(tmp_path) -> None:
    calls = []

    def scorer(texts):
        calls.append(list(texts))
        return fake_scorer(texts)

    cache = tmp_path / "c.parquet"
    df = sent.score_texts(["good day", "bad day", "good day"], cache, scorer)
    assert calls == [["good day", "bad day"]]  # duplicate text scored once
    assert list(df["score"].round(2)) == [0.7, -0.7, 0.7]
    sent.score_texts(["bad day", "meh"], cache, scorer)
    assert calls[-1] == ["meh"]  # cached text not rescored


# --- alignment --------------------------------------------------------------

def test_assign_session_rules() -> None:
    cal = session_calendar(_bars())
    mon, tue = SESSIONS[0], SESSIONS[1]
    assert assign_session(_close(mon) - timedelta(minutes=1), cal) == mon
    assert assign_session(_close(mon), cal) == tue  # exactly at close -> next session
    sat_noon = datetime(2026, 11, 28, 4, tzinfo=UTC)  # Saturday
    assert assign_session(sat_noon, cal) == date(2026, 11, 30)  # weekend rolls forward to Mon
    assert assign_session(_close(SESSIONS[-1]) + timedelta(hours=1), cal) is None  # not closed


# --- features ---------------------------------------------------------------

def test_post_weight() -> None:
    assert post_weight(None, None, None, None, 1) == 0.1  # floor, nulls add 0
    w = post_weight(None, None, 1000, 10000, 1)
    assert w == pytest.approx(0.5 * math.log1p(1000) + math.log1p(10000))
    assert post_weight(None, None, 1000, 10000, 4) == pytest.approx(w / 4)
    assert post_weight(10**9, None, 10**9, 10**9, 1) == 20.0  # viral post capped


def test_trailing_z_uses_prior_only() -> None:
    s = pd.Series([1.0, 2.0, 3.0, 10.0, 2.0])
    z = trailing_z(s)
    assert z[:3].isna().all()  # needs 3 prior days
    prior = np.array([1.0, 2.0, 3.0])
    assert z[3] == pytest.approx((10 - prior.mean()) / prior.std())


def _posts(rows) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["post_id", "created_utc", "text"])
    df["exchange"], df["ticker"] = "HK", "0700"
    df["likes"] = df["replies"] = None
    df["views"], df["author_reach"] = 100, 1000
    sc = sent.score_texts(df["text"].tolist(), None, fake_scorer)
    df["score"] = sc["score"].to_numpy()
    cal = session_calendar(_bars())
    df["session_date"] = [assign_session(t, cal) for t in df["created_utc"]]
    return df


EMPTY_NEWS = pd.DataFrame(columns=["exchange", "ticker", "session_date", "score"])


def test_build_features_basic() -> None:
    d0, d1 = SESSIONS[2], SESSIONS[3]
    posts = _posts([
        ("a", _close(d0) - timedelta(hours=2), "good"),
        ("b", _close(d0) - timedelta(hours=1), "bad"),
        ("c", _close(d0) - timedelta(minutes=5), "good"),
    ])
    f = build_features(posts, EMPTY_NEWS, _bars())
    row = f[f["session_date"] == d0].iloc[0]
    assert row["mentions"] == 3
    assert row["sent_social"] == pytest.approx((0.7 - 0.7 + 0.7) / 3)
    assert row["bull_ratio"] == pytest.approx(2 / 3)
    other = f[f["session_date"] == d1].iloc[0]
    assert other["mentions"] == 0 and math.isnan(other["sent_social"])  # not invented
    assert other["low_volume"]
    assert row["target_close"] == f[f["session_date"] == d1].iloc[0]["close"]


def test_no_lookahead() -> None:
    """Adding or moving posts AFTER close t must not change any feature for day <= t."""
    t = SESSIONS[4]
    base_rows = [(f"p{i}", _close(SESSIONS[i % 5]) - timedelta(hours=1), "good" if i % 2 else "bad")
                 for i in range(15)]
    base = build_features(_posts(base_rows), EMPTY_NEWS, _bars())

    future_rows = base_rows + [
        ("f1", _close(t), "bad"),                                   # exactly at close t
        ("f2", _close(t) + timedelta(minutes=1), "bad"),
        ("f3", _close(SESSIONS[6]) - timedelta(hours=1), "bad"),
        ("f4", _close(SESSIONS[-1]) + timedelta(days=1), "good"),  # not closed yet
    ] + [(f"m{i}", _close(SESSIONS[7]) - timedelta(minutes=i + 1), "bad") for i in range(30)]
    moved = build_features(_posts(future_rows), EMPTY_NEWS, _bars())

    cols = ["mentions", "mention_z", "sent_social", "bull_ratio", "disagreement",
            "ret_1d", "ret_5d", "atr_pct"]
    upto = lambda df: df[df["session_date"] <= t][cols].reset_index(drop=True)  # noqa: E731
    pd.testing.assert_frame_equal(upto(base), upto(moved))
    # and the future posts really did land later
    assert moved[moved["session_date"] == SESSIONS[7]]["mentions"].iloc[0] == 30


def test_window_start_drops_uncovered_days() -> None:
    posts = _posts([("a", _close(SESSIONS[5]) - timedelta(hours=1), "good")])
    f = build_features(posts, EMPTY_NEWS, _bars(), window_start=SESSIONS[3])
    assert f["session_date"].min() == SESSIONS[3]
