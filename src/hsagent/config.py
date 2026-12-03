"""Load and validate config/universe.yaml."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "universe.yaml"
DATA_DIR = ROOT / "data"

ExchangeCode = Literal["HK", "KR"]


class _Cfg(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TickerCfg(_Cfg):
    code: str
    yf: str
    name: str
    terms: list[str]
    exclude: list[str] = []  # phrases removed before matching (false positives)


class ExchangeCfg(_Cfg):
    name: str
    timezone: str
    close_local: str
    close_utc: str
    sources: list[str]
    fallback_sources: list[str] = []
    telegram_channels: list[str] = []
    tickers: list[TickerCfg]


class PriceCfg(_Cfg):
    daily_period_days: int
    intraday_interval: str
    intraday_period_days: int


class TelegramCfg(_Cfg):
    actor_name: str
    max_pages_per_query: int
    max_items: int
    delay_secs: float
    timeout_min: int
    memory_mb: int


class Universe(_Cfg):
    lookback_days: int
    history_days: int
    price: PriceCfg
    telegram: TelegramCfg
    exchanges: dict[ExchangeCode, ExchangeCfg]


def load_universe(path: Path = CONFIG_PATH) -> Universe:
    """Read the YAML universe file into a validated model."""
    return Universe.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def resolve_exchanges(choice: str) -> list[ExchangeCode]:
    """Turn a CLI value (HK, KR or all) into a list of exchange codes."""
    c = choice.strip().upper()
    if c == "ALL":
        return ["HK", "KR"]
    if c in ("HK", "KR"):
        return [c]  # type: ignore[list-item]
    raise ValueError(f"exchange must be HK, KR or all, got {choice!r}")
