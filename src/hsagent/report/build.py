"""Static HTML report (PROJECT_PLAN.md §9): reports/index.html with a tab per exchange.

Plotly charts are rendered as divs that share one local plotly.min.js, so the
report opens offline with no server. No dual axes: price and sentiment are two
stacked panels sharing the date axis.
"""

import csv
import json
import math
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
from jinja2 import Environment, FileSystemLoader, select_autoescape
from plotly.offline import get_plotlyjs
from plotly.subplots import make_subplots

from hsagent import __version__
from hsagent.config import Universe
from hsagent.features.pipeline import load_daily

TEMPLATES = Path(__file__).parent / "templates"
PRICE_DAYS = 30  # chart window; S/R still use 60 sessions
REPO_URL = "https://github.com/anamikayadav9334/Sentiment-Price-Prediction-Agent"

# Diverging sentiment scale (red = negative, grey = neutral, blue = positive) and inks.
NEG, MID, POS = "#d64041", "#bdbdbd", "#1b64be"
INK, INK_2, GRID = "#444444", "#888888", "rgba(136,136,136,0.18)"
SENT_SCALE = [[0.0, NEG], [0.5, MID], [1.0, POS]]
SENT_RANGE = 0.4  # colour scale spans -0.4..+0.4


def _layout(fig: go.Figure, height: int, **kw) -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=56, r=24, t=16, b=40),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif", size=12, color=INK_2),
        hoverlabel=dict(font_size=12), showlegend=False, **kw,
    )
    fig.update_xaxes(gridcolor=GRID, zeroline=False, linecolor=GRID)
    fig.update_yaxes(gridcolor=GRID, zeroline=False, linecolor=GRID)
    return fig


def _div(fig: go.Figure) -> str:
    return fig.to_html(include_plotlyjs=False, full_html=False,
                       config={"displayModeBar": False, "responsive": True})


def _sent_color(s: float | None) -> str:
    """Hex colour for a sentiment value on the diverging scale (grey when missing)."""
    if s is None or (isinstance(s, float) and math.isnan(s)):
        return MID
    x = max(-1.0, min(1.0, s / SENT_RANGE))
    a, b = (MID, POS) if x >= 0 else (MID, NEG)
    t = abs(x)
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(u + (v - u) * t):02x}" for u, v in zip(ca, cb, strict=True))


def mentions_bar(rows: list[dict]) -> str:
    """Mentions per ticker (10-day window), coloured by 10-day social sentiment."""
    labels = [f"{r['ticker']} {r['name']}" for r in rows]
    sents = [r["sent_social_window"] for r in rows]
    fig = go.Figure(go.Bar(
        x=labels, y=[r["mentions_window"] for r in rows],
        marker=dict(color=[_sent_color(s) for s in sents], cornerradius=4),
        customdata=[["n/a" if s is None else f"{s:+.3f}"] for s in sents],
        hovertemplate="%{x}<br>%{y} mentions<br>sentiment %{customdata[0]}<extra></extra>",
    ))
    _layout(fig, 300, bargap=0.35)
    fig.update_yaxes(title_text="mentions (10 days)")
    return _div(fig)


def sentiment_scatter(rows: list[dict], engagement: dict[str, float]) -> str:
    """Sentiment (x) vs mentions (y), bubble size = total views (engagement)."""
    eng = [engagement.get(r["ticker"], 0.0) for r in rows]
    top = max(eng) if eng and max(eng) > 0 else 1.0
    xs = [r["sent_social_window"] if r["sent_social_window"] is not None else 0.0 for r in rows]
    fig = go.Figure(go.Scatter(
        x=xs, y=[r["mentions_window"] for r in rows], mode="markers+text",
        text=[r["ticker"] for r in rows], textposition="top center",
        textfont=dict(color=INK, size=11),
        marker=dict(size=[14 + 36 * math.sqrt(e / top) for e in eng],
                    color=[_sent_color(r["sent_social_window"]) for r in rows],
                    line=dict(color="white", width=2), opacity=0.9),
        customdata=[[r["name"], f"{e:,.0f}"] for r, e in zip(rows, eng, strict=True)],
        hovertemplate="%{customdata[0]}<br>sentiment %{x:+.3f}<br>%{y} mentions"
                      "<br>views %{customdata[1]}<extra></extra>",
    ))
    _layout(fig, 300)
    fig.add_vline(x=0, line=dict(color=INK_2, width=1, dash="dot"))
    fig.update_xaxes(title_text="10-day social sentiment (−1 … +1)")
    fig.update_yaxes(title_text="mentions (10 days)")
    return _div(fig)


def ticker_panel(r: dict, bars: pd.DataFrame) -> str:
    """Price with S/R (top) and daily social sentiment (bottom), shared date axis."""
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.68, 0.32],
                        vertical_spacing=0.06)
    b = bars.tail(PRICE_DAYS)
    fig.add_trace(go.Scatter(
        x=b["session_date"], y=b["close"], mode="lines", line=dict(color=INK, width=2),
        hovertemplate="%{x|%d %b}<br>close %{y:,.2f}<extra></extra>"), row=1, col=1)
    lv = r.get("levels") or {}
    for key, label in (("support", "S"), ("resistance", "R")):
        if lv.get(key) is not None:
            fig.add_hline(y=lv[key], row=1, col=1,
                          line=dict(color=INK_2, width=1.5, dash="dash"),
                          annotation_text=f"{label} {lv[key]:,.2f}",
                          annotation_position="top left",
                          annotation_font=dict(size=11, color=INK_2))
    series = [s for s in r["series"] if s["sent_social"] is not None]
    fig.add_trace(go.Bar(
        x=[s["date"] for s in series], y=[s["sent_social"] for s in series],
        marker=dict(color=[_sent_color(s["sent_social"]) for s in series], cornerradius=3),
        customdata=[[s["mentions"]] for s in series],
        hovertemplate="%{x|%d %b}<br>sentiment %{y:+.3f}<br>%{customdata[0]} mentions"
                      "<extra></extra>"), row=2, col=1)
    _layout(fig, 360)
    fig.update_yaxes(title_text="close", row=1, col=1)
    fig.update_yaxes(title_text="sentiment", row=2, col=1, zeroline=True,
                     zerolinecolor=INK_2, zerolinewidth=1)
    return _div(fig)


def _read_log(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def predictions_for(log: list[dict], exchange: str, asof: str) -> dict[str, dict]:
    """ticker -> {model: row} for the as-of session."""
    out: dict[str, dict] = {}
    for r in log:
        if r["exchange"] == exchange and r["asof_date"] == asof:
            out.setdefault(r["ticker"], {})[r["model"]] = r
    return out


def build_report(universe: Universe, data_dir: Path, out_dir: Path, mode: str = "live") -> Path:
    """Render reports/index.html (+ plotly.min.js) from the processed data."""
    proc = data_dir / "processed"
    snap = json.loads((proc / "snapshot.json").read_text(encoding="utf-8"))
    wf_path = proc / "walkforward_metrics.json"
    wf = json.loads(wf_path.read_text(encoding="utf-8")) if wf_path.exists() else {}
    posts = pd.read_parquet(proc / "posts_scored.parquet")
    log = _read_log(data_dir / "predictions_log.csv")

    exchanges = []
    for ex, block in snap["exchanges"].items():
        rows, asof = block["tickers"], block["as_of_session"]
        px = posts[(posts["exchange"] == ex) & posts["session_date"].notna()]
        engagement = px.groupby("ticker")["views"].sum(min_count=1).fillna(0).to_dict()
        daily = pd.DataFrame([b.model_dump() for b in load_daily(data_dir, ex)])
        daily["session_date"] = pd.to_datetime(daily["session_date"])
        preds = predictions_for(log, ex, asof)
        for r in rows:
            r["pred"] = preds.get(r["ticker"], {})
            bt = daily[(daily["ticker"] == r["ticker"])
                       & (daily["session_date"] <= pd.Timestamp(asof))].sort_values("session_date")
            r["chart"] = ticker_panel(r, bt)
        live = [_with_hit(x) for x in log if x["exchange"] == ex]
        live.sort(key=lambda x: (x["asof_date"], x["ticker"], x["model"]), reverse=True)
        exchanges.append({
            "code": ex, "name": block["name"], "as_of_session": asof, "tickers": rows,
            "bar": mentions_bar(rows), "scatter": sentiment_scatter(rows, engagement),
            "channels": universe.exchanges[ex].telegram_channels,
            "wf": wf.get(ex, {}), "live": live[:60],
            "live_checked": sum(1 for x in live if x["actual_close"]),
            "summary": summarize(rows, live),
        })

    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html"]))
    env.filters["num"] = _fmt_num
    env.filters["signed"] = lambda v, nd=3: "–" if _isnan(v) else f"{float(v):+.{nd}f}"
    env.filters["pct"] = lambda v: "–" if v is None or _isnan(v) else f"{100 * float(v):.0f}%"
    tpl = env.get_template("report.html.j2")
    run_date = max(e["as_of_session"] for e in exchanges)
    archive = out_dir / "archive"
    dates = sorted({p.name for p in archive.iterdir() if p.is_dir()} | {run_date}, reverse=True) \
        if archive.exists() else [run_date]

    def render(prefix: str, current: str) -> str:
        return tpl.render(
            generated_utc=snap["generated_utc"], note=snap["note"], exchanges=exchanges,
            version=__version__, mode=mode, lookback=universe.lookback_days,
            prefix=prefix, archive_dates=dates, current=current, repo_url=REPO_URL,
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "plotly.min.js").write_text(get_plotlyjs(), encoding="utf-8")
    day_dir = archive / run_date
    day_dir.mkdir(parents=True, exist_ok=True)
    (day_dir / "index.html").write_text(render("../../", run_date), encoding="utf-8")
    out = out_dir / "index.html"
    out.write_text(render("", "latest"), encoding="utf-8")
    return out


def _with_hit(row: dict) -> dict:
    """Add 'hit' (True/False/None) and 'err_pct' for a checked live prediction."""
    r = dict(row)
    r["hit"], r["err_pct"] = None, None
    if r.get("actual_close"):
        actual, prev = float(r["actual_close"]), float(r["asof_close"])
        pred = float(r["pred_close"])
        r["err_pct"] = 100 * (pred - actual) / actual
        moved = (actual > prev) - (actual < prev)
        call = {"up": 1, "down": -1}.get(r["pred_direction"])
        r["hit"] = None if call is None or moved == 0 else call == moved
    return r


def summarize(rows: list[dict], live: list[dict]) -> dict:
    """Headline numbers for the tiles at the top of an exchange tab."""
    count = lambda key, val: sum(1 for r in rows if key(r) == val)  # noqa: E731
    checked = [x for x in live if x["hit"] is not None]
    by_model: dict[str, list[bool]] = {}
    for x in checked:
        by_model.setdefault(x["model"], []).append(x["hit"])
    best = max(by_model.items(), key=lambda kv: (sum(kv[1]) / len(kv[1]), len(kv[1])),
               default=None)
    top = max(rows, key=lambda r: r["mentions_window"]) if rows else None
    return {
        "bullish": count(lambda r: r["direction"], "Bullish"),
        "bearish": count(lambda r: r["direction"], "Bearish"),
        "neutral": count(lambda r: r["direction"], "Neutral"),
        "long": count(lambda r: r["position"]["action"], "Long"),
        "short": count(lambda r: r["position"]["action"], "Short / avoid"),
        "flat": count(lambda r: r["position"]["action"], "Flat"),
        "top": top,
        "checked": len(checked),
        "best_model": None if best is None else
        {"model": best[0], "hit_rate": sum(best[1]) / len(best[1]), "n": len(best[1])},
    }


def _isnan(v) -> bool:
    try:
        return math.isnan(float(v))
    except (TypeError, ValueError):
        return True


def _fmt_num(v, nd: int = 2) -> str:
    """Thousands separators; fewer decimals for large (KRW) prices; '–' if missing."""
    if v is None or v == "" or _isnan(v):
        return "–"
    x = float(v)
    if abs(x) >= 10000:
        nd = 0
    return f"{x:,.{nd}f}"
