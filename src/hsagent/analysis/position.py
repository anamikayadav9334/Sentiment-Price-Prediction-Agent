"""Rule-based suggested position (PROJECT_PLAN.md §7.4). Educational, not advice.

- Long:  composite > +0.5 and price NOT within 0.5 ATR of resistance.
         stop = support - 0.5 ATR, target = resistance.
- Short / avoid: composite < -0.5 and price NOT within 0.5 ATR of support.
         stop = resistance + 0.5 ATR, target = support.
- Flat if the setup's reward/risk is below MIN_REWARD_RISK (ADR-023).
- Otherwise Flat (with the reason).
"""

import math
from dataclasses import dataclass

from hsagent.analysis.direction import THRESHOLD
from hsagent.analysis.levels import Levels

ROOM_ATR = 0.5
STOP_BUFFER_ATR = 0.5
MIN_REWARD_RISK = 1.0


@dataclass(frozen=True)
class Position:
    action: str  # "Long", "Short / avoid", "Flat"
    reason: str
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    reward_risk: float | None = None


def _rr(entry: float, stop: float, target: float) -> float | None:
    risk = abs(entry - stop)
    return None if risk == 0 else round(abs(target - entry) / risk, 2)


def suggest(composite: float, lv: Levels | None) -> Position:
    """Apply the §7.4 rules to one ticker."""
    if lv is None:
        return Position("Flat", "not enough price history for levels")
    if composite is None or math.isnan(composite):
        return Position("Flat", "no signal (no sentiment or momentum data)")
    c = lv.close
    if composite > THRESHOLD:
        if lv.dist_resistance_atr <= ROOM_ATR:
            return Position("Flat", f"bullish, but within {ROOM_ATR} ATR of resistance")
        stop = lv.support - STOP_BUFFER_ATR * lv.atr
        rr = _rr(c, stop, lv.resistance)
        if rr is None or rr < MIN_REWARD_RISK:
            return Position("Flat", f"bullish, but reward/risk {rr} < {MIN_REWARD_RISK}")
        return Position("Long", "bullish composite with room to resistance",
                        c, stop, lv.resistance, rr)
    if composite < -THRESHOLD:
        if lv.dist_support_atr <= ROOM_ATR:
            return Position("Flat", f"bearish, but within {ROOM_ATR} ATR of support")
        stop = lv.resistance + STOP_BUFFER_ATR * lv.atr
        rr = _rr(c, stop, lv.support)
        if rr is None or rr < MIN_REWARD_RISK:
            return Position("Flat", f"bearish, but reward/risk {rr} < {MIN_REWARD_RISK}")
        return Position("Short / avoid", "bearish composite with room to support",
                        c, stop, lv.support, rr)
    return Position("Flat", "composite between -0.5 and +0.5 sigma")
