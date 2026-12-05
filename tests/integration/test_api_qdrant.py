"""The search API against a running Qdrant (D21): fake encoder, a throwaway collection behind a throwaway alias,
real payload indexes and filters. CI's service container, or the laptop's compose with
`uv run --env-file .env pytest -m integration`."""

import io
import os
import secrets

import abo
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from qdrant_client import QdrantClient

from catalog import encoders, index, vectors
from catalog.api.app import create_app
from catalog.api.settings import Settings

pytestmark = pytest.mark.integration

KEY = os.environ.get("QDRANT_API_KEY", "")
URL = os.environ.get("QDRANT_URL", "http://127.0.0.1:6333")
DIM = 32


def picture(k: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), (k * 7 % 256, 90, 10)).save(buffer, "JPEG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def api():
    if len(KEY) < 32:
        pytest.fail("QDRANT_API_KEY is missing or short (at least 32 characters)")
    client = QdrantClient(url=URL, api_key=KEY, timeout=30)
    prefix = f"it-{secrets.token_hex(4)}"
    items = [
        abo.Item(
            f"A{k:04d}",
            f"a{k}",
            f"{k:02x}/{k:08x}.jpg",
            16,
            16,
            ("SOFA", "RUG")[k % 2],
            "Black" if k % 3 == 0 else "",
            "Zeta" if k % 5 == 0 else "",
            f"api test item {k}",
        )
        for k in range(40)
    ]
    fake = encoders.FakeEncoder(dim=DIM)
    embeddings = vectors.Embeddings(
        [i.item_id for i in items],
        fake.embed_images([picture(k) for k in range(40)]),
        fake.embed_texts([i.item_name for i in items]),
        {},
    )
    index.index(client, f"{prefix}-v1", f"{prefix}-alias", items, embeddings, report=lambda _: None)
    settings = Settings.from_env(
        {
            "QDRANT_API_KEY": KEY,
            "QDRANT_URL": URL,
            "INDEX_ALIAS": f"{prefix}-alias",
            "ENCODER": "fake",
            "FAKE_DIM": str(DIM),
        }
    )
    yield TestClient(create_app(settings))
    client.update_collection_aliases(
        change_aliases_operations=[
            index.qm.DeleteAliasOperation(delete_alias=index.qm.DeleteAlias(alias_name=f"{prefix}-alias"))
        ]
    )
    client.delete_collection(f"{prefix}-v1")
    client.close()


def ids(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [hit["item_id"] for hit in response.json()["results"]]


def test_ready_through_the_alias(api):
    assert api.get("/readyz").json() == {"status": "ready", "model": "fake", "points": 40}


def test_text_title_search(api):
    assert ids(api.post("/v1/search/text", json={"query": "api test item 11", "vector": "title", "limit": 1})) == [
        "A0011"
    ]


def test_picture_search(api):
    response = api.post("/v1/search/image", files={"file": ("p.jpg", picture(17), "image/jpeg")}, data={"limit": "1"})
    assert ids(response) == ["A0017"]


def test_filters_use_the_payload_indexes(api):
    response = api.post(
        "/v1/search/text",
        json={"query": "x", "limit": 50, "filters": {"product_type": ["SOFA"], "color": ["BLACK"]}},
    )
    assert sorted(ids(response)) == [f"A{k:04d}" for k in range(40) if k % 2 == 0 and k % 3 == 0]
    response = api.post("/v1/search/text", json={"query": "x", "limit": 50, "filters": {"brand": ["Zeta", "Nope"]}})
    assert sorted(ids(response)) == [f"A{k:04d}" for k in range(0, 40, 5)]


def test_similar_leaves_the_item_out(api):
    found = ids(api.get("/v1/items/A0003/similar", params={"limit": 50}))
    assert len(found) == 39 and "A0003" not in found
    assert api.get("/v1/items/A9999/similar").status_code == 404


def test_a_wrong_key_is_unavailable_not_a_crash():
    settings = Settings.from_env(
        {"QDRANT_API_KEY": "w" * 32, "QDRANT_URL": URL, "ENCODER": "fake", "FAKE_DIM": str(DIM)}
    )
    api = TestClient(create_app(settings), raise_server_exceptions=False)
    assert api.get("/readyz").status_code == 503
    assert api.post("/v1/search/text", json={"query": "x"}).json() == {
        "error": "search backend unavailable",
        "fields": [],
    }
