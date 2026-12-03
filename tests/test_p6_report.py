"""Offline tests for P6: the HTML report builds from the committed sample."""

import re

from hsagent.config import DATA_DIR, load_universe
from hsagent.report.build import _fmt_num, _sent_color, build_report

SAMPLE = DATA_DIR / "sample"


def test_sent_color_diverging() -> None:
    assert _sent_color(None) == "#bdbdbd"
    assert _sent_color(0.0) == "#bdbdbd"  # neutral = grey midpoint
    assert _sent_color(1.0) == "#1b64be"  # clipped to the positive pole
    assert _sent_color(-1.0) == "#d64041"
    assert _sent_color(float("nan")) == "#bdbdbd"


def test_fmt_num() -> None:
    assert _fmt_num(1337000.0) == "1,337,000"  # KRW: no decimals
    assert _fmt_num(24.437) == "24.44"
    assert _fmt_num(None) == "–" and _fmt_num("") == "–" and _fmt_num(float("nan")) == "–"


def test_report_builds_from_sample(tmp_path) -> None:
    out = build_report(load_universe(), SAMPLE, tmp_path, mode="offline")
    html = out.read_text(encoding="utf-8")
    assert (tmp_path / "plotly.min.js").stat().st_size > 1_000_000  # works offline
    assert '<script src="plotly.min.js"></script>' in html
    assert "Data as of" in html and "offline sample data" in html
    assert 'id="panel-HK"' in html and 'id="panel-KR"' in html
    assert "not investment advice" in html
    for code in ("0700", "9988", "005930", "035720"):
        assert f'id="t-HK-{code}"' in html or f'id="t-KR-{code}"' in html
    assert "Live prediction log" in html and "walk-forward" in html
    text = re.sub(r"<script.*?</script>", "", html, flags=re.S)  # ignore plotly JSON
    assert "nan" not in re.sub(r"<[^>]+>", " ", text).lower().split()
