"""Smoke test of the local Qdrant (D6), the same checks as tests/integration/test_qdrant.py, with a readable report.

uv run --env-file .env python scripts/smoke_qdrant.py [--evidence FILE]

Checks: the probe endpoint answers without a key; the API refuses a request with no key and with a wrong key; with
the key, a throwaway collection takes three points, returns the nearest one and is deleted again.
"""

import argparse
import json
import os
import secrets
import sys
import urllib.error
import urllib.request
import warnings
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

# The key travels over plain HTTP to 127.0.0.1 only; on Azure the hop is inside the environment (D6). The client
# warns about every such connection, which would drown the report.
warnings.filterwarnings("ignore", message="Api key is used with an insecure connection")

POINTS = {1: [1.0, 0.0, 0.0, 0.0], 2: [0.0, 1.0, 0.0, 0.0], 3: [0.0, 0.0, 1.0, 0.0]}
QUERY = [0.1, 0.9, 0.0, 0.0]  # nearest: point 2


def status(url: str, key: str | None = None) -> int:
    request = urllib.request.Request(url, headers={"api-key": key} if key else {})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def server_version(url: str, key: str) -> str:
    request = urllib.request.Request(url + "/", headers={"api-key": key})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response).get("version", "?")


def roundtrip(url: str, key: str) -> tuple[int | str, list[str]]:
    """Create a 4-dimensional cosine collection, upsert POINTS, query, delete. Returns the nearest id and the
    collections left with a smoke- prefix afterwards (should be none)."""
    client = QdrantClient(url=url, api_key=key, timeout=10)
    name = f"smoke-{secrets.token_hex(4)}"
    client.create_collection(name, vectors_config=VectorParams(size=4, distance=Distance.COSINE))
    try:
        client.upsert(name, points=[PointStruct(id=i, vector=v) for i, v in POINTS.items()], wait=True)
        nearest = client.query_points(name, query=QUERY, limit=1).points[0].id
    finally:
        client.delete_collection(name)
    left = [c.name for c in client.get_collections().collections if c.name.startswith("smoke-")]
    return nearest, left


def checks(url: str, key: str) -> list[tuple[bool, str]]:
    results = []
    code = status(f"{url}/readyz")
    results.append((code == 200, f"probe /readyz without a key: {code}"))
    code = status(f"{url}/collections")
    results.append((code == 401, f"API without a key: {code} (expected 401)"))
    code = status(f"{url}/collections", "not-the-key")
    results.append((code in (401, 403), f"API with a wrong key: {code} (expected 401 or 403)"))
    code = status(f"{url}/collections", key)
    results.append((code == 200, f"API with the key: {code}"))
    if code == 200:
        results.append((True, f"server version: {server_version(url, key)}"))
        nearest, left = roundtrip(url, key)
        results.append((nearest == 2, f"throwaway collection: nearest point {nearest} (expected 2)"))
        results.append((not left, f"smoke collections left: {len(left)}"))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--evidence", type=Path, help="write the report to this file too")
    args = parser.parse_args()
    url = os.environ.get("QDRANT_URL", "http://127.0.0.1:6333").rstrip("/")
    key = os.environ.get("QDRANT_API_KEY", "")
    if len(key) < 32:
        print("FAIL QDRANT_API_KEY is missing or short: run with --env-file .env (see .env.example)")
        return 1
    try:
        results = checks(url, key)
    except (urllib.error.URLError, ConnectionError) as error:
        print(f"FAIL cannot reach Qdrant at {url}: {error} (docker compose up -d?)")
        return 1
    failed = sum(not ok for ok, _ in results)
    lines = ["# M1 Qdrant smoke (scripts/smoke_qdrant.py)"]
    lines += [f"{'OK  ' if ok else 'FAIL'} {text}" for ok, text in results]
    lines.append(f"SMOKE {'PASSED' if not failed else 'FAILED'}: {len(results) - failed}/{len(results)}")
    text = "\n".join(lines) + "\n"
    print(text, end="")
    if args.evidence:
        args.evidence.write_text(text, encoding="utf-8")
        print(f"wrote {args.evidence}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
