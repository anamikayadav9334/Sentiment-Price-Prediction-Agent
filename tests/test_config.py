"""Sanity checks for config/universe.yaml."""

from pathlib import Path

import yaml

CONFIG = Path(__file__).resolve().parents[1] / "config" / "universe.yaml"


def test_universe_has_five_tickers_per_exchange() -> None:
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    assert set(cfg["exchanges"]) == {"HK", "KR"}
    for ex in cfg["exchanges"].values():
        assert len(ex["tickers"]) == 5
        assert len(ex["sources"]) == 2


def test_yfinance_suffixes() -> None:
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    for t in cfg["exchanges"]["HK"]["tickers"]:
        assert t["yf"].endswith(".HK")
    for t in cfg["exchanges"]["KR"]["tickers"]:
        assert t["yf"].endswith(".KS")
