"""Pydantic v2 data models shared by every stage.

Rules: every datetime is timezone-aware and stored in UTC; a missing source
field is ``None``, never 0.
"""

from datetime import UTC, date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

Exchange = Literal["HK", "KR"]


def to_utc(v: datetime | None) -> datetime | None:
    """Reject naive datetimes and convert aware ones to UTC."""
    if v is None:
        return None
    if v.tzinfo is None or v.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return v.astimezone(UTC)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PriceBar(_Model):
    """One OHLCV bar. Daily bars are stamped at the session close (UTC);
    intraday bars at the bar start (UTC)."""

    exchange: Exchange
    ticker: str
    interval: Literal["1d", "60m"]
    ts_utc: datetime
    session_date: date
    open: float
    high: float
    low: float
    close: float
    volume: float | None = None

    @field_validator("ts_utc")
    @classmethod
    def _utc(cls, v: datetime | None) -> datetime | None:
        return to_utc(v)

    @model_validator(mode="after")
    def _check_range(self) -> "PriceBar":
        if self.high < self.low:
            raise ValueError("high < low")
        return self


class NewsItem(_Model):
    """A news article from Exa."""

    exchange: Exchange
    ticker: str
    source: Literal["exa"] = "exa"
    url: str
    title: str | None = None
    published_utc: datetime | None = None
    author: str | None = None
    highlights: list[str] = []
    fetched_utc: datetime

    @field_validator("published_utc", "fetched_utc")
    @classmethod
    def _utc(cls, v: datetime | None) -> datetime | None:
        return to_utc(v)


class Post(_Model):
    """A retail social post (filled by the Apify adapters in P2)."""

    source: str
    exchange: Exchange
    ticker: str
    post_id: str
    url: str | None = None
    title: str | None = None
    text: str
    author_id: str | None = None
    created_utc: datetime
    likes: int | None = None
    dislikes: int | None = None
    views: int | None = None
    replies: int | None = None
    author_reach: float | None = None
    fetched_utc: datetime

    @field_validator("created_utc", "fetched_utc")
    @classmethod
    def _utc(cls, v: datetime | None) -> datetime | None:
        return to_utc(v)


class Prediction(_Model):
    """One n+1 close prediction, as written to predictions_log.csv."""

    run_utc: datetime
    exchange: Exchange
    ticker: str
    model: str
    asof_date: date
    asof_close: float
    pred_return: float
    pred_close: float
    pred_direction: Literal["up", "down", "flat"]
    target_date: date | None = None
    actual_close: float | None = None

    @field_validator("run_utc")
    @classmethod
    def _utc(cls, v: datetime | None) -> datetime | None:
        return to_utc(v)
