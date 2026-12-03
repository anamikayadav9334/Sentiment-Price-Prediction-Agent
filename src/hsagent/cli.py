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
    what: str = typer.Option("all", help="prices, news, social or all"),
    refresh: bool = RefreshOpt,
) -> None:
    """Fetch prices (yfinance), news (Exa) and social posts (Telegram via Apify)."""
    from hsagent.ingest.apify_telegram import MissingTokenError, fetch_exchange_posts
    from hsagent.ingest.news import MissingKeyError, fetch_exchange_news
    from hsagent.ingest.prices import DAILY, HOURLY, fetch_exchange_prices

    if what not in ("prices", "news", "social", "all"):
        raise typer.BadParameter("what must be prices, news, social or all")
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
        if what in ("social", "all"):
            try:
                posts = fetch_exchange_posts(
                    universe, ex, data_dir=DATA_DIR, now_utc=now, refresh=refresh
                )
            except MissingTokenError as e:
                typer.echo(f"[{ex}] social: skipped ({e})")
                continue
            except RuntimeError as e:
                typer.echo(f"[{ex}] social: FAILED ({e})")
                continue
            per = {t.code: 0 for t in universe.exchanges[ex].tickers}
            for p in posts:
                per[p.ticker] += 1
            counts = ", ".join(f"{k}={v}" for k, v in per.items())
            typer.echo(f"[{ex}] social (telegram): {len(posts)} ticker-posts ({counts})")


@app.command()
def score(exchange: str = ExchangeOpt) -> None:
    """Score sentiment, align to sessions (UTC) and build daily features."""
    from hsagent.features.pipeline import build_all

    exchanges = _exchanges(exchange)
    posts, feats = build_all(load_universe(), exchanges, DATA_DIR)
    typer.echo(f"scored {len(posts)} posts -> data/processed/posts_scored.parquet")
    for ex in exchanges:
        f = feats[feats["exchange"] == ex]
        if f.empty:
            continue
        days = f["session_date"]
        typer.echo(f"[{ex}] features: {len(f)} rows, sessions {days.min()}..{days.max()}, "
                   f"low-volume rows {int(f['low_volume'].sum())}")
    typer.echo("-> data/processed/features.parquet")


@app.command()
def analyze(exchange: str = ExchangeOpt) -> None:
    """S/R levels, direction, position and signals -> data/processed/snapshot.json."""
    from hsagent.analysis.snapshot import build_snapshot

    snap = build_snapshot(load_universe(), _exchanges(exchange), DATA_DIR)
    for ex, block in snap["exchanges"].items():
        typer.echo(f"[{ex}] as of session {block['as_of_session']}")
        for r in block["tickers"]:
            lv, pos = r["levels"] or {}, r["position"]
            typer.echo(
                f"  {r['ticker']:>6} {r['name'][:14]:14} close={r['close']:<10} "
                f"S={lv.get('support')} R={lv.get('resistance')} "
                f"comp={r['composite']} {r['direction']:8} -> {pos['action']}"
                + (f"  [{', '.join(r['flags'])}]" if r["flags"] else "")
            )
    typer.echo(f"{snap['note']}  -> data/processed/snapshot.json")


@app.command("deploy-actor")
def deploy_actor() -> None:
    """Create/update and build the Telegram actor on your Apify account."""
    from hsagent.ingest.apify_telegram import deploy, make_client

    actor_id = deploy(make_client(), load_universe().telegram.actor_name)
    typer.echo(f"Actor built: {actor_id}")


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
