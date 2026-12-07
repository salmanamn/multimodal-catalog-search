"""Load the embeddings into Qdrant (D13): collection catalog-<model>-v<INDEX_VERSION>, alias INDEX_ALIAS.

uv run --env-file .env python scripts/index_catalog.py                     create or update, then verify
uv run --env-file .env python scripts/index_catalog.py --evidence FILE     also write the summary to FILE

Reads data/embeddings/<INDEX_MODEL>.npz (scripts/embed_catalog.py) and dataset/slice.csv, and refuses a file
without its .sha256 or with another digest (D35), or made from another model, revision or slice. Running it again
upserts the same point ids: the count stays the same. In the lab it also runs as the ingest job's second step, the
`ingest-index` service (docker-compose.yml, D35).
"""

import argparse
import os
import sys
import warnings
from pathlib import Path

import abo
import embed_catalog
import versions
from qdrant_client import QdrantClient

from catalog import index, manifest, vectors

# The key crosses plain HTTP to 127.0.0.1 only (D6); the client would warn on every call
warnings.filterwarnings("ignore", message="Api key is used with an insecure connection")


def stale(meta: dict, pinned: manifest.Manifest, slice_sha256: str) -> list[str]:
    wanted = {"model": pinned.id, "revision": pinned.revision, "slice_sha256": slice_sha256}
    return [f"{k} is {meta.get(k)!r}, expected {v!r}" for k, v in wanted.items() if meta.get(k) != v]


def summary(
    name: str, alias: str, run: dict, checks: list[tuple[bool, str]], status: str, meta: dict, file: str = ""
) -> str:
    lines = [
        "# Index (scripts/index_catalog.py)",
        f"embeddings: {meta['model']} at {meta['revision']}, slice sha256 {meta['slice_sha256']}",
        *([f"file: {file} (matches its .sha256)"] if file else []),
        f"collection: {name} ({run['collection']}); named vectors image + title, cosine, in RAM",
        f"points before: {run['before']}, upserted: {run['upserted']}, after: {run['after']}",
        f"alias: {alias} -> {name} ({run['alias']})"
        if run["alias"] != "not touched"
        else f"alias: {alias} not touched",
        f"optimiser status: {status}",
    ]
    lines += [f"{'OK  ' if ok else 'FAIL'} {text}" for ok, text in checks]
    failed = sum(not ok for ok, _ in checks)
    lines.append(f"INDEX {'PASSED' if not failed else 'FAILED'}: {len(checks) - failed}/{len(checks)}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", help="model id with a manifest (default: versions.env INDEX_MODEL)")
    parser.add_argument("--no-alias", action="store_true", help="leave the alias alone (the A/B challenger, D25)")
    parser.add_argument("--evidence", type=Path, help="write the summary to this file too")
    args = parser.parse_args()
    values = versions.load()
    pinned = manifest.load(args.model or values["INDEX_MODEL"])
    source = vectors.path_for(pinned.id)
    if not source.is_file():
        print(f"FAIL {source.relative_to(versions.ROOT)} is missing: run scripts/embed_catalog.py")
        return 1
    try:
        embeddings, digest = vectors.load_checked(source)
    except ValueError as error:
        print(f"FAIL {error}")
        return 1
    problems = stale(embeddings.meta, pinned, embed_catalog.slice_sha256())
    if problems:
        print("FAIL the embeddings file is stale: " + "; ".join(problems) + " (run scripts/embed_catalog.py)")
        return 1
    key = os.environ.get("QDRANT_API_KEY", "")
    if len(key) < 32:
        print("FAIL QDRANT_API_KEY is missing or short: run with --env-file .env (see .env.example)")
        return 1
    client = QdrantClient(url=os.environ.get("QDRANT_URL", "http://127.0.0.1:6333"), api_key=key, timeout=60)
    items = abo.read_slice(embed_catalog.SLICE)
    name = index.collection_name(pinned.id, values["INDEX_VERSION"])
    alias = values["INDEX_ALIAS"]
    run = index.index(client, name, None if args.no_alias else alias, items, embeddings)
    status = index.wait_green(client, name)
    checks = index.verify(client, name, name if args.no_alias else alias, items, embeddings)
    text = summary(name, alias, run, checks, status, embeddings.meta, f"{source.name} sha256 {digest}")
    print(text, end="")
    if args.evidence:
        args.evidence.write_text(text, encoding="utf-8")
        print(f"wrote {args.evidence}")
    return 0 if all(ok for ok, _ in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
