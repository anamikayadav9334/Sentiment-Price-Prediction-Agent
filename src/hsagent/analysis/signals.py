"""Creative signals (PROJECT_PLAN.md §8), all computed from data up to day t.

1. Retail vs news divergence  2. Hype index  3. Quote cards
5. Channel agreement (adapted from "source agreement": one social source with
   several Telegram channels, ADR-021). The overlay chart (4) is built in P6.
"""

import math

import numpy as np
import pandas as pd

from hsagent.features.aggregate import post_weight

DIVERGENCE_GAP = 0.2  # min |social - news| with opposite signs
DIVERGENCE_MIN = 0.05  # each side must be at least this far from 0
HYPE_FLAG = 2.0
QUOTE_MIN_ABS = 0.2
MIN_CHANNEL_POSTS = 2


def divergence(sent_social: float, sent_news: float) -> str | None:
    """'Retail bullish / news bearish' (or the reverse) when they clearly disagree."""
    if any(x is None or math.isnan(x) for x in (sent_social, sent_news)):
        return None
    if abs(sent_social) < DIVERGENCE_MIN or abs(sent_news) < DIVERGENCE_MIN:
        return None
    if sent_social * sent_news >= 0 or abs(sent_social - sent_news) < DIVERGENCE_GAP:
        return None
    return ("Retail bullish / news bearish" if sent_social > 0
            else "Retail bearish / news bullish")


def hype_index(mention_z: float, sent_social: float) -> float | None:
    """mention_z x |sentiment|: an attention spike that also has a clear tone."""
    if any(x is None or math.isnan(x) for x in (mention_z, sent_social)):
        return None
    return round(mention_z * abs(sent_social), 3)


def _weights(posts: pd.DataFrame) -> pd.Series:
    n = posts.groupby(["exchange", "post_id"])["ticker"].transform("nunique")
    return pd.Series([
        post_weight(lk, rp, vw, ar, k)
        for lk, rp, vw, ar, k in zip(posts["likes"], posts["replies"], posts["views"],
                                     posts["author_reach"], n, strict=True)
    ], index=posts.index)


def quote_cards(posts: pd.DataFrame, max_chars: int = 220) -> dict[str, dict | None]:
    """Most-weighted bullish and bearish post (original language, ADR-015)."""
    out: dict[str, dict | None] = {"bullish": None, "bearish": None}
    if posts.empty:
        return out
    p = posts.assign(weight=_weights(posts))
    for side, mask in (("bullish", p["score"] >= QUOTE_MIN_ABS),
                       ("bearish", p["score"] <= -QUOTE_MIN_ABS)):
        cand = p[mask]
        if cand.empty:
            continue
        r = cand.sort_values(["weight", "score"], ascending=[False, side == "bearish"]).iloc[0]
        out[side] = {
            "text": r["text"][:max_chars] + ("…" if len(r["text"]) > max_chars else ""),
            "score": round(float(r["score"]), 3), "channel": r["author_id"],
            "url": r["url"], "views": None if pd.isna(r["views"]) else int(r["views"]),
            "created_utc": pd.Timestamp(r["created_utc"]).isoformat(),
        }
    return out


def channel_agreement(posts: pd.DataFrame) -> tuple[float | None, int]:
    """Share of channels (>= 2 posts) whose mean sentiment sign matches the
    overall weighted mean. Returns (share, number of channels counted)."""
    if posts.empty:
        return None, 0
    p = posts.assign(weight=_weights(posts))
    overall = np.sign(np.average(p["score"], weights=p["weight"]))
    by = p.groupby("author_id").filter(lambda g: len(g) >= MIN_CHANNEL_POSTS)
    if by.empty or overall == 0:
        return None, 0
    signs = by.groupby("author_id").apply(
        lambda g: np.sign(np.average(g["score"], weights=g["weight"])), include_groups=False)
    return round(float((signs == overall).mean()), 2), int(len(signs))
