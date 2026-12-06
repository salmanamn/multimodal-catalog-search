"""The M4 eval (D24 to D29): run the tasks through the API's own search code, apply the pre-registered rules,
write and check the gates, and measure HNSW and quantization apart from the served collection.

Tasks, per model, on one split (catalog/evalsets.py):
    known_text     an item's name finds its picture: scored against pictures only (its name or BM25 would find the
                   item's own words: a leak, not a measurement)
    known_picture  an augmented copy of an item's picture finds the item: image, title, hybrid
    similar        an item's stored vectors find its variants (/similar): image, hybrid (title is left out: the
                   relevance is defined by the names, so it would be graded on its own answer)
    judged         a person's shopping queries, nDCG@10 over 0/1/2 judgements: image, title, hybrid, hybrid-bm25

Rules (D27), fixed before any number was seen:
    model    the challenger replaces the incumbent only if its judged nDCG@10 (each model at its own chosen text
             scoring) is at least MODEL_MARGIN higher and neither known-item recall@10 (text, picture; scored
             against pictures) is more than MODEL_MARGIN lower.
    scoring  per kind of query, the simplest candidate within SIMPLER_WITHIN of the best (nDCG@10 for text,
             MRR@10 for pictures and similar items); simpler = earlier in the candidate list.
    gates    the chosen configuration's tuning numbers minus GATE_MARGIN (D28); the holdout is reported only.
"""

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client import models as qm

from catalog import index, metrics
from catalog import profile as profiles
from catalog.api.contracts import Filters
from catalog.api.search import Searcher
from catalog.vectors import Embeddings

K = 10
TEXT_CANDIDATES = ("image", "title", "hybrid", "hybrid-bm25")
PICTURE_CANDIDATES = ("image", "title", "hybrid")
SIMILAR_CANDIDATES = ("image", "hybrid")
POOL_DEPTH = {"image": 10, "title": 10, "hybrid": 10, "hybrid-bm25": 10}
MODEL_MARGIN = 0.02
SIMPLER_WITHIN = 0.01
GATE_MARGIN = 0.02
MIN_QUERIES = 25  # judged queries needed before the rules may decide
MIN_JUDGED = 0.95  # mean judged@10 of every text candidate of both models
NO_FILTERS = Filters()

Scores = dict[str, float]  # metric name -> value, plus "n"
Results = dict[str, dict[str, Scores]]  # task -> vector -> scores


def ids(hits) -> list[str]:
    return [hit.item_id for hit in hits]


def known_item(rankings: Mapping[str, Sequence[str]]) -> Scores:
    """rankings: query item id -> ranked item ids."""
    recall = [metrics.recall_at_k(ranked, {item}, K) for item, ranked in rankings.items()]
    mrr = [metrics.reciprocal_rank(ranked, {item}, K) for item, ranked in rankings.items()]
    return {"n": len(rankings), "recall_10": metrics.mean(recall), "mrr_10": metrics.mean(mrr)}


def known_text(searcher: Searcher, names: Mapping[str, str], vectors: Mapping[str, np.ndarray]) -> dict[str, Scores]:
    rankings = {i: ids(searcher.search_text(vectors[i], names[i], K, "image", NO_FILTERS)) for i in names}
    return {"image": known_item(rankings)}


def known_picture(searcher: Searcher, vectors: Mapping[str, np.ndarray]) -> dict[str, Scores]:
    return {
        using: known_item({i: ids(searcher.search_image(v, K, using, NO_FILTERS)) for i, v in vectors.items()})
        for using in PICTURE_CANDIDATES
    }


def similar(searcher: Searcher, query_items: Sequence[str], related: Mapping[str, set[str]]) -> dict[str, Scores]:
    results = {}
    for using in SIMILAR_CANDIDATES:
        recall, mrr = [], []
        for item in query_items:
            ranked = ids(searcher.similar(item, K, using, NO_FILTERS) or [])
            recall.append(metrics.recall_at_k(ranked, related[item], K))
            mrr.append(metrics.reciprocal_rank(ranked, related[item], K))
        results[using] = {"n": len(query_items), "recall_10": metrics.mean(recall), "mrr_10": metrics.mean(mrr)}
    return results


def judged(
    searcher: Searcher,
    queries: Mapping[str, str],
    vectors: Mapping[str, np.ndarray],
    judgements: Mapping[str, Mapping[str, int]],
) -> dict[str, Scores]:
    """nDCG@10 over the queries with at least one judgement above 0; judged@10 says how complete the pool was."""
    scored = [q for q in queries if any(g > 0 for g in judgements.get(q, {}).values())]
    results = {}
    for using in TEXT_CANDIDATES:
        ndcg, coverage = [], []
        for q in scored:
            ranked = ids(searcher.search_text(vectors[q], queries[q], K, using, NO_FILTERS))
            ndcg.append(metrics.ndcg_at_k(ranked, judgements[q], K))
            coverage.append(metrics.judged_at_k(ranked, judgements[q], K))
        if scored:
            results[using] = {"n": len(scored), "ndcg_10": metrics.mean(ndcg), "judged_10": metrics.mean(coverage)}
    return results


def pool(searcher: Searcher, queries: Mapping[str, str], vectors: Mapping[str, np.ndarray]) -> set[tuple[str, str]]:
    """(query id, item id) pairs to judge: every text candidate's top POOL_DEPTH[candidate]."""
    pairs = set()
    for q, text in queries.items():
        for using, depth in POOL_DEPTH.items():
            pairs |= {(q, item) for item in ids(searcher.search_text(vectors[q], text, depth, using, NO_FILTERS))}
    return pairs


def simplest_best(scores: Mapping[str, float], order: Sequence[str]) -> str:
    top = max(scores[c] for c in order if c in scores)
    return next(c for c in order if c in scores and scores[c] >= top - SIMPLER_WITHIN)


def choices(results: Results) -> dict[str, str]:
    """The scoring each kind of query would get from one model's results."""
    return {
        "text": simplest_best({v: s["ndcg_10"] for v, s in results["judged"].items()}, TEXT_CANDIDATES),
        "image": simplest_best({v: s["mrr_10"] for v, s in results["known_picture"].items()}, PICTURE_CANDIDATES),
        "similar": simplest_best({v: s["mrr_10"] for v, s in results["similar"].items()}, SIMILAR_CANDIDATES),
    }


def ready_to_decide(by_model: Mapping[str, Results]) -> list[str]:
    problems = []
    for model, results in by_model.items():
        judged_results = results.get("judged", {})
        if set(judged_results) != set(TEXT_CANDIDATES):
            problems.append(f"{model}: no judged queries (write eval/queries.jsonl, run pool, then judge.py)")
            continue
        n = judged_results["image"]["n"]
        if n < MIN_QUERIES:
            problems.append(f"{model}: {n} judged queries with a relevant item, the rules need {MIN_QUERIES}")
        for using, scores in judged_results.items():
            if scores["judged_10"] < MIN_JUDGED:
                problems.append(
                    f"{model} {using}: judged@10 {scores['judged_10']:.3f} < {MIN_JUDGED} (run pool, then judge.py)"
                )
    return problems


def decide(by_model: Mapping[str, Results], incumbent: str, challenger: str) -> tuple[profiles.Profile, list[str]]:
    """The profile the rules choose, and the lines that say why."""
    picked = {model: choices(results) for model, results in by_model.items()}
    ndcg = {m: by_model[m]["judged"][picked[m]["text"]]["ndcg_10"] for m in (incumbent, challenger)}
    text_recall = {m: by_model[m]["known_text"]["image"]["recall_10"] for m in (incumbent, challenger)}
    picture_recall = {m: by_model[m]["known_picture"]["image"]["recall_10"] for m in (incumbent, challenger)}
    better = ndcg[challenger] >= ndcg[incumbent] + MODEL_MARGIN
    no_worse = all(recall[challenger] >= recall[incumbent] - MODEL_MARGIN for recall in (text_recall, picture_recall))
    model = challenger if better and no_worse else incumbent
    why = [
        f"model rule: judged nDCG@10 {challenger} {ndcg[challenger]:.3f} vs {incumbent} {ndcg[incumbent]:.3f} "
        f"(needs +{MODEL_MARGIN}: {'yes' if better else 'no'}); known-item recall@10 text "
        f"{text_recall[challenger]:.3f} vs {text_recall[incumbent]:.3f}, picture {picture_recall[challenger]:.3f} "
        f"vs {picture_recall[incumbent]:.3f} (at most {MODEL_MARGIN} lower: {'yes' if no_worse else 'no'})",
        f"model: {model}" + (" (the challenger wins)" if model == challenger else " (the incumbent stays)"),
    ]
    chosen = picked[model]
    why.append(
        f"scoring for {model}: text {chosen['text']}, picture {chosen['image']}, similar {chosen['similar']} "
        f"(the simplest within {SIMPLER_WITHIN} of the best)"
    )
    decided = f"M4 eval, tuning split, rules D27: {model}"
    return profiles.Profile(model, chosen["text"], chosen["image"], chosen["similar"], decided), why


def gate_names(chosen: profiles.Profile) -> list[str]:
    """The gated numbers of one configuration, as task.scoring.metric."""
    picked = {
        "known_text": ("image", ("recall_10", "mrr_10")),
        "known_picture": (chosen.image, ("recall_10", "mrr_10")),
        "similar": (chosen.similar, ("recall_10", "mrr_10")),
        "judged": (chosen.text, ("ndcg_10",)),
    }
    return [f"{task}.{using}.{metric}" for task, (using, names) in picked.items() for metric in names]


def measured(results: Results, name: str) -> float:
    task, using, metric = name.split(".")
    return results[task][using][metric]


def make_gates(results: Results, chosen: profiles.Profile) -> dict:
    floors = {name: max(0.0, round(measured(results, name) - GATE_MARGIN, 4)) for name in gate_names(chosen)}
    return {"model": chosen.model, "margin": GATE_MARGIN, "split": "tuning", "gates": floors}


def check_gates(
    results: Results, chosen: profiles.Profile, gates: Mapping, optional: Sequence[str] = ()
) -> list[tuple[bool, str]]:
    """One line per gate. A task in `optional` that wasn't measured is left out (the holdout has no judged
    queries); any other missing number fails."""
    checks = [(gates["model"] == chosen.model, f"gates were written for {gates['model']}, profile says {chosen.model}")]
    if set(gate_names(chosen)) != set(gates["gates"]):
        checks.append((False, "the gates name another configuration than the profile's (run compare --decide)"))
        return checks
    for name, floor in sorted(gates["gates"].items()):
        task = name.split(".")[0]
        if task not in results:
            if task not in optional:
                checks.append((False, f"{name}: not measured"))
            continue
        value = measured(results, name)
        checks.append((value >= floor, f"{name}: {value:.4f} (gate {floor:.4f})"))
    return checks


# --- HNSW and quantization, measured on throwaway copies (D29) ---


@dataclass(frozen=True)
class Variant:
    name: str
    m: int = 16
    ef_construct: int = 100
    quantization: str | None = None  # "int8": scalar int8, searched with rescoring
    datatype: str | None = None  # "turbo8": Qdrant 1.20's TurboQuant storage

    def bytes_per_vector(self, dim: int) -> int:
        return dim * (1 if self.datatype == "turbo8" else 4) + (dim if self.quantization == "int8" else 0)


VARIANTS = (
    Variant("float32, m 16"),
    Variant("float32, m 32", m=32, ef_construct=200),
    Variant("int8 + rescore, m 16", quantization="int8"),
    Variant("turbo8, m 16", datatype="turbo8"),
)
HNSW_EF = (32, 128)
FORCED_THRESHOLD_KB = 10  # build HNSW at any size (the default plain-index threshold is 20,000 KB per segment)
ANN_VECTOR = "image"


def collection_params(variant: Variant, dim: int) -> dict:
    vector = qm.VectorParams(
        size=dim,
        distance=qm.Distance.COSINE,
        datatype=qm.Datatype(variant.datatype) if variant.datatype else None,
    )
    params = {
        "vectors_config": {name: vector for name in ("image", "title")},
        "hnsw_config": qm.HnswConfigDiff(
            m=variant.m, ef_construct=variant.ef_construct, full_scan_threshold=FORCED_THRESHOLD_KB
        ),
        "optimizers_config": qm.OptimizersConfigDiff(indexing_threshold=FORCED_THRESHOLD_KB, default_segment_number=2),
    }
    if variant.quantization == "int8":
        params["quantization_config"] = qm.ScalarQuantization(
            scalar=qm.ScalarQuantizationConfig(type=qm.ScalarType.INT8, quantile=0.99)
        )
    return params


def search_params(variant: Variant, ef: int) -> qm.SearchParams:
    quantization = qm.QuantizationSearchParams(rescore=True, oversampling=2.0) if variant.quantization else None
    return qm.SearchParams(hnsw_ef=ef, quantization=quantization)


def exact_scores(stored: np.ndarray, queries: np.ndarray) -> np.ndarray:
    """Cosine of every query with every stored vector (dot product on unit vectors), one row per query."""
    return queries @ stored.T


def exact_top(stored: np.ndarray, queries: np.ndarray, k: int = K) -> np.ndarray:
    """Row indexes of the k nearest stored vectors per query."""
    return np.argsort(-exact_scores(stored, queries), axis=1, kind="stable")[:, :k]


def measure_ann(
    client: QdrantClient,
    name: str,
    variant: Variant,
    items,
    embeddings: Embeddings,
    queries: Mapping[str, np.ndarray],
    require_index: bool = True,
    report: Callable[[str], None] = print,
) -> list[dict]:
    """Build `name` with the variant, wait for the optimiser, then per query set and hnsw_ef: overlap@10 with exact
    search over the float32 vectors (numpy, ties counted) and the client-side latency of each query."""
    if client.collection_exists(name):
        client.delete_collection(name)
    client.create_collection(name, **collection_params(variant, embeddings.dim))
    index.upsert(client, name, items, embeddings)
    status = index.wait_green(client, name, timeout=600)
    info = client.get_collection(name)
    indexed = info.indexed_vectors_count or 0
    report(f"  {variant.name}: status {status}, indexed vectors {indexed}, points {info.points_count}")
    if require_index and indexed < len(items):
        raise RuntimeError(f"{name}: HNSW not built ({indexed} indexed vectors): the numbers would be exact search")
    stored = getattr(embeddings, ANN_VECTOR)
    row_of = {index.point_id(item_id): row for row, item_id in enumerate(embeddings.item_ids)}
    rows = []
    for label, vectors in queries.items():
        scores = exact_scores(stored, vectors)
        best = -np.sort(-scores, axis=1)[:, :K]
        for ef in HNSW_EF:
            overlap, took = [], []
            for row, vector in enumerate(vectors):
                started = time.perf_counter()
                response = client.query_points(
                    name, query=vector.tolist(), using=ANN_VECTOR, limit=K, search_params=search_params(variant, ef)
                )
                took.append((time.perf_counter() - started) * 1000)
                found = [float(scores[row, row_of[str(point.id)]]) for point in response.points]
                overlap.append(metrics.overlap_at_k(found, best[row].tolist(), K))
            rows.append(
                {
                    "variant": variant.name,
                    "queries": label,
                    "hnsw_ef": ef,
                    "n": len(vectors),
                    "overlap_10": metrics.mean(overlap),
                    "p50_ms": metrics.percentile(took, 0.5),
                    "p95_ms": metrics.percentile(took, 0.95),
                    "vector_mb": round(len(items) * variant.bytes_per_vector(embeddings.dim) / 1024 / 1024, 1),
                }
            )
    client.delete_collection(name)
    return rows
