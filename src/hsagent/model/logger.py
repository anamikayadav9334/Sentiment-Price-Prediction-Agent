"""Minimal live n+1 logger with price-only baselines (ADR-018).

P5 adds the sentiment model to the same CSV, so every model is compared on
the same days.
"""

import csv
import math
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from hsagent.schemas import Prediction, PriceBar

MOMENTUM_WINDOW = 5
COLUMNS = list(Prediction.model_fields)


def _direction(ret: float) -> str:
    if ret > 0:
        return "up"
    if ret < 0:
        return "down"
    return "flat"


def baseline_predictions(daily: list[PriceBar], run_utc: datetime) -> list[Prediction]:
    """Naive (return 0) and 5-day momentum predictions from the last full daily bar.

    Momentum predicts the mean of the last 5 daily log returns.
    """
    by_ticker: dict[tuple[str, str], list[PriceBar]] = defaultdict(list)
    for b in daily:
        if b.interval == "1d":
            by_ticker[(b.exchange, b.ticker)].append(b)

    preds: list[Prediction] = []
    for (exchange, ticker), bars in sorted(by_ticker.items()):
        bars.sort(key=lambda b: b.ts_utc)
        last = bars[-1]
        common = dict(
            run_utc=run_utc,
            exchange=exchange,
            ticker=ticker,
            asof_date=last.session_date,
            asof_close=round(last.close, 4),
        )
        preds.append(
            Prediction(
                **common, model="naive", pred_return=0.0, pred_close=round(last.close, 4),
                pred_direction="flat",
            )
        )
        if len(bars) > MOMENTUM_WINDOW:
            closes = [b.close for b in bars[-(MOMENTUM_WINDOW + 1):]]
            rets = [math.log(b / a) for a, b in zip(closes, closes[1:], strict=False)]
            r = sum(rets) / len(rets)
            preds.append(
                Prediction(
                    **common, model=f"momentum{MOMENTUM_WINDOW}", pred_return=round(r, 6),
                    pred_close=round(last.close * math.exp(r), 4),
                    pred_direction=_direction(r),  # type: ignore[arg-type]
                )
            )
    return preds


def _key(row: dict[str, str]) -> tuple[str, str, str, str]:
    return (row["asof_date"], row["exchange"], row["ticker"], row["model"])


def append_log(path: Path, preds: list[Prediction]) -> int:
    """Append predictions not already logged (same asof_date/exchange/ticker/model).

    Returns the number of rows added.
    """
    existing: set[tuple[str, str, str, str]] = set()
    if path.exists():
        with path.open(newline="", encoding="utf-8") as f:
            existing = {_key(r) for r in csv.DictReader(f)}

    new_rows = []
    for p in preds:
        row = {k: ("" if v is None else str(v)) for k, v in p.model_dump(mode="json").items()}
        if _key(row) not in existing:
            existing.add(_key(row))
            new_rows.append(row)
    if not new_rows:
        return 0

    path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        if write_header:
            w.writeheader()
        w.writerows(new_rows)
    return len(new_rows)
