"""Typer CLI. Commands are filled in phase by phase (see PROJECT_PLAN.md §11)."""

import typer

from hsagent import __version__

app = typer.Typer(help="HKEX / KRX sentiment -> n+1 price agent", no_args_is_help=True)


@app.command()
def version() -> None:
    """Print the package version."""
    typer.echo(__version__)


@app.command()
def run(
    exchange: str = typer.Option("all", help="HK, KR or all"),
    offline: bool = typer.Option(False, help="Use data/sample/ instead of live APIs"),
    refresh: bool = typer.Option(False, help="Ignore raw caches and re-scrape"),
) -> None:
    """Run the full pipeline (implemented in later phases)."""
    typer.echo("Not implemented yet (P1-P6).")
    raise typer.Exit(code=1)
