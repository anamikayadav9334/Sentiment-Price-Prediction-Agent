"""Typer CLI. Commands are filled in phase by phase (see PROJECT_PLAN.md §11)."""

from datetime import UTC, datetime

import typer

from hsagent import __version__
from hsagent.config import DATA_DIR, ROOT, load_universe, resolve_exchanges

app = typer.Typer(help="HKEX / KRX sentiment -> n+1 price agent", no_args_is_help=True)

PREDICTIONS_LOG = DATA_DIR / "predictions_log.csv"
SAMPLE_DIR = DATA_DIR / "sample"
REPORTS_DIR = ROOT / "reports"
OfflineOpt = typer.Option(False, help="Use the committed sample in data/sample/ (no keys needed)")


def _data(offline: bool):
    return SAMPLE_DIR if offline else DATA_DIR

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
def score(exchange: str = ExchangeOpt, offline: bool = OfflineOpt) -> None:
    """Score sentiment, align to sessions (UTC) and build daily features."""
    from hsagent.features.pipeline import build_all

    exchanges = _exchanges(exchange)
    data_dir = _data(offline)
    posts, feats = build_all(load_universe(), exchanges, data_dir)
    proc = (data_dir / "processed").relative_to(ROOT)
    typer.echo(f"scored {len(posts)} posts -> {proc}/posts_scored.parquet")
    for ex in exchanges:
        f = feats[feats["exchange"] == ex]
        if f.empty:
            continue
        days = f["session_date"]
        typer.echo(f"[{ex}] features: {len(f)} rows, sessions {days.min()}..{days.max()}, "
                   f"low-volume rows {int(f['low_volume'].sum())}")
    typer.echo(f"-> {proc}/features.parquet")


@app.command()
def analyze(exchange: str = ExchangeOpt, offline: bool = OfflineOpt) -> None:
    """S/R levels, direction, position and signals -> data/processed/snapshot.json."""
    from hsagent.analysis.snapshot import build_snapshot

    snap = build_snapshot(load_universe(), _exchanges(exchange), _data(offline))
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
    """Log n+1 predictions to data/predictions_log.csv: naive + momentum (ADR-018),
    plus the pooled ridge models when features are up to date (run `score` first)."""
    import pandas as pd

    from hsagent.ingest.prices import DAILY, fetch_exchange_prices
    from hsagent.model.live import live_predictions
    from hsagent.model.logger import append_log, baseline_predictions

    universe = load_universe()
    now = datetime.now(UTC)
    feats_path = DATA_DIR / "processed" / "features.parquet"
    feats = pd.read_parquet(feats_path) if feats_path.exists() else None
    for ex in _exchanges(exchange):
        bars, failed = fetch_exchange_prices(
            universe, ex, DAILY, data_dir=DATA_DIR, now_utc=now, refresh=refresh
        )
        preds = baseline_predictions(bars, now)
        asof = max((p.asof_date for p in preds), default=None)
        note = ""
        fx = None if feats is None else feats[feats["exchange"] == ex]
        if fx is not None and not fx.empty and fx["session_date"].max() == asof:
            tickers = [t.code for t in universe.exchanges[ex].tickers]
            preds += live_predictions(fx, tickers, now)
        else:
            note = " (ridge models skipped: features not up to date, run `score`)"
        added = append_log(PREDICTIONS_LOG, preds)
        typer.echo(
            f"[{ex}] {len(preds)} predictions as of close {asof or '-'}, {added} new rows logged"
            + note + (f", FAILED: {', '.join(failed)}" if failed else "")
        )


@app.command()
def model(
    exchange: str = ExchangeOpt,
    min_train: int = typer.Option(3, help="Sessions before the first test day"),
    offline: bool = OfflineOpt,
) -> None:
    """Walk-forward validation: (A) sentiment window, all models; (B) 90-day price
    history, price-only models. -> data/processed/walkforward_*.{parquet,json}"""
    import json

    import pandas as pd

    from hsagent.features.aggregate import price_frame
    from hsagent.features.pipeline import load_daily
    from hsagent.model.walkforward import PRICE_MODELS, WINDOW_MODELS, metrics, walk_forward

    universe = load_universe()
    data_dir = _data(offline)
    feats = pd.read_parquet(data_dir / "processed" / "features.parquet")
    pd.set_option("display.width", 160)
    out: dict = {}
    all_preds = []
    for ex in _exchanges(exchange):
        tickers = [t.code for t in universe.exchanges[ex].tickers]
        runs = {
            "window": (feats[feats["exchange"] == ex], WINDOW_MODELS, min_train),
            "price90d": (price_frame(load_daily(data_dir, ex)), PRICE_MODELS, 20),
        }
        out[ex] = {}
        for name, (df, models, mt) in runs.items():
            preds = walk_forward(df, models, tickers, min_train=mt)
            m = metrics(preds)
            out[ex][name] = m.round(4).reset_index().to_dict(orient="records")
            all_preds.append(preds.assign(eval=name))
            typer.echo(f"\n[{ex}] walk-forward '{name}' "
                       f"({preds['session_date'].nunique() if len(preds) else 0} test days)")
            typer.echo(m.round(3).to_string() if len(m) else "  not enough data")
    proc = data_dir / "processed"
    pd.concat(all_preds, ignore_index=True).to_parquet(proc / "walkforward_preds.parquet")
    (proc / "walkforward_metrics.json").write_text(json.dumps(out, indent=1, default=str))
    typer.echo("\nmae_pct = mean abs error of next-day return (about % price error). "
               "Tiny sample: indicative only.")


@app.command()
def evaluate(refresh: bool = RefreshOpt) -> None:
    """Fill in actual next-day closes in data/predictions_log.csv and score the models."""
    from hsagent.ingest.prices import DAILY, fetch_exchange_prices
    from hsagent.model.live import evaluate_log, live_metrics

    universe = load_universe()
    now = datetime.now(UTC)
    daily = []
    for ex in ("HK", "KR"):
        bars, _ = fetch_exchange_prices(universe, ex, DAILY, data_dir=DATA_DIR, now_utc=now,
                                        refresh=refresh)
        daily += bars
    log = evaluate_log(PREDICTIONS_LOG, daily)
    done = int((log["actual_close"].astype(str) != "").sum())
    typer.echo(f"{len(log)} logged predictions, {done} with a known next close")
    m = live_metrics(log)
    typer.echo(m.round(3).to_string() if len(m) else "No predictions can be checked yet "
               "(the next session has not closed).")


@app.command()
def report(offline: bool = OfflineOpt) -> None:
    """Build the static HTML report -> reports/index.html (offline: reports/sample/)."""
    from hsagent.report.build import build_report

    out_dir = REPORTS_DIR / "sample" if offline else REPORTS_DIR
    path = build_report(load_universe(), _data(offline), out_dir,
                        mode="offline" if offline else "live")
    typer.echo(f"report -> {path.relative_to(ROOT)}")


@app.command()
def run(
    exchange: str = typer.Option("all", help="HK, KR or all"),
    refresh: bool = typer.Option(False, help="Ignore today's raw caches and fetch again"),
    offline: bool = typer.Option(False, help="No APIs or keys: rebuild from data/sample/"),
) -> None:
    """Daily pipeline: ingest -> score -> analyze -> predict -> evaluate -> model -> report.
    With --offline: score -> analyze -> model -> report on the committed sample."""
    if offline:
        score(exchange=exchange, offline=True)
        analyze(exchange=exchange, offline=True)
        model(exchange=exchange, min_train=3, offline=True)
        report(offline=True)
        return
    ingest(exchange=exchange, what="all", refresh=refresh)
    score(exchange=exchange, offline=False)
    analyze(exchange=exchange, offline=False)
    predict(exchange=exchange, refresh=False)
    evaluate(refresh=False)
    model(exchange=exchange, min_train=3, offline=False)
    report(offline=False)
