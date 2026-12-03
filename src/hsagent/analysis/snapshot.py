"""Per-ticker snapshot as of the last closed session: levels, direction,
position and signals. Written to data/processed/snapshot.json for the report."""

import json
import math
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from hsagent.analysis.direction import add_composite
from hsagent.analysis.levels import compute_levels
from hsagent.analysis.position import suggest
from hsagent.analysis.signals import (
    HYPE_FLAG,
    channel_agreement,
    divergence,
    hype_index,
    quote_cards,
)
from hsagent.config import ExchangeCode, Universe
from hsagent.features.pipeline import load_daily

NOTE = "Educational only, not investment advice."


def _num(x, nd: int = 4):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    return round(float(x), nd)


def _window_mean(values: pd.Series, weights: pd.Series) -> float:
    m = values.notna() & (weights > 0)
    if not m.any():
        return math.nan
    return float((values[m] * weights[m]).sum() / weights[m].sum())


def ticker_snapshot(
    code: str, name: str, feats: pd.DataFrame, bars: pd.DataFrame, posts: pd.DataFrame
) -> dict:
    """Snapshot for one ticker. All inputs must already be cut at the as-of session."""
    row = feats.iloc[-1]
    lv = compute_levels(bars)
    pos = suggest(row["composite"], lv)

    social_10d = _window_mean(feats["sent_social"], feats["mentions"])
    news_10d = _window_mean(feats["sent_news"], feats["news_count"])
    hype = hype_index(row["mention_z"], row["sent_social"])
    agree, n_ch = channel_agreement(posts)

    flags = []
    div = divergence(social_10d, news_10d)
    if div:
        flags.append(div)
    if hype is not None and hype >= HYPE_FLAG:
        flags.append("Hype spike")
    if int(feats["mentions"].sum()) < 3 * len(feats):
        flags.append("Low volume")

    return {
        "ticker": code, "name": name,
        "session_date": row["session_date"].isoformat(),
        "close": _num(row["close"]),
        "mentions_today": int(row["mentions"]), "mentions_window": int(feats["mentions"].sum()),
        "mention_z": _num(row["mention_z"], 2),
        "sent_social_today": _num(row["sent_social"], 3), "sent_social_window": _num(social_10d, 3),
        "sent_news_today": _num(row["sent_news"], 3), "sent_news_window": _num(news_10d, 3),
        "bull_ratio": _num(row["bull_ratio"], 2), "disagreement": _num(row["disagreement"], 3),
        "social_z": _num(row["social_z"], 2), "news_z": _num(row["news_z"], 2),
        "mom_z": _num(row["mom_z"], 2), "composite": _num(row["composite"], 2),
        "n_components": int(row["n_components"]), "direction": row["direction"],
        "levels": None if lv is None else {k: _num(v) for k, v in asdict(lv).items()},
        "position": {k: (_num(v) if isinstance(v, float) else v) for k, v in asdict(pos).items()},
        "hype_index": hype, "channel_agreement": agree, "channels_counted": n_ch,
        "flags": flags, "quotes": quote_cards(posts),
        "series": [
            {"date": d.isoformat(), "close": _num(c), "sent_social": _num(s, 3),
             "sent_news": _num(n, 3), "mentions": int(m)}
            for d, c, s, n, m in zip(feats["session_date"], feats["close"], feats["sent_social"],
                                     feats["sent_news"], feats["mentions"], strict=True)
        ],
    }


def build_snapshot(
    universe: Universe, exchanges: list[ExchangeCode], data_dir: Path
) -> dict:
    """Snapshot for every ticker, ranked by mentions then sentiment."""
    proc = data_dir / "processed"
    feats = add_composite(pd.read_parquet(proc / "features.parquet"))
    posts = pd.read_parquet(proc / "posts_scored.parquet")
    out: dict = {"generated_utc": datetime.now(UTC).isoformat(timespec="seconds"),
                 "note": NOTE, "exchanges": {}}
    for ex in exchanges:
        fx = feats[feats["exchange"] == ex]
        if fx.empty:
            continue
        asof = fx["session_date"].max()
        daily = pd.DataFrame([b.model_dump() for b in load_daily(data_dir, ex)])
        px = posts[(posts["exchange"] == ex) & posts["session_date"].notna()]
        px = px[px["session_date"] <= asof]
        rows = []
        for t in universe.exchanges[ex].tickers:
            ft = fx[(fx["ticker"] == t.code) & (fx["session_date"] <= asof)]
            if ft.empty:
                continue
            bt = daily[(daily["ticker"] == t.code) & (daily["session_date"] <= asof)]
            bt = bt.sort_values("session_date").reset_index(drop=True)
            rows.append(ticker_snapshot(t.code, t.name, ft, bt, px[px["ticker"] == t.code]))
        rows.sort(key=lambda r: (-r["mentions_window"], -(r["sent_social_window"] or 0)))
        out["exchanges"][ex] = {"name": universe.exchanges[ex].name,
                                "as_of_session": asof.isoformat(), "tickers": rows}
    proc.mkdir(parents=True, exist_ok=True)
    (proc / "snapshot.json").write_text(json.dumps(out, ensure_ascii=False, indent=1),
                                        encoding="utf-8")
    return out
