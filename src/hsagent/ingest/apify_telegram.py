"""Telegram public channels via our own Apify actor (actors/telegram-public).

Free: the actor has no per-result price, so a run only uses a little compute
from the Apify free plan. It reads public t.me/s/ preview pages only.
"""

import json
import os
import re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from hsagent.config import ROOT, ExchangeCode, TickerCfg, Universe
from hsagent.ingest.cache import raw_path, write_jsonl
from hsagent.schemas import Post

ACTOR_DIR = ROOT / "actors" / "telegram-public"
SOURCE = "telegram"
_ASCII = re.compile(r"^[A-Za-z0-9 .&-]+$")


class MissingTokenError(RuntimeError):
    """APIFY_TOKEN is not set."""


def make_client() -> Any:
    """Apify client from APIFY_TOKEN (loaded from .env, never printed)."""
    from apify_client import ApifyClient

    load_dotenv(ROOT / ".env")
    token = os.environ.get("APIFY_TOKEN", "").strip()
    if not token:
        raise MissingTokenError("APIFY_TOKEN is not set. Add it to .env (see .env.example).")
    return ApifyClient(token)


# --- deploy ---------------------------------------------------------------

def source_files(actor_dir: Path = ACTOR_DIR) -> list[dict[str, str]]:
    """Every text file of the actor, in the shape the Apify API expects."""
    files = []
    for p in sorted(actor_dir.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            files.append(
                {"name": p.relative_to(actor_dir).as_posix(), "format": "TEXT",
                 "content": p.read_text(encoding="utf-8")}
            )
    return files


def deploy(client: Any, name: str, version: str = "0.1") -> str:
    """Create or update the actor from local source files and build it.

    Returns the actor ID as ``username/name``. Raises if the build fails.
    """
    username = client.user().get().username
    actor_id = f"{username}/{name}"
    ver = {"versionNumber": version, "sourceType": "SOURCE_FILES", "buildTag": "latest",
           "sourceFiles": source_files()}
    if client.actor(actor_id).get() is None:
        client.actors().create(
            name=name, title="Telegram public channel messages (t.me/s)", versions=[ver],
            default_run_memory_mbytes=256, is_public=False,
        )
    else:
        client.actor(actor_id).update(versions=[ver])
    build = client.actor(actor_id).build(version_number=version, wait_for_finish=60)
    build = client.build(build.id).wait_for_finish() or build
    if build.status != "SUCCEEDED":
        raise RuntimeError(f"actor build {build.id} finished with status {build.status}")
    return actor_id


# --- terms & ticker matching ----------------------------------------------

def search_terms(tickers: list[TickerCfg]) -> list[str]:
    """In-channel search terms: drop $/# tags and short bare numbers (too noisy)."""
    out: list[str] = []
    for t in tickers:
        for term in t.terms:
            if term.startswith(("$", "#")):
                continue
            if term.isdigit() and len(term) < 4:
                continue
            if term not in out:
                out.append(term)
    return out


def _term_pattern(term: str) -> re.Pattern[str]:
    term = term.lstrip("$#")
    esc = re.escape(term)
    if _ASCII.match(term):  # latin / numbers: whole-token match, case-insensitive
        return re.compile(rf"(?<![A-Za-z0-9]){esc}(?![A-Za-z0-9])", re.I)
    return re.compile(esc)  # CJK / Hangul: substring


Matcher = tuple[list[re.Pattern[str]], list[str]]


def ticker_matchers(tickers: list[TickerCfg]) -> dict[str, Matcher]:
    """ticker code -> (term patterns incl. the code itself, exclude phrases)."""
    return {
        t.code: ([_term_pattern(x) for x in dict.fromkeys([*t.terms, t.code])], t.exclude)
        for t in tickers
    }


def match_tickers(text: str, matchers: dict[str, Matcher]) -> list[str]:
    """Ticker codes whose terms appear in the text (after removing exclude phrases)."""
    out = []
    for code, (pats, exclude) in matchers.items():
        t = text
        for phrase in exclude:
            t = t.replace(phrase, " ")
        if any(p.search(t) for p in pats):
            out.append(code)
    return out


# --- mapping --------------------------------------------------------------

SPAM_REPEATS = 3


def _norm(text: str) -> str:
    """Whitespace-free prefix used to spot repeated or duplicate messages."""
    return re.sub(r"\s+", "", text)[:200]


def to_posts(
    items: list[dict], *, exchange: ExchangeCode, tickers: list[TickerCfg], fetched: datetime,
    since: datetime,
) -> list[Post]:
    """One Post per (message, matched ticker).

    Dropped: messages outside [since, fetched], messages matching no ticker,
    repeated broadcasts (same text >= SPAM_REPEATS times, i.e. adverts), and
    duplicate texts (earliest copy kept).
    """
    matchers = ticker_matchers(tickers)
    repeats = Counter(_norm(it.get("text") or "") for it in items)
    seen: set[tuple[str, str]] = set()
    posts: list[Post] = []
    for it in sorted(items, key=lambda x: x["datetime"]):
        created = datetime.fromisoformat(it["datetime"])
        if created < since or created > fetched:
            continue
        key = _norm(it.get("text") or "")
        if repeats[key] >= SPAM_REPEATS:
            continue
        for code in match_tickers(it.get("text") or "", matchers):
            if (code, key) in seen:
                continue
            seen.add((code, key))
            posts.append(
                Post(
                    source=SOURCE, exchange=exchange, ticker=code,
                    post_id=f"{it['channel']}/{it['msg_id']}", url=it.get("url"),
                    text=it["text"], author_id=it["channel"], created_utc=created,
                    views=it.get("views"), author_reach=it.get("subscribers"),
                    fetched_utc=fetched,
                )
            )
    return posts


# --- run ------------------------------------------------------------------

def run_actor(client: Any, actor_id: str, run_input: dict, *, max_items: int,
              timeout_min: int, memory_mb: int) -> list[dict]:
    """Run the actor with hard caps and return its dataset items."""
    run = client.actor(actor_id).call(
        run_input=run_input, max_items=max_items, memory_mbytes=memory_mb,
        run_timeout=timedelta(minutes=timeout_min), logger=None,
    )
    if run is None or run.status != "SUCCEEDED":
        raise RuntimeError(f"actor run ended with status {getattr(run, 'status', None)}")
    return list(client.dataset(run.default_dataset_id).iterate_items())


def fetch_exchange_posts(
    universe: Universe,
    exchange: ExchangeCode,
    *,
    data_dir: Path,
    now_utc: datetime,
    refresh: bool = False,
    client: Any = None,
) -> list[Post]:
    """Telegram posts for one exchange, cached in data/raw/{date}/.

    The raw actor output is cached; posts are always re-mapped from it, so
    changes to tickers/terms in the config apply without re-scraping.
    """
    posts_path = raw_path(data_dir, now_utc.date(), f"posts_{SOURCE}_{exchange}")
    raw_file = posts_path.with_name(f"raw_{SOURCE}_{exchange}.json")

    tg = universe.telegram
    ex = universe.exchanges[exchange]
    if raw_file.exists() and not refresh:
        items = json.loads(raw_file.read_text(encoding="utf-8"))
    else:
        client = client or make_client()
        actor_id = f"{client.user().get().username}/{tg.actor_name}"
        run_input = {
            "channels": ex.telegram_channels, "queries": search_terms(ex.tickers),
            "days": universe.lookback_days, "maxPagesPerQuery": tg.max_pages_per_query,
            "maxItems": tg.max_items, "delaySecs": tg.delay_secs,
        }
        items = run_actor(client, actor_id, run_input, max_items=tg.max_items,
                          timeout_min=tg.timeout_min, memory_mb=tg.memory_mb)
        raw_file.parent.mkdir(parents=True, exist_ok=True)
        raw_file.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")

    since = now_utc - timedelta(days=universe.lookback_days)
    posts = to_posts(items, exchange=exchange, tickers=ex.tickers, fetched=now_utc, since=since)
    write_jsonl(posts_path, posts)
    return posts

