"""Retrieval metrics (D24, D31): plain functions over ranked item ids, unit-tested and broken on purpose by
scripts/tests_must_fail.py, because a wrong metric would quietly pass every gate.

- recall@k: the share of the relevant items found in the first k, out of at most k (one relevant item: hit or miss).
- MRR@k: 1 / rank of the first relevant item in the first k, else 0.
- nDCG@k: graded judgements 0/1/2, gain 2^grade - 1, discount log2(rank + 1); the ideal ranking is built from every
  judgement of the query, not only from what this ranking retrieved. Unjudged items count as 0.
- judged@k: the share of the first k that has a judgement (below 1, nDCG is a lower bound).
- overlap@k: how many of the exact search's first k the approximate search also returned (ANN recall, D29); with
  ties (identical pictures) any item scoring at least the exact k-th score counts.
"""

import math
from collections.abc import Collection, Mapping, Sequence


def recall_at_k(ranked: Sequence[str], relevant: Collection[str], k: int = 10) -> float:
    if not relevant:
        raise ValueError("recall needs at least one relevant item")
    return len(set(ranked[:k]) & set(relevant)) / min(len(relevant), k)


def reciprocal_rank(ranked: Sequence[str], relevant: Collection[str], k: int = 10) -> float:
    for rank, item in enumerate(ranked[:k], start=1):
        if item in relevant:
            return 1.0 / rank
    return 0.0


def dcg(grades: Sequence[int]) -> float:
    return sum((2**grade - 1) / math.log2(rank + 1) for rank, grade in enumerate(grades, start=1))


def ndcg_at_k(ranked: Sequence[str], judged: Mapping[str, int], k: int = 10) -> float:
    ideal = dcg(sorted(judged.values(), reverse=True)[:k])
    if ideal == 0:
        raise ValueError("nDCG needs at least one judgement above 0")
    return dcg([judged.get(item, 0) for item in ranked[:k]]) / ideal


def judged_at_k(ranked: Sequence[str], judged: Mapping[str, int], k: int = 10) -> float:
    top = ranked[:k]
    return sum(item in judged for item in top) / len(top) if top else 1.0


def overlap_at_k(approximate: Sequence[float], exact: Sequence[float], k: int = 10) -> float:
    """approximate: the exact scores of the items the approximate search returned; exact: the best k exact scores.
    Scores, not ids: an item tied with the k-th is as right as the k-th."""
    truth = sorted(exact, reverse=True)[:k]
    if not truth:
        raise ValueError("overlap needs an exact result")
    kth = truth[-1] - 1e-6
    return sum(score >= kth for score in list(approximate)[:k]) / len(truth)


def mean(values: Sequence[float]) -> float:
    if not values:
        raise ValueError("mean of nothing")
    return sum(values) / len(values)


def percentile(values: Sequence[float], fraction: float) -> float:
    """Nearest rank, as scripts/api_smoke.py reports latency."""
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))]
