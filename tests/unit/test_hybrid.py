"""Hybrid scoring (D26) over qdrant-client's in-process mode, which runs Qdrant 1.20's BM25 text queries with the
default tokenizer: BM25 finds names by their words, fused queries send one filtered prefetch per source and fuse
them with RRF (k = 60), pictures and similar items refuse BM25, and the profile's defaults apply when `vector` is
left out."""

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient
from qdrant_client import models as qm
from test_api import DIM, catalog, picture, settings

from catalog import encoders, index
from catalog.api import search
from catalog.api.app import create_app
from catalog.api.contracts import Filters


class Spy:
    """Records query_points calls and passes everything to the real (in-process) client."""

    def __init__(self, client: QdrantClient):
        self.client = client
        self.calls: list[dict] = []

    def query_points(self, *args, **kwargs):
        self.calls.append(kwargs)
        return self.client.query_points(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self.client, name)


@pytest.fixture
def spy():
    client = QdrantClient(":memory:")
    items, embeddings = catalog()
    items[7] = items[7].__class__(**{**items[7].__dict__, "item_name": "red velvet sofa with oak legs"})
    index.index(client, "catalog-fake-v1", "catalog", items, embeddings, report=lambda _: None)
    yield Spy(client)
    client.close()


def searcher(client) -> search.Searcher:
    return search.Searcher(client, "catalog", encoders.FakeEncoder(dim=DIM), "https://example.test/images")


def test_bm25_alone_finds_a_name_by_its_words(spy):
    hits = searcher(spy).run({"bm25": search.text_query("velvet sofa oak")}, 3, None)
    assert hits[0].item_id == "B0007" and hits[0].score > 0


def test_ensure_collection_adds_the_bm25_text_index():
    calls = []

    class Recorder(Spy):
        def create_payload_index(self, name, field_name, field_schema, wait=True):
            calls.append((field_name, field_schema))
            return self.client.create_payload_index(name, field_name=field_name, field_schema=field_schema, wait=wait)

    client = Recorder(QdrantClient(":memory:"))
    index.ensure_collection(client, "c-v1", 4)
    text = [schema for field, schema in calls if field == "item_name"]
    assert text == [index.text_index_params()]
    assert text[0].scoring.type == qm.TextScoringType.BM25 and text[0].lowercase is True


def test_hybrid_bm25_sends_three_filtered_prefetches_fused_by_rrf(spy):
    filters = Filters(product_type=["CHAIR"])
    hits = searcher(spy).text("velvet sofa", 5, "hybrid-bm25", filters)
    call = spy.calls[-1]
    assert [p.using for p in call["prefetch"]] == ["image", "title", "item_name"]
    expected = search.build_filter(filters)
    assert all(p.filter == expected for p in call["prefetch"]) and call["query_filter"] == expected
    assert all(p.limit == search.PREFETCH for p in call["prefetch"])
    assert isinstance(call["query"], qm.RrfQuery) and call["query"].rrf.k == search.RRF_K == 60
    assert isinstance(call["prefetch"][2].query, qm.TextQuery)
    assert hits and {h.product_type for h in hits} == {"CHAIR"}


def test_one_source_is_a_plain_query(spy):
    searcher(spy).text("velvet sofa", 5, "title", Filters())
    call = spy.calls[-1]
    assert call["using"] == "title" and "prefetch" not in call


def test_hybrid_picture_fuses_image_and_title(spy):
    s = searcher(spy)
    s.image(picture(3), 5, "hybrid", Filters())
    assert [p.using for p in spy.calls[-1]["prefetch"]] == ["image", "title"]
    with pytest.raises(ValueError):
        s.search_image(s.embed_image(picture(3)), 5, "hybrid-bm25", Filters())


def test_hybrid_similar_uses_both_stored_vectors_and_leaves_the_item_out(spy):
    hits = searcher(spy).similar("B0004", 29, "hybrid", Filters())
    call = spy.calls[-1]
    assert [p.using for p in call["prefetch"]] == ["image", "title"]
    assert len(hits) == 29 and "B0004" not in [h.item_id for h in hits]


@pytest.fixture
def api(spy):
    def make(**env):
        return TestClient(create_app(settings(**env), client=spy))

    return make


def test_the_response_names_the_default_scoring(api):
    client = api(TEXT_VECTOR="hybrid-bm25", IMAGE_VECTOR="hybrid", SIMILAR_VECTOR="title")
    assert client.post("/v1/search/text", json={"query": "sofa"}).json()["vector"] == "hybrid-bm25"
    response = client.post("/v1/search/image", files={"file": ("p.png", picture(2), "image/png")})
    assert response.json()["vector"] == "hybrid"
    assert client.get("/v1/items/B0001/similar").json()["vector"] == "title"
    assert client.post("/v1/search/text", json={"query": "sofa", "vector": "image"}).json()["vector"] == "image"


def test_bm25_is_refused_for_pictures_and_similar_items(api):
    client = api()
    response = client.post(
        "/v1/search/image", files={"file": ("p.png", picture(2), "image/png")}, data={"vector": "hybrid-bm25"}
    )
    assert response.status_code == 422 and response.json()["fields"] == ["vector"]
    response = client.get("/v1/items/B0001/similar", params={"vector": "hybrid-bm25"})
    assert response.status_code == 422 and response.json()["fields"] == ["vector"]
    assert client.post("/v1/search/text", json={"query": "x", "vector": "bm25"}).status_code == 422
