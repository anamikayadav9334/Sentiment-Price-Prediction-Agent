"""Apify actor: messages from public Telegram channels via t.me/s/ preview pages.

Reads only public preview pages (no login, no Telegram API). Pages back through
each channel (optionally per search query) until messages are older than
`days`, with a polite delay between requests and hard page caps.
"""

import asyncio
import urllib.request
from datetime import UTC, datetime, timedelta

from apify import Actor

from .tgparse import page_url, parse_messages, parse_subscribers

USER_AGENT = "hsagent-telegram-public/0.1 (+https://apify.com; research, public pages only)"


def _fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", "replace")


async def fetch(url: str, retries: int = 3) -> str | None:
    """GET with small exponential backoff; None after the last failure."""
    for attempt in range(retries):
        try:
            return await asyncio.to_thread(_fetch, url)
        except Exception as e:  # report and retry
            Actor.log.warning(f"fetch failed ({attempt + 1}/{retries}) {url}: {e}")
            await asyncio.sleep(2 ** attempt)
    return None


async def scrape_stream(
    channel: str, query: str | None, since: datetime, max_pages: int, delay: float
) -> tuple[list[dict], int | None]:
    """Page back through one channel (+ optional query) until older than `since`."""
    msgs: list[dict] = []
    subs: int | None = None
    before: int | None = None
    for _ in range(max_pages):
        page = await fetch(page_url(channel, query, before))
        await asyncio.sleep(delay)
        if page is None:
            break
        if subs is None:
            subs = parse_subscribers(page)
        batch = parse_messages(page)
        if not batch:
            break
        msgs.extend(m for m in batch if datetime.fromisoformat(m["datetime"]) >= since)
        oldest = min(batch, key=lambda m: m["msg_id"])
        if datetime.fromisoformat(oldest["datetime"]) < since or oldest["msg_id"] <= 1:
            break
        before = oldest["msg_id"]
    return msgs, subs


async def main() -> None:
    async with Actor:
        inp = await Actor.get_input() or {}
        channels: list[str] = [c.strip().lstrip("@") for c in inp.get("channels", []) if c.strip()]
        queries: list[str] = [q.strip() for q in inp.get("queries", []) if q.strip()]
        days = int(inp.get("days", 10))
        max_pages = int(inp.get("maxPagesPerQuery", 5))
        max_items = int(inp.get("maxItems", 3000))
        delay = float(inp.get("delaySecs", 1.0))
        since = datetime.now(UTC) - timedelta(days=days)

        seen: dict[str, dict] = {}
        for ch in channels:
            for q in queries or [None]:
                msgs, subs = await scrape_stream(ch, q, since, max_pages, delay)
                for m in msgs:
                    item = seen.setdefault(m["url"], {**m, "subscribers": subs, "queries": []})
                    if q and q not in item["queries"]:
                        item["queries"].append(q)
                Actor.log.info(f"{ch} q={q!r}: {len(msgs)} msgs (total unique {len(seen)})")
                if len(seen) >= max_items:
                    break
            if len(seen) >= max_items:
                Actor.log.warning(f"maxItems={max_items} reached, stopping early")
                break

        items = list(seen.values())[:max_items]
        await Actor.push_data(items)
        await Actor.set_status_message(f"{len(items)} messages from {len(channels)} channels")
