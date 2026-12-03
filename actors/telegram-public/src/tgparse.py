"""Parse Telegram's public channel preview pages (https://t.me/s/<channel>).

Pure stdlib, no network: used by the Apify actor and by the local tests.
"""

import html
import re
from datetime import datetime

_WRAP = re.compile(r'<div class="tgme_widget_message_wrap')
_POST = re.compile(r'data-post="([^"/]+)/(\d+)"')
_TIME = re.compile(r'<time[^>]*datetime="([^"]+)"')
_TEXT = re.compile(
    r'<div class="tgme_widget_message_text[^"]*js-message_text[^"]*"[^>]*>(.*?)</div>', re.S
)
_VIEWS = re.compile(r'tgme_widget_message_views">([^<]+)<')
_SUBS = re.compile(
    r'counter_value">([^<]+)</span>\s*<span class="counter_type">subscribers'
)
_SUBS_EXTRA = re.compile(r'tgme_page_extra">([\d.,\s]+[KM]?)\s*subscribers', re.I)
_TAG = re.compile(r"<[^>]+>")
_BR = re.compile(r"<br\s*/?>", re.I)


def parse_count(raw: str | None) -> int | None:
    """'1.2K' -> 1200, '3.4M' -> 3400000, '950' -> 950; junk -> None."""
    if not raw:
        return None
    s = raw.strip().replace(",", "").replace(" ", "").upper()
    mult = 1
    if s.endswith("K"):
        mult, s = 1_000, s[:-1]
    elif s.endswith("M"):
        mult, s = 1_000_000, s[:-1]
    try:
        return int(round(float(s) * mult))
    except ValueError:
        return None


def clean_text(fragment: str) -> str:
    """HTML fragment -> plain text with line breaks kept."""
    s = _BR.sub("\n", fragment)
    s = _TAG.sub("", s)
    s = html.unescape(s)
    return re.sub(r"[ \t ]+", " ", s).strip()


def parse_subscribers(page: str) -> int | None:
    """Channel subscriber count from the page header, if shown."""
    m = _SUBS.search(page) or _SUBS_EXTRA.search(page)
    return parse_count(m.group(1)) if m else None


def parse_messages(page: str) -> list[dict]:
    """All messages on one preview page, oldest first as Telegram renders them.

    Each dict: channel, msg_id, url, datetime (ISO, tz-aware), text, views.
    Messages without text (photos only, service messages) are skipped.
    """
    out: list[dict] = []
    chunks = _WRAP.split(page)[1:]
    for chunk in chunks:
        post = _POST.search(chunk)
        when = _TIME.search(chunk)
        body = _TEXT.search(chunk)
        if not (post and when and body):
            continue
        text = clean_text(body.group(1))
        if not text:
            continue
        dt = datetime.fromisoformat(when.group(1))
        views = _VIEWS.search(chunk)
        channel, msg_id = post.group(1), int(post.group(2))
        out.append(
            {
                "channel": channel,
                "msg_id": msg_id,
                "url": f"https://t.me/{channel}/{msg_id}",
                "datetime": dt.isoformat(),
                "text": text,
                "views": parse_count(views.group(1)) if views else None,
            }
        )
    return out


def page_url(channel: str, query: str | None = None, before: int | None = None) -> str:
    """Preview URL for a channel, optional in-channel search and paging cursor."""
    from urllib.parse import urlencode

    params = {}
    if query:
        params["q"] = query
    if before:
        params["before"] = str(before)
    qs = f"?{urlencode(params)}" if params else ""
    return f"https://t.me/s/{channel}{qs}"
