"""scripts/api_smoke.py's latency gates (D30): a p95 at the budget passes, one millisecond over fails."""

import api_smoke

BUDGETS = {"LATENCY_P95_TEXT_MS": "150", "LATENCY_P95_IMAGE_MS": "400", "LATENCY_P95_SIMILAR_MS": "50"}


def timings(text: float, picture: float, similar: float) -> dict[str, list[float]]:
    # nearest rank: the p95 of 20 values is the 19th smallest, of 10 values the largest
    return {"text": [10.0] * 18 + [text] * 2, "picture": [10.0] * 9 + [picture], "similar": [5.0] * 18 + [similar] * 2}


def test_at_the_budget_passes():
    checks = api_smoke.latency_gates(timings(150, 400, 50), BUDGETS)
    assert [ok for ok, _ in checks] == [True, True, True]
    assert checks[0][1] == "latency gate text: p95 150 ms (at most 150 ms)"


def test_over_the_budget_fails():
    checks = api_smoke.latency_gates(timings(151, 400, 51), BUDGETS)
    assert [ok for ok, _ in checks] == [False, True, False]


def test_the_budgets_are_in_versions_env():
    import versions

    values = versions.load()
    assert [int(values[name]) for name in BUDGETS] == [150, 400, 50]
