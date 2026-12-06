"""The Qdrant collection (D13) against qdrant-client's in-process mode: same API, no server, no payload indexes
(tests/integration/test_index_qdrant.py runs the same flow against the real server)."""

import abo
import numpy as np
import pytest
from qdrant_client import QdrantClient

from catalog import encoders, index, vectors


def catalog(n=60, dim=8):
    items = [
        abo.Item(
            f"B{k:04d}",
            f"i{k}",
            f"{k:02x}/{k:08x}.jpg",
            200,
            256,
            ("CHAIR", "SHOES", "RUG")[k % 3],
            "Red" if k % 4 == 0 else "",
            "Acme" if k % 2 else "",
            f"item {k}",
        )
        for k in range(n)
    ]
    fake = encoders.FakeEncoder(dim=dim)
    embeddings = vectors.Embeddings(
        [i.item_id for i in items],
        fake.embed_images([i.path.encode() for i in items]),
        fake.embed_texts([i.item_name for i in items]),
        {},
    )
    return items, embeddings


@pytest.fixture
def client():
    local = QdrantClient(":memory:")
    yield local
    local.close()


def test_point_ids_are_fixed_uuid5s():
    # Changing the namespace or the "item:" prefix would re-key every point: these values are part of the index
    assert str(index.NAMESPACE) == "692c66b4-36ed-58c3-a355-413dfbde73a0"
    assert index.point_id("B0001") == index.point_id("B0001")
    assert index.point_id("B0001") != index.point_id("B0002")
    assert index.point_id("B07B4FMYQN") == "c22870a0-02db-5c02-abdd-2e7725f96e1f"


def test_collection_names_carry_model_and_version():
    assert index.collection_name("siglip2-b16-256", 1) == "catalog-siglip2-b16-256-v1"


def test_payload_lowercases_colour_and_leaves_out_empty_fields():
    item = abo.Item("B1", "i1", "8c/8ccb5859.jpg", 200, 256, "CHAIR", "Dark Blue", "", "Oak chair")
    assert index.payload(item) == {
        "item_id": "B1",
        "image_id": "i1",
        "path": "8c/8ccb5859.jpg",
        "width": 200,
        "height": 256,
        "product_type": "CHAIR",
        "item_name": "Oak chair",
        "color": "dark blue",
    }


def test_index_twice_is_an_upsert_not_a_duplicate(client):
    items, embeddings = catalog()
    first = index.index(client, "catalog-fake-v1", "catalog", items, embeddings, report=lambda _: None)
    assert first == {"collection": "created", "before": 0, "upserted": 60, "after": 60, "alias": "created"}
    second = index.index(client, "catalog-fake-v1", "catalog", items, embeddings, report=lambda _: None)
    assert second == {"collection": "exists", "before": 60, "upserted": 60, "after": 60, "alias": "unchanged"}


def test_the_alias_moves_to_a_new_version(client):
    items, embeddings = catalog()
    index.index(client, "catalog-fake-v1", "catalog", items, embeddings, report=lambda _: None)
    run = index.index(client, "catalog-fake-v2", "catalog", items[:30], _first(embeddings, 30), report=lambda _: None)
    assert run["alias"] == "moved"
    assert index.count(client, "catalog") == 30
    assert index.count(client, "catalog-fake-v1") == 60  # the old version stays until someone deletes it


def _first(embeddings, n):
    return vectors.Embeddings(embeddings.item_ids[:n], embeddings.image[:n], embeddings.title[:n], {})


def test_a_collection_with_other_settings_is_refused(client):
    items, embeddings = catalog(dim=8)
    index.index(client, "catalog-fake-v1", "catalog", items, embeddings, report=lambda _: None)
    with pytest.raises(ValueError, match="raise INDEX_VERSION"):
        index.ensure_collection(client, "catalog-fake-v1", 16)


def test_embeddings_for_other_items_are_refused(client):
    items, embeddings = catalog()
    with pytest.raises(ValueError, match="list different items"):
        index.points(list(reversed(items)), embeddings)


def test_filters_and_search(client):
    items, embeddings = catalog()
    index.index(client, "catalog-fake-v1", "catalog", items, embeddings, report=lambda _: None)
    assert index.count(client, "catalog-fake-v1", product_type="SHOES") == 20
    assert index.count(client, "catalog-fake-v1", color="red") == 15
    assert index.count(client, "catalog-fake-v1", color="Red") == 0  # stored lower-case
    hit = client.query_points("catalog", query=embeddings.title[7].tolist(), using="title", limit=1).points[0]
    assert hit.payload["item_id"] == "B0007" and hit.score > 0.9999


def test_verify_passes_apart_from_payload_indexes_in_local_mode(client):
    items, embeddings = catalog()
    index.index(client, "catalog-fake-v1", "catalog", items, embeddings, report=lambda _: None)
    results = index.verify(client, "catalog-fake-v1", "catalog", items, embeddings, sample=10)
    failed = [text for ok, text in results if not ok]
    # in-process mode keeps no payload schema (it does run BM25 text queries: tests/unit/test_hybrid.py)
    assert failed == ["keyword payload indexes: none", "text index with BM25 scoring on item_name"]
    assert "image: search finds it first for 10/10" in [text for _, text in results]


def test_verify_notices_a_missing_point(client):
    items, embeddings = catalog()
    index.index(client, "catalog-fake-v1", "catalog", items, embeddings, report=lambda _: None)
    client.delete("catalog-fake-v1", points_selector=[index.point_id("B0003")])
    failed = [text for ok, text in index.verify(client, "catalog-fake-v1", "catalog", items, embeddings) if not ok]
    assert "points: 59 (slice rows: 60)" in failed
    assert "per product_type counts match the slice: 2/3" in failed


def test_vectors_are_stored_as_given(client):
    items, embeddings = catalog()
    index.index(client, "catalog-fake-v1", "catalog", items, embeddings, report=lambda _: None)
    [record] = client.retrieve("catalog-fake-v1", ids=[index.point_id("B0011")], with_vectors=True)
    assert np.allclose(record.vector["image"], embeddings.image[11], atol=1e-6)
