"""Offline tests for P2: Telegram page parser, ticker matching and Post mapping."""

import importlib.util
import sys
from datetime import UTC, datetime, timedelta

from hsagent.config import ROOT, load_universe
from hsagent.ingest import apify_telegram as tg

_spec = importlib.util.spec_from_file_location(
    "tgparse", ROOT / "actors" / "telegram-public" / "src" / "tgparse.py"
)
tgparse = importlib.util.module_from_spec(_spec)
sys.modules["tgparse"] = tgparse
_spec.loader.exec_module(tgparse)

U = load_universe()

PAGE = """
<div class="tgme_channel_info_counter"><span class="counter_value">17.3K</span>
<span class="counter_type">subscribers</span></div>
<div class="tgme_widget_message_wrap js-widget_message_wrap">
 <div class="tgme_widget_message" data-post="hkchan/101">
  <div class="tgme_widget_message_reply"><div
   class="tgme_widget_message_text js-message_reply_text">quoted 小米</div></div>
  <div class="tgme_widget_message_text js-message_text"
   dir="auto">騰訊 (0700) 今日<b>大升</b><br/>Tencent up &amp; away</div>
  <span class="tgme_widget_message_views">1.2K</span>
  <time datetime="2026-12-02T03:04:05+00:00" class="time">03:04</time>
 </div>
</div>
<div class="tgme_widget_message_wrap js-widget_message_wrap">
 <div class="tgme_widget_message" data-post="hkchan/102">
  <div class="tgme_widget_message_photo_wrap"></div>
  <time datetime="2026-12-02T04:00:00+00:00" class="time">04:00</time>
 </div>
</div>
"""


def test_parse_count() -> None:
    assert tgparse.parse_count("1.2K") == 1200
    assert tgparse.parse_count("3.4M") == 3_400_000
    assert tgparse.parse_count("950") == 950
    assert tgparse.parse_count("") is None
    assert tgparse.parse_count("n/a") is None


def test_parse_messages_and_subscribers() -> None:
    msgs = tgparse.parse_messages(PAGE)
    assert len(msgs) == 1  # photo-only message skipped
    m = msgs[0]
    assert m["channel"] == "hkchan" and m["msg_id"] == 101
    assert m["url"] == "https://t.me/hkchan/101"
    assert m["text"] == "騰訊 (0700) 今日大升\nTencent up & away"  # reply quote not mixed in
    assert m["views"] == 1200
    assert m["datetime"] == "2026-12-02T03:04:05+00:00"
    assert tgparse.parse_subscribers(PAGE) == 17_300


def test_page_url() -> None:
    assert tgparse.page_url("abc") == "https://t.me/s/abc"
    assert tgparse.page_url("abc", "騰訊", 55) == "https://t.me/s/abc?q=%E9%A8%B0%E8%A8%8A&before=55"


def test_search_terms_drop_tags_and_short_numbers() -> None:
    terms = tg.search_terms(U.exchanges["HK"].tickers)
    assert "騰訊" in terms and "9988" in terms
    assert "700" not in terms and "$0700" not in terms
    kr = tg.search_terms(U.exchanges["KR"].tickers)
    assert "#삼성전자" not in kr and "삼성전자" in kr


def test_match_tickers_boundaries() -> None:
    m = tg.ticker_matchers(U.exchanges["HK"].tickers)
    assert tg.match_tickers("騰訊業績好過預期", m) == ["0700"]
    assert tg.match_tickers("Tencent and HSBC both up", m) == ["0700", "0005"]
    assert tg.match_tickers("目標價 7000 點", m) == []  # 700 must not match inside 7000
    assert tg.match_tickers("小米同美團", m) == ["3690", "1810"]
    assert tg.match_tickers("伊朗官員阿里·阿卜杜拉希表示", m) == []  # excluded name
    assert tg.match_tickers("阿里同伊朗阿里·某某", m) == ["9988"]  # real mention still counts
    k = tg.ticker_matchers(U.exchanges["KR"].tickers)
    assert tg.match_tickers("SK하이닉스 신고가", k) == ["000660"]
    assert tg.match_tickers("NAVER 실적", k) == ["035420"]


def test_to_posts_one_per_ticker_and_window() -> None:
    now = datetime(2026, 12, 3, 9, tzinfo=UTC)
    since = now - timedelta(days=10)
    items = [
        {"channel": "c", "msg_id": 1, "url": "u1", "datetime": "2026-12-02T00:00:00+00:00",
         "text": "騰訊 小米", "views": 10, "subscribers": 500},
        {"channel": "c", "msg_id": 2, "url": "u2", "datetime": "2026-11-01T00:00:00+00:00",
         "text": "騰訊 old", "views": 1, "subscribers": 500},
        {"channel": "c", "msg_id": 3, "url": "u3", "datetime": "2026-12-02T00:00:00+00:00",
         "text": "nothing relevant", "views": None, "subscribers": None},
    ]
    posts = tg.to_posts(items, exchange="HK", tickers=U.exchanges["HK"].tickers,
                        fetched=now, since=since)
    assert sorted(p.ticker for p in posts) == ["0700", "1810"]
    p = posts[0]
    assert p.source == "telegram" and p.post_id == "c/1" and p.author_reach == 500
    assert p.likes is None and p.replies is None  # not exposed -> None, never 0


def test_source_files_include_actor_definition() -> None:
    names = {f["name"] for f in tg.source_files()}
    assert {".actor/actor.json", ".actor/input_schema.json", "Dockerfile",
            "requirements.txt", "src/main.py", "src/tgparse.py"} <= names


def test_to_posts_drops_adverts_and_duplicates() -> None:
    now = datetime(2026, 12, 3, 9, tzinfo=UTC)
    ad = {"channel": "c", "url": "x", "text": "AI 顧問 問 騰訊 幾多錢", "views": 1,
          "subscribers": 1}
    items = [{**ad, "msg_id": i, "datetime": f"2026-12-0{i}T00:00:00+00:00"} for i in (1, 2, 3)]
    items += [
        {"channel": "c", "msg_id": 7, "url": "a", "datetime": "2026-12-02T05:00:00+00:00",
         "text": "小米 新高", "views": 5, "subscribers": 1},
        {"channel": "d", "msg_id": 8, "url": "b", "datetime": "2026-12-02T01:00:00+00:00",
         "text": "小米  新高", "views": 9, "subscribers": 2},
    ]
    posts = tg.to_posts(items, exchange="HK", tickers=U.exchanges["HK"].tickers,
                        fetched=now, since=now - timedelta(days=10))
    assert [(p.ticker, p.post_id) for p in posts] == [("1810", "d/8")]  # advert gone, earliest kept
