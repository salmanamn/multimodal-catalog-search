"""Smoke test of the running search API (M3, M4) on the laptop: the real model over the real index.

uv run python scripts/api_smoke.py [--url http://127.0.0.1:8000] [--gate] [--evidence FILE]
uv run --env-file .env python scripts/api_smoke.py --gateway [--gate] [--evidence FILE]

Checks behaviour, not ranking quality (scripts/eval_search.py measures that): readiness, the shape and order of
results, the profile's default scoring (D27) and hybrid-bm25 answering, filters, a catalog picture finding its own
item against pictures (in the first 5, score at least 0.99), similar items leaving the item out, the error paths
(404, 413, 415, 422 without echoing input). Then latency with the default scoring: 20 text, 10 picture and 20
similar queries, p50 and p95; with --gate, each p95 must stay within versions.env LATENCY_P95_* (D30). Item names in
the report have `@` replaced, so the evidence stays clean (D7).

--gateway (M5, D37): through the gateway stand-in (GATEWAY_URL, default http://127.0.0.1:8080) with the
subscription key GATEWAY_KEY_PRIMARY; the API's /healthz and /readyz aren't routed there, so the first two checks
become the gateway's status endpoint answering and /readyz not being reachable. The rest is the same, latency
included: what a client of the containers sees.
"""

import argparse
import io
import os
import statistics
import sys
import time
from pathlib import Path

import abo
import httpx2
import versions

from catalog import profile

SLICE = versions.ROOT / "dataset" / "slice.csv"
IMAGES = versions.ROOT / "data" / "abo" / "images" / "small"
QUERIES = [
    "running shoes",
    "a leather handbag",
    "oak dining table",
    "grey fabric sofa",
    "phone case with flowers",
    "gold hoop earrings",
    "dog bed",
    "office chair with wheels",
    "a red rug",
    "coffee beans",
]
PROBE = "<b>not-echoed-marker</b>"
STATUS = "/status-0123456789abcdef"  # the gateway's (and APIM's) own health endpoint
KEY_HEADER = "Ocp-Apim-Subscription-Key"


def clean(text: str) -> str:
    return text.replace("@", "(at)")


def pick(items: list[abo.Item], product_type: str) -> abo.Item:
    return next(i for i in items if i.product_type == product_type)


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))]


def health_checks(client: httpx2.Client, items: list[abo.Item], gateway: bool) -> list[tuple[bool, str]]:
    """The API's /healthz and /readyz; through the gateway, its status endpoint and /readyz kept inside."""
    if gateway:
        status = client.get(STATUS)
        ready = client.get("/readyz")
        return [
            (status.status_code == 200, f"GET {STATUS} (the gateway): {status.status_code}"),
            (ready.status_code == 404, f"GET /readyz through the gateway: {ready.status_code} (not routed)"),
        ]
    health = client.get("/healthz")
    ready = client.get("/readyz")
    body = ready.json()
    return [
        (health.status_code == 200, f"GET /healthz: {health.status_code}"),
        (ready.status_code == 200 and body.get("points") == len(items), f"GET /readyz: {ready.status_code} {body}"),
    ]


def run(
    client: httpx2.Client, items: list[abo.Item], gateway: bool = False
) -> tuple[list[tuple[bool, str]], list[str]]:
    checks: list[tuple[bool, str]] = health_checks(client, items, gateway)
    notes: list[str] = []

    def check(ok: bool, text: str) -> None:
        checks.append((bool(ok), text))

    chosen = profile.load()
    response = client.post("/v1/search/text", json={"query": "grey fabric sofa", "limit": 5})
    used = response.json().get("vector")
    check(response.status_code == 200 and used == chosen.text, f"default text scoring: {used} (profile: {chosen.text})")
    response = client.post("/v1/search/text", json={"query": "grey fabric sofa", "limit": 10, "vector": "hybrid-bm25"})
    check(
        response.status_code == 200 and len(response.json().get("results", [])) == 10,
        f"hybrid-bm25: {response.status_code}, {len(response.json().get('results', []))} results",
    )

    for query in ("running shoes", "oak dining table"):
        response = client.post("/v1/search/text", json={"query": query, "limit": 10})
        results = response.json().get("results", [])
        scores = [r["score"] for r in results]
        check(
            response.status_code == 200 and len(results) == 10 and scores == sorted(scores, reverse=True),
            f"text {query!r}: {response.status_code}, {len(results)} results, scores descending",
        )
        notes.append(
            f"text {query!r} top 3: "
            + " | ".join(f"{r['product_type']}: {clean(r['item_name'])[:50]}" for r in results[:3])
        )

    response = client.post(
        "/v1/search/text", json={"query": "sofa", "limit": 20, "filters": {"product_type": ["SOFA"]}}
    )
    types = {r["product_type"] for r in response.json().get("results", [])}
    check(response.status_code == 200 and types == {"SOFA"}, f"filter product_type=SOFA: result types {sorted(types)}")
    response = client.post("/v1/search/text", json={"query": "shoes", "limit": 20, "filters": {"color": ["Black"]}})
    colours = {r.get("color") for r in response.json().get("results", [])}
    check(
        response.status_code == 200 and colours == {"black"},
        f"filter color=Black: result colours {sorted(map(str, colours))}",
    )

    item = pick(items, "CHAIR")
    picture = (IMAGES / item.path).read_bytes()
    response = client.post(
        "/v1/search/image", files={"file": ("chair.jpg", picture, "image/jpeg")}, data={"limit": "5", "vector": "image"}
    )
    results = response.json().get("results", [])
    own = next((n for n, r in enumerate(results, start=1) if r["item_id"] == item.item_id), None)
    score = results[own - 1]["score"] if own else None
    # identical pictures under other item ids would tie at 1.0, so: among the first 5, at a score of at least 0.99
    check(
        response.status_code == 200 and own is not None and score >= 0.99,
        f"picture of {item.item_id}: found at position {own} with score {score}",
    )
    response = client.get(f"/v1/items/{item.item_id}/similar", params={"limit": 10})
    ids = [r["item_id"] for r in response.json().get("results", [])]
    check(
        response.status_code == 200 and len(ids) == 10 and item.item_id not in ids,
        f"similar to {item.item_id}: 10 results without itself",
    )
    response = client.get(
        f"/v1/items/{item.item_id}/similar", params={"limit": 10, "vector": "title", "product_type": ["CHAIR"]}
    )
    types = {r["product_type"] for r in response.json().get("results", [])}
    check(response.status_code == 200 and types == {"CHAIR"}, f"similar by title, product_type=CHAIR: {sorted(types)}")

    response = client.get("/v1/items/B000NOTREAL/similar")
    check(response.status_code == 404, f"unknown item: {response.status_code}")
    big = b"\xff\xd8\xff" + b"\0" * (3 * 1024 * 1024)
    response = client.post("/v1/search/image", files={"file": ("big.jpg", big, "image/jpeg")})
    check(response.status_code == 413, f"3 MB upload: {response.status_code}")
    response = client.post("/v1/search/image", files={"file": ("a.gif", b"GIF89a" + b"\0" * 64, "image/gif")})
    check(response.status_code == 415, f"GIF upload: {response.status_code}")
    response = client.post("/v1/search/text", json={"query": PROBE, PROBE: 1, "limit": 99})
    check(
        response.status_code == 422 and "not-echoed-marker" not in response.text,
        f"bad request: {response.status_code}, input not echoed, fields {response.json().get('fields')}",
    )
    return checks, notes


def latency(client: httpx2.Client, items: list[abo.Item]) -> dict[str, list[float]]:
    timings: dict[str, list[float]] = {"text": [], "picture": [], "similar": []}

    def timed(kind: str, call) -> None:
        started = time.perf_counter()
        call().raise_for_status()
        timings[kind].append((time.perf_counter() - started) * 1000)

    for n in range(20):
        timed("text", lambda n=n: client.post("/v1/search/text", json={"query": QUERIES[n % len(QUERIES)]}))
    sample = items[:: len(items) // 10][:10]
    for item in sample:
        picture = (IMAGES / item.path).read_bytes()
        timed(
            "picture",
            lambda p=picture: client.post("/v1/search/image", files={"file": ("p.jpg", io.BytesIO(p), "image/jpeg")}),
        )
    for item in items[:: len(items) // 20][:20]:
        timed("similar", lambda i=item: client.get(f"/v1/items/{i.item_id}/similar"))
    return timings


def latency_lines(timings: dict[str, list[float]]) -> list[str]:
    lines = []
    for kind, values in timings.items():
        p50, p95 = statistics.median(values), percentile(values, 0.95)
        lines.append(f"latency {kind} (n={len(values)}): p50 {p50:.0f} ms, p95 {p95:.0f} ms")
    return lines


def latency_gates(timings: dict[str, list[float]], budgets: dict[str, str]) -> list[tuple[bool, str]]:
    names = {"text": "LATENCY_P95_TEXT_MS", "picture": "LATENCY_P95_IMAGE_MS", "similar": "LATENCY_P95_SIMILAR_MS"}
    checks = []
    for kind, name in names.items():
        p95, budget = percentile(timings[kind], 0.95), int(budgets[name])
        checks.append((p95 <= budget, f"latency gate {kind}: p95 {p95:.0f} ms (at most {budget} ms)"))
    return checks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", help="default http://127.0.0.1:8000, with --gateway GATEWAY_URL or :8080")
    parser.add_argument("--gateway", action="store_true", help="through the gateway stand-in with GATEWAY_KEY_PRIMARY")
    parser.add_argument("--gate", action="store_true", help="fail if a p95 exceeds versions.env LATENCY_P95_* (D30)")
    parser.add_argument("--evidence", type=Path, help="write the report to this file too")
    args = parser.parse_args()
    items = abo.read_slice(SLICE)
    headers = {}
    if args.gateway:
        key = os.environ.get("GATEWAY_KEY_PRIMARY", "")
        if len(key) < 32:
            print("FAIL GATEWAY_KEY_PRIMARY is missing or short: run with --env-file .env")
            return 1
        headers[KEY_HEADER] = key
        args.url = args.url or os.environ.get("GATEWAY_URL", "http://127.0.0.1:8080")
    args.url = args.url or "http://127.0.0.1:8000"
    timing_lines = ["latency: skipped (a check failed)"]
    try:
        with httpx2.Client(base_url=args.url, timeout=60, headers=headers) as client:
            checks, notes = run(client, items, gateway=args.gateway)
            if all(ok for ok, _ in checks):
                timings = latency(client, items)
                timing_lines = latency_lines(timings)
                if args.gate:
                    checks += latency_gates(timings, versions.load())
    except httpx2.TransportError as error:
        print(f"FAIL cannot reach {args.url}: {type(error).__name__} (is the API, or the lab, running?)")
        return 1
    failed = sum(not ok for ok, _ in checks)
    lines = ["# Search API smoke (scripts/api_smoke.py)"]
    lines += [f"{'OK  ' if ok else 'FAIL'} {text}" for ok, text in checks]
    lines += notes + timing_lines
    lines.append(f"API SMOKE {'PASSED' if not failed else 'FAILED'}: {len(checks) - failed}/{len(checks)}")
    text = "\n".join(lines) + "\n"
    print(text, end="")
    if args.evidence:
        args.evidence.write_text(text, encoding="utf-8")
        print(f"wrote {args.evidence}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
