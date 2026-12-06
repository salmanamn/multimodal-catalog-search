"""The eval's machinery (D24 to D29) without a model: the pre-registered rules, the gates, the tasks over the fake
encoder and in-process Qdrant, and the HNSW/quantization variants."""

import numpy as np
import pytest
from qdrant_client import QdrantClient
from qdrant_client import models as qm
from test_api import DIM, catalog, picture

from catalog import encoders, evaluation, index
from catalog import profile as profiles
from catalog.api.search import Searcher


def scores(**values) -> dict:
    return {name: {"n": 30, **value} for name, value in values.items()}


def results(ndcg=0.5, text_recall=0.6, picture_recall=0.9, picture_mrr=None, similar_mrr=None) -> dict:
    picture_mrr = picture_mrr or {"image": 0.8, "title": 0.3, "hybrid": 0.805}
    similar_mrr = similar_mrr or {"image": 0.4, "hybrid": 0.45}
    return {
        "known_text": scores(image={"recall_10": text_recall, "mrr_10": 0.4}),
        "known_picture": {v: {"n": 400, "recall_10": picture_recall, "mrr_10": m} for v, m in picture_mrr.items()},
        "similar": {v: {"n": 100, "recall_10": 0.5, "mrr_10": m} for v, m in similar_mrr.items()},
        "judged": {
            "image": {"n": 30, "ndcg_10": ndcg, "judged_10": 1.0},
            "title": {"n": 30, "ndcg_10": ndcg - 0.1, "judged_10": 1.0},
            "hybrid": {"n": 30, "ndcg_10": ndcg + 0.005, "judged_10": 1.0},
            "hybrid-bm25": {"n": 30, "ndcg_10": ndcg + 0.03, "judged_10": 0.97},
        },
    }


def test_the_simplest_within_the_margin_wins():
    order = ("image", "title", "hybrid", "hybrid-bm25")
    assert evaluation.simplest_best({"image": 0.5, "hybrid": 0.509, "hybrid-bm25": 0.505}, order) == "image"
    assert evaluation.simplest_best({"image": 0.5, "hybrid": 0.511}, order) == "hybrid"
    assert evaluation.simplest_best({"image": 0.4, "title": 0.6, "hybrid": 0.6}, order) == "title"


def test_choices_per_kind_of_query():
    assert evaluation.choices(results()) == {"text": "hybrid-bm25", "image": "image", "similar": "hybrid"}


def test_the_incumbent_stays_below_the_model_margin():
    chosen, why = evaluation.decide({"inc": results(0.5), "ch": results(0.519)}, "inc", "ch")
    assert chosen.model == "inc" and "the incumbent stays" in why[1]
    assert (chosen.text, chosen.image, chosen.similar) == ("hybrid-bm25", "image", "hybrid")
    assert chosen.decided.startswith("M4 eval, tuning split")


def test_the_challenger_wins_at_the_margin():
    chosen, _ = evaluation.decide({"inc": results(0.5), "ch": results(0.52)}, "inc", "ch")
    assert chosen.model == "ch"


@pytest.mark.parametrize("change", [{"text_recall": 0.579}, {"picture_recall": 0.879}])
def test_the_challenger_may_not_lose_known_item_recall(change):
    chosen, why = evaluation.decide({"inc": results(0.5), "ch": results(0.6, **change)}, "inc", "ch")
    assert chosen.model == "inc" and "lower: no" in why[0]


def test_deciding_needs_enough_complete_judgements():
    assert evaluation.ready_to_decide({"a": results(), "b": results()}) == []
    few = results()
    for value in few["judged"].values():
        value["n"] = 24
    assert "the rules need 25" in evaluation.ready_to_decide({"a": few})[0]
    thin = results()
    thin["judged"]["title"]["judged_10"] = 0.94
    assert "a title: judged@10 0.940" in evaluation.ready_to_decide({"a": thin})[0]
    none = results()
    del none["judged"]
    assert "no judged queries" in evaluation.ready_to_decide({"a": none})[0]


def test_gates_are_the_tuning_numbers_minus_the_margin():
    chosen = profiles.Profile("m", "hybrid-bm25", "hybrid", "image", "t")
    gates = evaluation.make_gates(results(), chosen)
    assert gates["model"] == "m" and gates["margin"] == 0.02
    assert gates["gates"] == {
        "known_text.image.recall_10": 0.58,
        "known_text.image.mrr_10": 0.38,
        "known_picture.hybrid.recall_10": 0.88,
        "known_picture.hybrid.mrr_10": 0.785,
        "similar.image.recall_10": 0.48,
        "similar.image.mrr_10": 0.38,
        "judged.hybrid-bm25.ndcg_10": 0.51,
    }
    assert all(ok for ok, _ in evaluation.check_gates(results(), chosen, gates))


def test_a_drop_beyond_the_margin_fails_the_gate():
    chosen = profiles.Profile("m", "image", "image", "image", "t")
    gates = evaluation.make_gates(results(), chosen)
    worse = results(text_recall=0.579)
    failed = [text for ok, text in evaluation.check_gates(worse, chosen, gates) if not ok]
    assert failed == ["known_text.image.recall_10: 0.5790 (gate 0.5800)"]
    assert all(ok for ok, _ in evaluation.check_gates(results(text_recall=0.58), chosen, gates))


def test_stale_gates_fail():
    chosen = profiles.Profile("m", "image", "image", "image", "t")
    gates = evaluation.make_gates(results(), chosen)
    other = profiles.Profile("m", "hybrid", "image", "image", "t")
    assert not all(ok for ok, _ in evaluation.check_gates(results(), other, gates))
    renamed = profiles.Profile("n", "image", "image", "image", "t")
    assert not evaluation.check_gates(results(), renamed, gates)[0][0]


def test_a_missing_task_fails_unless_optional():
    chosen = profiles.Profile("m", "image", "image", "image", "t")
    gates = evaluation.make_gates(results(), chosen)
    holdout = {k: v for k, v in results().items() if k != "judged"}
    assert "judged.image.ndcg_10: not measured" in [t for ok, t in evaluation.check_gates(holdout, chosen, gates)]
    assert all(ok for ok, _ in evaluation.check_gates(holdout, chosen, gates, optional=("judged",)))


@pytest.fixture
def setup():
    client = QdrantClient(":memory:")
    items, embeddings = catalog()
    index.index(client, "catalog-fake-v1", "catalog", items, embeddings, report=lambda _: None)
    encoder = encoders.FakeEncoder(dim=DIM)
    yield client, items, embeddings, Searcher(client, "catalog", encoder, "https://example.test/i"), encoder
    client.close()


def test_the_tasks_over_the_api_search(setup):
    _, items, _, searcher, encoder = setup
    split = [i.item_id for i in items[:10]]
    pictures = dict(zip(split, encoder.embed_images([picture(k) for k in range(10)]), strict=True))
    found = evaluation.known_picture(searcher, pictures)
    assert set(found) == {"image", "title", "hybrid"}
    assert found["image"] == {"n": 10, "recall_10": 1.0, "mrr_10": 1.0}  # the fake keeps identity
    names = {i.item_id: i.item_name for i in items[:10]}
    text = evaluation.known_text(
        searcher, names, dict(zip(names, encoder.embed_texts(list(names.values())), strict=True))
    )
    assert set(text) == {"image"} and text["image"]["n"] == 10
    related = {"B0001": {"B0002", "B0003"}, "B0004": {"B0005"}}
    similar = evaluation.similar(searcher, ["B0001", "B0004"], related)
    assert set(similar) == {"image", "hybrid"} and similar["image"]["n"] == 2


def test_judged_and_pool(setup):
    _, items, _, searcher, encoder = setup
    queries = {"q01": items[3].item_name, "q02": "nothing relevant"}
    vectors = dict(zip(queries, encoder.embed_texts(list(queries.values())), strict=True))
    judgements = {"q01": {"B0003": 2, "B0006": 1}, "q02": {"B0001": 0}}
    found = evaluation.judged(searcher, queries, vectors, judgements)
    assert set(found) == set(evaluation.TEXT_CANDIDATES)
    assert found["title"]["n"] == 1  # q02 has no grade above 0: left out
    assert found["title"]["ndcg_10"] > 0.6  # the title vector of the same words ranks B0003 first
    pairs = evaluation.pool(searcher, queries, vectors)
    assert ("q01", "B0003") in pairs and len({i for q, i in pairs if q == "q01"}) >= 10


def test_variant_collections():
    turbo = evaluation.collection_params(evaluation.Variant("t", datatype="turbo8"), 8)
    assert turbo["vectors_config"]["image"].datatype == qm.Datatype.TURBO8
    assert turbo["optimizers_config"].indexing_threshold == evaluation.FORCED_THRESHOLD_KB
    assert turbo["hnsw_config"].full_scan_threshold == evaluation.FORCED_THRESHOLD_KB
    assert "quantization_config" not in turbo
    int8 = evaluation.collection_params(evaluation.Variant("q", quantization="int8"), 8)
    assert int8["quantization_config"].scalar.type == qm.ScalarType.INT8
    assert evaluation.search_params(evaluation.Variant("q", quantization="int8"), 64).quantization.rescore is True
    assert evaluation.search_params(evaluation.VARIANTS[0], 64).quantization is None
    assert evaluation.Variant("f").bytes_per_vector(768) == 3072
    assert evaluation.Variant("t", datatype="turbo8").bytes_per_vector(768) == 768


def test_exact_top_is_cosine_order():
    stored = np.eye(4, dtype=np.float32)
    queries = np.array([[0.1, 0.9, 0.3, 0.0]], dtype=np.float32)
    assert evaluation.exact_top(stored, queries, k=3).tolist() == [[1, 2, 0]]


def test_measure_ann_refuses_an_unbuilt_index_and_cleans_up(setup):
    client, items, embeddings, _, _ = setup
    queries = {"names": embeddings.title[:5]}
    with pytest.raises(RuntimeError, match="HNSW not built"):
        evaluation.measure_ann(client, "x-ann", evaluation.VARIANTS[0], items, embeddings, queries, report=print)
    rows = evaluation.measure_ann(
        client, "x-ann", evaluation.VARIANTS[0], items, embeddings, queries, require_index=False, report=print
    )
    assert [(r["queries"], r["hnsw_ef"]) for r in rows] == [("names", 32), ("names", 128)]
    assert all(r["overlap_10"] == 1.0 and r["n"] == 5 for r in rows)  # in-process search is exact
    assert not client.collection_exists("x-ann")
