# Apify actors & external APIs (for reproduction)

Filled in during P2. One row per actor actually used.

| Source | Actor ID | Store / custom | Input JSON | Cap (`maxItems` / charge cap) | Cost note |
|---|---|---|---|---|---|
| LIHKG | _tbd_ | Store | | | |
| AAStocks | _tbd_ | | | | |
| Naver 종목토론실 | _tbd_ | custom (`actors/naver-board`) | | | |
| Daum | _tbd_ | custom (`actors/daum-board`) | | | |

## Exa
- Call: `Exa.search(query, num_results=10, category="news", start_published_date=now−10d, end_published_date=now, contents={"highlights": {"num_sentences": 3}})` (exa-py 2.28; `search_and_contents` is deprecated, ADR-020).
- Query per ticker: `"{name} ({code}) stock news"`, e.g. `"Tencent (0700) stock news"`.
- Volume: 10 tickers × 1 search per run = 10 searches/day. Cached in `data/raw/{date}/news_exa_{HK|KR}.jsonl`.
