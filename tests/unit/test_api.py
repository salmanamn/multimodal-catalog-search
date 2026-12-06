"""The search API (D17 to D21) with the fake encoder over qdrant-client's in-process mode: contracts, filters,
similar items, readiness and the error paths. The fake encoder keeps identity (same input, same vector), so a query
equal to an item's name or picture finds that item first."""

import io

import abo
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from qdrant_client import QdrantClient
from qdrant_client import models as qm

from catalog import encoders, index, vectors
from catalog.api import search
from catalog.api.app import create_app
from catalog.api.settings import DEFAULT_IMAGE_BASE, Settings

DIM = 16
MARKER = "<b>marker-7f3a</b>"


def picture(k: int, fmt: str = "PNG") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (24, 32), (k * 9 % 256, 40, 200)).save(buffer, fmt)
    return buffer.getvalue()


def catalog(n: int = 30) -> tuple[list[abo.Item], vectors.Embeddings]:
    items = [
        abo.Item(
            f"B{k:04d}",
            f"i{k}",
            f"{k:02x}/{k:08x}.jpg",
            24,
            32,
            ("CHAIR", "SHOES", "RUG")[k % 3],
            "Red" if k % 4 == 0 else "Blue",
            "Acme" if k % 2 else "",
            f"item number {k}",
        )
        for k in range(n)
    ]
    fake = encoders.FakeEncoder(dim=DIM)
    embeddings = vectors.Embeddings(
        [i.item_id for i in items],
        fake.embed_images([picture(k) for k in range(n)]),
        fake.embed_texts([i.item_name for i in items]),
        {},
    )
    return items, embeddings


def settings(**env) -> Settings:
    # the scoring pinned to M3's defaults, whatever the eval chose for src/catalog/profile.json (D27)
    pinned = {"TEXT_VECTOR": "image", "IMAGE_VECTOR": "image", "SIMILAR_VECTOR": "image"}
    return Settings.from_env({"QDRANT_API_KEY": "k" * 32, "ENCODER": "fake", "FAKE_DIM": str(DIM), **pinned, **env})


@pytest.fixture
def qdrant():
    client = QdrantClient(":memory:")
    items, embeddings = catalog()
    index.index(client, "catalog-fake-v1", "catalog", items, embeddings, report=lambda _: None)
    yield client
    client.close()


@pytest.fixture
def api(qdrant):
    return TestClient(create_app(settings(), encoders.FakeEncoder(dim=DIM), qdrant), raise_server_exceptions=False)


def ids(response) -> list[str]:
    return [hit["item_id"] for hit in response.json()["results"]]


def test_text_finds_the_item_with_that_name(api):
    response = api.post("/v1/search/text", json={"query": "item number 7", "vector": "title", "limit": 3})
    assert response.status_code == 200
    body = response.json()
    assert (body["model"], body["vector"]) == ("fake", "title")
    assert ids(response)[0] == "B0007" and body["results"][0]["score"] == pytest.approx(1.0, abs=1e-5)
    scores = [hit["score"] for hit in body["results"]]
    assert scores == sorted(scores, reverse=True) and len(scores) == 3
    first = body["results"][0]
    assert first["image_url"] == f"{DEFAULT_IMAGE_BASE}/07/00000007.jpg"
    assert (first["product_type"], first["color"], first["brand"]) == ("SHOES", "blue", "Acme")


def test_text_searches_pictures_by_default(api):
    response = api.post("/v1/search/text", json={"query": "item number 7"})
    assert response.json()["vector"] == "image" and len(ids(response)) == 10


def test_filters_match_any_value_within_a_field_and_all_fields(api):
    response = api.post(
        "/v1/search/text",
        json={"query": "x", "limit": 50, "filters": {"product_type": ["CHAIR", "RUG"], "color": ["RED"]}},
    )
    hits = response.json()["results"]
    assert hits and {h["product_type"] for h in hits} <= {"CHAIR", "RUG"}
    assert {h["color"] for h in hits} == {"red"}  # the filter is lower-cased like the payload (D13)
    assert len(hits) == len([k for k in range(30) if k % 3 != 1 and k % 4 == 0])


def test_picture_finds_its_own_item(api):
    response = api.post("/v1/search/image", files={"file": ("p.png", picture(12), "image/png")}, data={"limit": "2"})
    assert response.status_code == 200
    assert ids(response)[0] == "B0012" and response.json()["results"][0]["score"] == pytest.approx(1.0, abs=1e-5)


def test_picture_with_form_filters(api):
    response = api.post(
        "/v1/search/image",
        files={"file": ("p.png", picture(12), "image/png")},
        data={"limit": "50", "product_type": ["SHOES"], "brand": ["Acme"]},
    )
    hits = response.json()["results"]
    assert hits and {(h["product_type"], h["brand"]) for h in hits} == {("SHOES", "Acme")}


def test_similar_leaves_the_item_out(api):
    response = api.get("/v1/items/B0004/similar", params={"limit": 29})
    assert response.status_code == 200
    assert "B0004" not in ids(response) and len(ids(response)) == 29


def test_similar_with_filters_and_title_vector(api):
    response = api.get("/v1/items/B0004/similar", params={"vector": "title", "product_type": ["RUG"], "limit": 50})
    assert response.json()["vector"] == "title"
    assert {h["product_type"] for h in response.json()["results"]} == {"RUG"}


@pytest.mark.parametrize("item_id", ["B9999", "B0001%2F..", "x" * 21])
def test_unknown_or_malformed_items_are_404(api, item_id):
    response = api.get(f"/v1/items/{item_id}/similar")
    assert response.status_code == 404 and response.json() == {"error": "not found", "fields": []}


@pytest.mark.parametrize(
    ("body", "fields"),
    [
        ({"query": "x", "limit": 51}, ["limit"]),
        ({"query": "x", "limit": 0}, ["limit"]),
        ({"query": ""}, ["query"]),
        ({"query": "   "}, ["query"]),
        ({"query": "x" * 201}, ["query"]),
        ({"query": "x", "vector": "audio"}, ["vector"]),
        ({"query": "x", "filters": {"product_type": ["CHAIR"] * 21}}, ["filters.product_type"]),
        ({"query": "x", "filters": {"size": ["L"]}}, ["filters.<unknown>"]),
        ({"query": "x", MARKER: 1}, ["<unknown>"]),
        ({}, ["query"]),
    ],
)
def test_bad_requests_name_fields_and_never_echo_input(api, body, fields):
    response = api.post("/v1/search/text", json=body)
    assert response.status_code == 422
    assert response.json() == {"error": "invalid request", "fields": fields}


def test_input_is_not_echoed_anywhere_in_an_error(api):
    response = api.post("/v1/search/text", json={"query": MARKER, MARKER: MARKER, "limit": MARKER})
    assert response.status_code == 422 and "marker-7f3a" not in response.text


def test_broken_json_is_a_422_without_echo(api):
    response = api.post(
        "/v1/search/text", content=b'{"query": "' + MARKER.encode(), headers={"content-type": "application/json"}
    )
    assert response.status_code == 422
    assert response.json() == {"error": "invalid request", "fields": ["<body>"]} and "marker" not in response.text


def test_json_bodies_are_capped(api):
    response = api.post("/v1/search/text", json={"query": "x" * 20_000})
    assert response.status_code == 413


def test_bad_form_fields_are_422(api):
    files = {"file": ("p.png", picture(1), "image/png")}
    assert api.post("/v1/search/image", files=files, data={"limit": "99"}).json()["fields"] == ["limit"]
    response = api.post("/v1/search/image", files=files, data={"product_type": [MARKER * 20]})
    assert response.status_code == 422 and "marker" not in response.text


def test_health_and_readiness(api):
    assert api.get("/healthz").json() == {"status": "ok"}
    assert api.get("/readyz").json() == {"status": "ready", "model": "fake", "points": 30}


def test_not_ready_without_the_alias_or_with_an_empty_collection():
    client = QdrantClient(":memory:")
    api = TestClient(create_app(settings(), encoders.FakeEncoder(dim=DIM), client), raise_server_exceptions=False)
    assert api.get("/readyz").status_code == 503
    assert api.post("/v1/search/text", json={"query": "x"}).json() == {
        "error": "search backend unavailable",
        "fields": [],
    }
    index.ensure_collection(client, "catalog-fake-v1", DIM)
    index.point_alias(client, "catalog", "catalog-fake-v1")
    assert api.get("/readyz").json() == {"error": "not ready", "fields": []}


def test_the_alias_is_what_the_api_reads(qdrant):
    items, embeddings = catalog(5)
    index.index(qdrant, "catalog-fake-v2", "catalog", items, embeddings, report=lambda _: None)  # alias moves
    api = TestClient(create_app(settings(), encoders.FakeEncoder(dim=DIM), qdrant))
    assert api.get("/readyz").json()["points"] == 5


def test_only_abo_paths_become_urls():
    searcher = search.Searcher(None, "catalog", encoders.FakeEncoder(dim=DIM), "https://img.example")
    assert searcher.image_url("8c/8ccb5859.jpg") == "https://img.example/8c/8ccb5859.jpg"
    for path in ("../etc/passwd.jpg", "https://evil.example/x.jpg", None, 7):
        assert searcher.image_url(path) is None
    assert search.IMAGE_PATH.pattern == abo.IMAGE_PATH.pattern


def test_build_filter():
    from catalog.api.contracts import Filters

    assert search.build_filter(Filters()) is None
    built = search.build_filter(Filters(color=["Red", "red", "BLUE"]), exclude_item="B1")
    assert built.must == [qm.FieldCondition(key="color", match=qm.MatchAny(any=["red", "blue"]))]
    assert built.must_not == [qm.HasIdCondition(has_id=[index.point_id("B1")])]


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"QDRANT_API_KEY": "short"}, "QDRANT_API_KEY"),
        ({"QDRANT_API_KEY": "k" * 32, "IMAGE_BASE": "http://img.example"}, "https://"),
    ],
)
def test_settings_refuse(env, message):
    with pytest.raises(ValueError, match=message):
        Settings.from_env(env)


def test_settings_defaults():
    from catalog import profile

    loaded = Settings.from_env({"QDRANT_API_KEY": "k" * 32})
    assert (loaded.alias, loaded.encoder, loaded.qdrant_url) == (
        "catalog",
        profile.load().model,
        "http://127.0.0.1:6333",
    )
    assert loaded.threads is None and loaded.image_base == DEFAULT_IMAGE_BASE


def test_openapi_lists_the_five_routes(api):
    paths = api.get("/openapi.json").json()["paths"]
    assert sorted(paths) == [
        "/healthz",
        "/readyz",
        "/v1/items/{item_id}/similar",
        "/v1/search/image",
        "/v1/search/text",
    ]
