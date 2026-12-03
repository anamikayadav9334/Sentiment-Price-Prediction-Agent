# Apify actors & external APIs (for reproduction)

Only **free** tools are used (ADR-021): our own Apify actor has no per-result price, so a run
only uses a little compute from the Apify free plan ($5/month credit).

| Source | Actor | Store / custom | Cap | Cost |
|---|---|---|---|---|
| Telegram public channels (HK + KR) | `<your-apify-username>/telegram-public-scraper` | custom, source in [`actors/telegram-public`](actors/telegram-public) | `maxItems` 3000, 5 pages per channel × term, 30 min timeout, 256 MB | ≈ $0.004 per exchange run |

**Deploy to your own Apify account** (no Apify CLI needed; uses `APIFY_TOKEN` from `.env`):
```bash
python -m hsagent deploy-actor
python -m hsagent ingest --what social
```

**Input JSON** (built from `config/universe.yaml`, HK example):
```json
{
  "channels": ["stockintelligencenews", "mingtak", "hongkongstocks", "stockintelligence"],
  "queries": ["騰訊", "Tencent", "阿里", "阿里巴巴", "9988", "BABA", "美團", "3690", "小米", "1810",
              "匯豐", "滙豐", "5號仔", "HSBC"],
  "days": 10, "maxPagesPerQuery": 5, "maxItems": 3000, "delaySecs": 1.5
}
```
KR channels: `faststocknews, growthresearch, stock_messenger, fastest_info1, companyreport,
meritz_tech, kisemicon`.

**What it reads:** only the public web preview `https://t.me/s/<channel>` (and `?q=` / `?before=`
for search and paging). No login, no Telegram API, no private groups. One request every 1.5 s.

**Fields:** message text, time (UTC), views, channel subscribers (used as `author_reach`).
Likes/replies are not exposed on preview pages, so they stay `null`.

## Sources considered and rejected (tested 3 Dec 2026)
| Source | Why not |
|---|---|
| Naver 종목토론실 (Store: `hgservices/naver-stock-discussion-scraper`) | Works, but paid ($0.0025/post; Samsung's newest 20 posts = 12 minutes, so 10 days ≈ $50+). `robots.txt` disallows all bots. |
| LIHKG (Store: `claude_code_reviewer/lihkg-scraper-en`) | Paid ($0.002/thread + more for replies); uses `/api_v2` paths that LIHKG's `robots.txt` disallows. |
| AAStocks | No retail comment boards; only a paid *news* actor exists. |
| Daum Finance | No Store actor; no robots.txt policy published. |
| `apify/cheerio-scraper` etc. | Free, but requires granting the actor full account access. |

## Exa
- Call: `Exa.search(query, num_results=10, category="news", start_published_date=now−10d, end_published_date=now, contents={"highlights": {"num_sentences": 3}})` (exa-py 2.28; `search_and_contents` is deprecated, ADR-020).
- Query per ticker: `"{name} ({code}) stock news"`, e.g. `"Tencent (0700) stock news"`.
- Volume: 10 tickers × 1 search per run = 10 searches/day. Cached in `data/raw/{date}/news_exa_{HK|KR}.jsonl`.
