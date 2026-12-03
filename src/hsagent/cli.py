"""Typer CLI. Commands are filled in phase by phase (see PROJECT_PLAN.md §11)."""

from datetime import UTC, datetime

import typer

from hsagent import __version__
from hsagent.config import DATA_DIR, load_universe, resolve_exchanges

app = typer.Typer(help="HKEX / KRX sentiment -> n+1 price agent", no_args_is_help=True)

PREDICTIONS_LOG = DATA_DIR / "predictions_log.csv"

ExchangeOpt = typer.Option("all", help="HK, KR or all")
RefreshOpt = typer.Option(False, help="Ignore today's raw cache and fetch again")


def _exchanges(choice: str) -> list:
    try:
        return resolve_exchanges(choice)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e


@app.command()
def version() -> None:
    """Print the package version."""
    typer.echo(__version__)


@app.command()
def ingest(
    exchange: str = ExchangeOpt,
    what: str = typer.Option("all", help="prices, news or all"),
    refresh: bool = RefreshOpt,
) -> None:
    """Fetch prices (yfinance) and/or news (Exa) into data/raw/{date}/."""
    from hsagent.ingest.news import MissingKeyError, fetch_exchange_news
    from hsagent.ingest.prices import DAILY, HOURLY, fetch_exchange_prices

    if what not in ("prices", "news", "all"):
        raise typer.BadParameter("what must be prices, news or all")
    universe = load_universe()
    now = datetime.now(UTC)
    for ex in _exchanges(exchange):
        if what in ("prices", "all"):
            for interval in (DAILY, HOURLY):
                bars, failed = fetch_exchange_prices(
                    universe, ex, interval, data_dir=DATA_DIR, now_utc=now, refresh=refresh
                )
                tickers = len({b.ticker for b in bars})
                msg = f"[{ex}] prices {interval}: {len(bars)} bars, {tickers} tickers"
                typer.echo(msg + (f", FAILED: {', '.join(failed)}" if failed else ""))
        if what in ("news", "all"):
            try:
                items, failed = fetch_exchange_news(
                    universe, ex, data_dir=DATA_DIR, now_utc=now, refresh=refresh
                )
            except MissingKeyError as e:
                typer.echo(f"[{ex}] news: skipped ({e})")
                continue
            per = {t.code: 0 for t in universe.exchanges[ex].tickers}
            for i in items:
                per[i.ticker] += 1
            counts = ", ".join(f"{k}={v}" for k, v in per.items())
            msg = f"[{ex}] news: {len(items)} articles ({counts})"
            typer.echo(msg + (f", FAILED: {', '.join(failed)}" if failed else ""))


@app.command()
def predict(exchange: str = ExchangeOpt, refresh: bool = RefreshOpt) -> None:
    """Log naive + momentum n+1 predictions to data/predictions_log.csv (ADR-018)."""
    from hsagent.ingest.prices import DAILY, fetch_exchange_prices
    from hsagent.model.logger import append_log, baseline_predictions

    universe = load_universe()
    now = datetime.now(UTC)
    for ex in _exchanges(exchange):
        bars, failed = fetch_exchange_prices(
            universe, ex, DAILY, data_dir=DATA_DIR, now_utc=now, refresh=refresh
        )
        preds = baseline_predictions(bars, now)
        added = append_log(PREDICTIONS_LOG, preds)
        asof = sorted({p.asof_date.isoformat() for p in preds})
        typer.echo(
            f"[{ex}] {len(preds)} predictions (as of close {', '.join(asof) or '-'}), "
            f"{added} new rows logged" + (f", FAILED: {', '.join(failed)}" if failed else "")
        )


@app.command()
def run(
    exchange: str = typer.Option("all", help="HK, KR or all"),
    offline: bool = typer.Option(False, help="Use data/sample/ instead of live APIs"),
    refresh: bool = typer.Option(False, help="Ignore raw caches and re-scrape"),
) -> None:
    """Run the full pipeline (implemented in later phases)."""
    typer.echo("Not implemented yet (P1-P6).")
    raise typer.Exit(code=1)
