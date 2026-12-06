"""The retrieval metrics (D24, D31) on hand-worked cases: every number here was computed by hand first."""

import math

import pytest

from catalog import metrics


def test_recall_counts_the_relevant_found_in_the_first_k():
    assert metrics.recall_at_k(["a", "b", "c"], {"c"}, k=3) == 1.0
    assert metrics.recall_at_k(["a", "b", "c"], {"c"}, k=2) == 0.0  # found at rank 3: outside k
    assert metrics.recall_at_k(["a", "b", "c", "d"], {"a", "d", "x"}, k=4) == pytest.approx(2 / 3)


def test_recall_is_out_of_at_most_k():
    relevant = {f"r{n}" for n in range(15)}
    assert metrics.recall_at_k([f"r{n}" for n in range(10)], relevant, k=10) == 1.0  # 10 of 15, but only 10 fit


def test_recall_needs_a_relevant_item():
    with pytest.raises(ValueError):
        metrics.recall_at_k(["a"], set())


def test_reciprocal_rank_is_one_over_the_first_relevant_rank():
    assert metrics.reciprocal_rank(["x", "a", "b"], {"a", "b"}) == 0.5
    assert metrics.reciprocal_rank(["a"], {"a"}) == 1.0
    assert metrics.reciprocal_rank(["x", "y", "a"], {"a"}, k=2) == 0.0  # rank 3 is outside k


def test_dcg_uses_exponential_gain_and_log_discount():
    assert metrics.dcg([2, 0, 1]) == pytest.approx(3 / 1 + 0 + 1 / 2)  # log2(2) = 1, log2(4) = 2
    assert metrics.dcg([1, 1]) == pytest.approx(1 + 1 / math.log2(3))


def test_ndcg_ideal_comes_from_every_judgement():
    judged = {"a": 2, "b": 1, "c": 0, "d": 2}
    # retrieved a, c, b: DCG 3 + 0 + 1/2 = 3.5; ideal 2, 2, 1: 3 + 3/log2(3) + 1/2
    ideal = 3 + 3 / math.log2(3) + 0.5
    assert metrics.ndcg_at_k(["a", "c", "b"], judged, k=3) == pytest.approx(3.5 / ideal)
    assert metrics.ndcg_at_k(["a", "d", "b"], judged, k=3) == pytest.approx(1.0)


def test_ndcg_counts_unjudged_items_as_zero_and_stops_at_k():
    judged = {"a": 2}
    assert metrics.ndcg_at_k(["new", "a"], judged, k=2) == pytest.approx((3 / math.log2(3)) / 3)
    assert metrics.ndcg_at_k(["new", "a"], judged, k=1) == 0.0


def test_ndcg_needs_a_relevant_judgement():
    with pytest.raises(ValueError):
        metrics.ndcg_at_k(["a"], {"a": 0})


def test_judged_share_of_the_first_k():
    assert metrics.judged_at_k(["a", "b", "c", "d"], {"a": 0, "c": 2}, k=4) == 0.5
    assert metrics.judged_at_k([], {}, k=10) == 1.0


def test_overlap_with_the_exact_result_counts_ties():
    exact = [0.9, 0.8, 0.7]
    assert metrics.overlap_at_k([0.9, 0.8, 0.1], exact, k=3) == pytest.approx(2 / 3)
    assert metrics.overlap_at_k([0.8, 0.9, 0.7], exact, k=3) == 1.0  # order doesn't matter
    assert metrics.overlap_at_k([0.9, 0.7, 0.7], exact, k=3) == 1.0  # another item tied with the 3rd is as right
    assert metrics.overlap_at_k([0.9, 0.8, 0.69], exact, k=3) == pytest.approx(2 / 3)


def test_mean_and_nearest_rank_percentile():
    assert metrics.mean([1, 2, 3, 6]) == 3
    values = list(range(1, 21))  # 1..20
    assert metrics.percentile(values, 0.95) == 19
    assert metrics.percentile(values, 0.5) == 11
    with pytest.raises(ValueError):
        metrics.mean([])
