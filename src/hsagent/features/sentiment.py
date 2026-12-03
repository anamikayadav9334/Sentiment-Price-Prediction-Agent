"""Multilingual sentiment (local XLM-R, no paid LLM) + a small finance-slang lexicon.

score = p(pos) - p(neg), in [-1, 1]. The lexicon nudges the model score for
retail slang it often misses (PROJECT_PLAN.md §12). Scores are cached by text
hash so the same text is never scored twice.
"""

import hashlib
import re
from collections.abc import Callable, Sequence
from functools import lru_cache
from pathlib import Path

import pandas as pd

MODEL_ID = "cardiffnlp/twitter-xlm-roberta-base-sentiment"
# Pinned commit that includes model.safetensors (HF auto-conversion, refs/pr/15), so
# only one 1.1 GB weights file is ever downloaded, and results are reproducible.
MODEL_REVISION = "48de035c693d1ae475bcf32c71d5b0f2588c160a"
MAX_CHARS = 1000  # long channel posts: the opening carries the headline
LEXICON_STEP = 0.15
LEXICON_MAX_HITS = 2

# Cantonese / Chinese retail slang and plain market verbs.
BULLISH = [
    "上車", "抄底", "起飛", "爆升", "大升", "急升", "飆升", "創新高", "新高", "看好", "唱好",
    "買入", "增持", "升穿", "突破", "反彈",
    # Korean
    "떡상", "가즈아", "급등", "상승", "신고가", "매수", "호재", "강세", "반등", "돌파", "상향",
]
BEARISH = [
    "割韭菜", "插水", "爆煲", "大跌", "急跌", "暴跌", "新低", "看淡", "唱淡", "沽出", "減持",
    "跌穿", "斬倉", "蝕",
    # Korean
    "떡락", "급락", "하락", "손절", "매도", "악재", "약세", "신저가", "하향", "폭락",
]
_BULL = re.compile("|".join(map(re.escape, BULLISH)))
_BEAR = re.compile("|".join(map(re.escape, BEARISH)))

Scorer = Callable[[list[str]], list[tuple[float, float, float]]]


def text_key(text: str) -> str:
    """Stable cache key for a text."""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def lexicon_hits(text: str) -> int:
    """(# bullish - # bearish) slang hits, capped to ±LEXICON_MAX_HITS."""
    n = len(_BULL.findall(text)) - len(_BEAR.findall(text))
    return max(-LEXICON_MAX_HITS, min(LEXICON_MAX_HITS, n))


def combine(p_neg: float, p_pos: float, hits: int) -> float:
    """Model score plus lexicon nudge, clipped to [-1, 1]."""
    return max(-1.0, min(1.0, (p_pos - p_neg) + LEXICON_STEP * hits))


@lru_cache(maxsize=1)
def _pipeline():  # pragma: no cover - needs the 1.1 GB model
    from transformers import pipeline

    return pipeline("text-classification", model=MODEL_ID, revision=MODEL_REVISION,
                    top_k=None, device="cpu")


def model_scorer(texts: list[str], batch_size: int = 16) -> list[tuple[float, float, float]]:
    """(p_neg, p_neu, p_pos) per text from the local XLM-R model."""
    clf = _pipeline()
    out = []
    for res in clf([t[:MAX_CHARS] for t in texts], batch_size=batch_size, truncation=True,
                   max_length=256):
        d = {r["label"].lower(): float(r["score"]) for r in res}
        out.append((d.get("negative", 0.0), d.get("neutral", 0.0), d.get("positive", 0.0)))
    return out


def score_texts(
    texts: Sequence[str], cache_path: Path | None = None, scorer: Scorer = model_scorer
) -> pd.DataFrame:
    """Score texts, reusing and updating a parquet cache keyed by text hash.

    Returns one row per input text (same order): key, p_neg, p_neu, p_pos,
    lexicon, score.
    """
    keys = [text_key(t) for t in texts]
    cache = (
        pd.read_parquet(cache_path) if cache_path and cache_path.exists()
        else pd.DataFrame(columns=["key", "p_neg", "p_neu", "p_pos"])
    )
    known = set(cache["key"])
    todo = {k: t for k, t in zip(keys, texts, strict=True) if k not in known}
    if todo:
        probs = scorer(list(todo.values()))
        new = pd.DataFrame(
            [(k, *p) for k, p in zip(todo, probs, strict=True)],
            columns=["key", "p_neg", "p_neu", "p_pos"],
        )
        cache = new if cache.empty else pd.concat([cache, new], ignore_index=True)
        if cache_path:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache.to_parquet(cache_path, index=False)

    df = pd.DataFrame({"key": keys}).merge(cache.drop_duplicates("key"), on="key", how="left")
    df["lexicon"] = [lexicon_hits(t) for t in texts]
    df["score"] = [
        combine(n, p, h) for n, p, h in zip(df["p_neg"], df["p_pos"], df["lexicon"], strict=True)
    ]
    return df
