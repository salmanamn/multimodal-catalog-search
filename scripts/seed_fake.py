"""Fake vectors for the slice into Qdrant, for CI's `containers` job (D38): the API image there has no model, so the
collection holds the fake encoder's vectors (D15) as catalog-fake-v<INDEX_VERSION> behind the alias INDEX_ALIAS.

uv run --no-sync python scripts/seed_fake.py      (QDRANT_URL, QDRANT_API_KEY: the read-write key)

Refuses when the alias already points at a real model's collection: on the laptop it would swap the served index
for noise. Picture vectors come from each item's image id, name vectors from its name; dim 768 like SigLIP2's.
"""

import os
import sys
import warnings

import abo
import embed_catalog
import versions
from qdrant_client import QdrantClient

from catalog import encoders, index, vectors

warnings.filterwarnings("ignore", message="Api key is used with an insecure connection")
FAKE_MODEL = "fake"
DIM = 768


def fake_embeddings(items: list[abo.Item], dim: int = DIM) -> vectors.Embeddings:
    fake = encoders.FakeEncoder(dim=dim)
    return vectors.Embeddings(
        [i.item_id for i in items],
        fake.embed_images([i.image_id.encode() for i in items]),
        fake.embed_texts([i.item_name for i in items]),
        {"model": FAKE_MODEL},
    )


def refusal(client: QdrantClient, alias: str) -> str | None:
    """Why seeding must not happen here, or None."""
    current = {a.alias_name: a.collection_name for a in client.get_aliases().aliases}.get(alias)
    if current is not None and not current.startswith(f"catalog-{FAKE_MODEL}-"):
        return f"the alias {alias} points at {current}, a real index: seeding is for CI's throwaway Qdrant only"
    return None


def main() -> int:
    key = os.environ.get("QDRANT_API_KEY", "")
    if len(key) < 32:
        print("FAIL QDRANT_API_KEY is missing or short (the read-write key)")
        return 1
    client = QdrantClient(url=os.environ.get("QDRANT_URL", "http://127.0.0.1:6333"), api_key=key, timeout=60)
    values = versions.load()
    alias = values["INDEX_ALIAS"]
    reason = refusal(client, alias)
    if reason:
        print(f"FAIL {reason}")
        return 1
    items = abo.read_slice(embed_catalog.SLICE)
    embeddings = fake_embeddings(items)
    name = index.collection_name(FAKE_MODEL, values["INDEX_VERSION"])
    run = index.index(client, name, alias, items, embeddings)
    checks = index.verify(client, name, alias, items, embeddings)
    for ok, text in checks:
        print(f"{'OK  ' if ok else 'FAIL'} {text}")
    failed = sum(not ok for ok, _ in checks)
    print(f"alias: {alias} -> {name} ({run['alias']})")
    print(f"SEEDED {'PASSED' if not failed else 'FAILED'}: {len(checks) - failed}/{len(checks)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
