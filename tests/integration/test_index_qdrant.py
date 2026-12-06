"""Indexing (D13) against a running Qdrant with fake vectors: the same code path as scripts/index_catalog.py, in a
throwaway collection and alias that are deleted afterwards. CI's service container, or the laptop's compose with
`uv run --env-file .env pytest -m integration`."""

import os
import secrets

import abo
import pytest
from qdrant_client import QdrantClient

from catalog import encoders, index, vectors

pytestmark = pytest.mark.integration

URL = os.environ.get("QDRANT_URL", "http://127.0.0.1:6333")
KEY = os.environ.get("QDRANT_API_KEY", "")


def catalog(n=90):
    items = [
        abo.Item(
            f"T{k:04d}",
            f"t{k}",
            f"{k:02x}/{k:08x}.jpg",
            200,
            256,
            ("CHAIR", "SHOES", "RUG")[k % 3],
            "Red" if k % 4 == 0 else "",
            "Acme" if k % 2 else "",
            f"test item {k}",
        )
        for k in range(n)
    ]
    fake = encoders.FakeEncoder(dim=32)
    embeddings = vectors.Embeddings(
        [i.item_id for i in items],
        fake.embed_images([i.path.encode() for i in items]),
        fake.embed_texts([i.item_name for i in items]),
        {},
    )
    return items, embeddings


@pytest.fixture
def qdrant():
    if len(KEY) < 32:
        pytest.fail("QDRANT_API_KEY is missing or short (at least 32 characters)")
    client = QdrantClient(url=URL, api_key=KEY, timeout=30)
    prefix = f"it-{secrets.token_hex(4)}"
    yield client, prefix
    for alias in client.get_aliases().aliases:
        if alias.alias_name.startswith(prefix):
            client.update_collection_aliases(
                change_aliases_operations=[
                    index.qm.DeleteAliasOperation(delete_alias=index.qm.DeleteAlias(alias_name=alias.alias_name))
                ]
            )
    for collection in client.get_collections().collections:
        if collection.name.startswith(prefix):
            client.delete_collection(collection.name)
    client.close()


def run(client, name, alias, items, embeddings):
    return index.index(client, name, alias, items, embeddings, report=lambda _: None)


def test_index_verify_and_reindex(qdrant):
    client, prefix = qdrant
    items, embeddings = catalog()
    name, alias = f"{prefix}-v1", f"{prefix}-alias"
    assert run(client, name, alias, items, embeddings) == {
        "collection": "created",
        "before": 0,
        "upserted": 90,
        "after": 90,
        "alias": "created",
    }
    assert index.wait_green(client, name) == "green"
    failed = [text for ok, text in index.verify(client, name, alias, items, embeddings) if not ok]
    assert failed == []
    again = run(client, name, alias, items, embeddings)
    assert (again["before"], again["after"], again["alias"]) == (90, 90, "unchanged")


def test_payload_indexes_are_keyword(qdrant):
    client, prefix = qdrant
    items, embeddings = catalog()
    run(client, f"{prefix}-v1", f"{prefix}-alias", items, embeddings)
    schema = client.get_collection(f"{prefix}-v1").payload_schema
    assert {field: info.data_type.value for field, info in schema.items()} == {
        "product_type": "keyword",
        "color": "keyword",
        "brand": "keyword",
        "item_name": "text",  # M4: the BM25 full-text index (D26)
    }
    assert index.count(client, f"{prefix}-v1", brand="Acme") == 45


def test_alias_moves_atomically_to_a_new_version(qdrant):
    client, prefix = qdrant
    items, embeddings = catalog()
    alias = f"{prefix}-alias"
    run(client, f"{prefix}-v1", alias, items, embeddings)
    smaller = vectors.Embeddings(embeddings.item_ids[:30], embeddings.image[:30], embeddings.title[:30], {})
    assert run(client, f"{prefix}-v2", alias, items[:30], smaller)["alias"] == "moved"
    assert index.count(client, alias) == 30
    assert index.count(client, f"{prefix}-v1") == 90


def test_a_collection_with_other_settings_is_refused(qdrant):
    client, prefix = qdrant
    items, embeddings = catalog()
    run(client, f"{prefix}-v1", f"{prefix}-alias", items, embeddings)
    with pytest.raises(ValueError, match="raise INDEX_VERSION"):
        index.ensure_collection(client, f"{prefix}-v1", 64)
