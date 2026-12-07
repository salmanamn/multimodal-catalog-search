"""Qdrant's two keys on the real server (D36): the read-only key reads, searches and serves the API, and is refused
any write; the read-write key does both. CI's service container, or the laptop's compose with
`uv run --env-file .env pytest -m integration` (QDRANT_API_KEY, QDRANT_READ_ONLY_API_KEY)."""

import os
import secrets

import abo
import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient
from qdrant_client import models as qm
from qdrant_client.http.exceptions import UnexpectedResponse

from catalog import encoders, index, vectors
from catalog.api.app import create_app
from catalog.api.settings import Settings

pytestmark = pytest.mark.integration

URL = os.environ.get("QDRANT_URL", "http://127.0.0.1:6333")
WRITE_KEY = os.environ.get("QDRANT_API_KEY", "")
READ_KEY = os.environ.get("QDRANT_READ_ONLY_API_KEY", "")
DIM = 16


@pytest.fixture(scope="module")
def collection():
    if len(WRITE_KEY) < 32 or len(READ_KEY) < 32:
        pytest.fail("QDRANT_API_KEY and QDRANT_READ_ONLY_API_KEY are needed (at least 32 characters each)")
    writer = QdrantClient(url=URL, api_key=WRITE_KEY, timeout=30)
    prefix = f"it-keys-{secrets.token_hex(4)}"
    items = [abo.Item(f"K{k:03d}", f"k{k}", f"{k:02x}/{k:08x}.jpg", 8, 8, "RUG", "", "", f"rug {k}") for k in range(8)]
    fake = encoders.FakeEncoder(dim=DIM)
    found = vectors.Embeddings(
        [i.item_id for i in items],
        fake.embed_images([i.image_id.encode() for i in items]),
        fake.embed_texts([i.item_name for i in items]),
        {},
    )
    index.index(writer, f"{prefix}-v1", f"{prefix}-alias", items, found, report=lambda _: None)
    yield f"{prefix}-v1", f"{prefix}-alias"
    writer.delete_collection(f"{prefix}-v1")


def test_the_read_only_key_reads(collection):
    _, alias = collection
    reader = QdrantClient(url=URL, api_key=READ_KEY, timeout=30)
    assert reader.count(alias, exact=True).count == 8
    hits = reader.query_points(alias, query=[1.0] + [0.0] * (DIM - 1), using="image", limit=3).points
    assert len(hits) == 3


@pytest.mark.parametrize("write", ["upsert", "delete", "create", "alias"])
def test_the_read_only_key_cannot_write(collection, write):
    name, alias = collection
    reader = QdrantClient(url=URL, api_key=READ_KEY, timeout=30)
    point = qm.PointStruct(id=index.point_id("X1"), vector={"image": [1.0] * DIM, "title": [1.0] * DIM}, payload={})
    calls = {
        "upsert": lambda: reader.upsert(name, points=[point], wait=True),
        "delete": lambda: reader.delete_collection(name),
        "create": lambda: reader.create_collection(f"{name}-x", vectors_config=index.vectors_config(DIM)),
        "alias": lambda: index.point_alias(reader, alias, f"{name}-x"),
    }
    with pytest.raises(UnexpectedResponse) as refused:
        calls[write]()
    assert refused.value.status_code == 403
    assert QdrantClient(url=URL, api_key=WRITE_KEY, timeout=30).count(name, exact=True).count == 8


def test_the_api_serves_with_the_read_only_key(collection):
    _, alias = collection
    env = {"QDRANT_URL": URL, "QDRANT_API_KEY": READ_KEY, "INDEX_ALIAS": alias, "ENCODER": "fake", "FAKE_DIM": str(DIM)}
    with TestClient(create_app(Settings.from_env(env))) as client:
        assert client.get("/readyz").json()["points"] == 8
        response = client.post("/v1/search/text", json={"query": "rug", "limit": 2})
        assert response.status_code == 200 and len(response.json()["results"]) == 2
        assert client.get("/v1/items/K003/similar", params={"limit": 2}).status_code == 200
