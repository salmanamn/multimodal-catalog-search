"""The Qdrant collection (D13): one point per catalog item, two named vectors, keyword payload indexes, an alias.

- Collection `catalog-<model id>-v<n>`, reached through the alias `catalog`: a new model or new settings get a new
  collection, built beside the old one, and the alias moves in one atomic call.
- Point id = UUIDv5(NAMESPACE, "item:<item_id>"): indexing again replaces points, never adds duplicates.
- Named vectors `image` and `title`, same model and size, cosine, kept in RAM; HNSW at Qdrant's defaults. At 5,000
  points each vector set stays under Qdrant's indexing threshold, so search is exact (D29 measures HNSW apart).
- Payload: the slice row, colour in lower case; keyword indexes on product_type, color and brand for filters (M3).
- A full-text index on item_name with BM25 scoring (Qdrant 1.20, D26): BM25 over the names without sparse vectors;
  Qdrant derives the statistics from the stored names. Default word tokenizer, lower case, no stemming or stopwords.
  Adding it to an existing collection needs no new version (the vectors don't change).
"""

import random
import time
import uuid
from collections import Counter
from collections.abc import Callable, Sequence
from typing import Protocol

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client import models as qm

from catalog.vectors import NAMED, Embeddings

NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/salmanamn/multimodal-catalog-search")
KEYWORD_FIELDS = ("product_type", "color", "brand")
TEXT_FIELD = "item_name"  # BM25 over the English item names (D26)
BATCH = 256


class CatalogItem(Protocol):
    item_id: str
    image_id: str
    path: str
    width: int
    height: int
    product_type: str
    color: str
    brand: str
    item_name: str


def collection_name(model_id: str, version: int | str) -> str:
    return f"catalog-{model_id}-v{version}"


def point_id(item_id: str) -> str:
    return str(uuid.uuid5(NAMESPACE, f"item:{item_id}"))


def payload(item: CatalogItem) -> dict:
    """What a search result carries. Empty colour and brand are left out (a filter can't match them anyway)."""
    body = {
        "item_id": item.item_id,
        "image_id": item.image_id,
        "path": item.path,
        "width": item.width,
        "height": item.height,
        "product_type": item.product_type,
        "item_name": item.item_name,
    }
    if item.color:
        body["color"] = item.color.lower()
    if item.brand:
        body["brand"] = item.brand
    return body


def vectors_config(dim: int) -> dict[str, qm.VectorParams]:
    return {name: qm.VectorParams(size=dim, distance=qm.Distance.COSINE, on_disk=False) for name in NAMED}


def text_index_params() -> qm.TextIndexParams:
    return qm.TextIndexParams(
        type=qm.TextIndexType.TEXT,
        tokenizer=qm.TokenizerType.WORD,
        lowercase=True,
        scoring=qm.TextScoringParams(type=qm.TextScoringType.BM25),
    )


def has_bm25_index(schema: dict) -> bool:
    info = schema.get(TEXT_FIELD)
    if info is None or getattr(info.data_type, "value", info.data_type) != "text":
        return False
    scoring = getattr(info.params, "scoring", None)
    return scoring is True or getattr(getattr(scoring, "type", None), "value", None) == "bm25"


def config_problems(client: QdrantClient, name: str, dim: int) -> list[str]:
    """Differences between an existing collection's vectors and what this code would create."""
    vectors = client.get_collection(name).config.params.vectors
    if not isinstance(vectors, dict):
        return [f"{name} has a single unnamed vector, expected named vectors {list(NAMED)}"]
    found = []
    if set(vectors) != set(NAMED):
        found.append(f"{name} has vectors {sorted(vectors)}, expected {sorted(NAMED)}")
    for vector_name, params in vectors.items():
        if params.size != dim or params.distance != qm.Distance.COSINE:
            found.append(f"{name}.{vector_name} is {params.size} {params.distance}, expected {dim} Cosine")
    return found


def ensure_collection(client: QdrantClient, name: str, dim: int) -> str:
    """Create the collection and its payload indexes if missing; refuse one with other vector settings (that is a
    new version, D13). Returns 'created' or 'exists'."""
    outcome = "exists"
    if not client.collection_exists(name):
        client.create_collection(name, vectors_config=vectors_config(dim))
        outcome = "created"
    problems = config_problems(client, name, dim)
    if problems:
        raise ValueError("; ".join(problems) + " — raise INDEX_VERSION in versions.env for new settings")
    indexed = client.get_collection(name).payload_schema or {}
    for field in KEYWORD_FIELDS:
        if field not in indexed:
            client.create_payload_index(name, field_name=field, field_schema=qm.PayloadSchemaType.KEYWORD, wait=True)
    if not has_bm25_index(indexed):
        client.create_payload_index(name, field_name=TEXT_FIELD, field_schema=text_index_params(), wait=True)
    return outcome


def points(items: Sequence[CatalogItem], embeddings: Embeddings) -> list[qm.PointStruct]:
    if [i.item_id for i in items] != embeddings.item_ids:
        raise ValueError("the embeddings and the slice list different items (re-run scripts/embed_catalog.py)")
    return [
        qm.PointStruct(
            id=point_id(item.item_id),
            vector={name: getattr(embeddings, name)[row].tolist() for name in NAMED},
            payload=payload(item),
        )
        for row, item in enumerate(items)
    ]


def upsert(client: QdrantClient, name: str, items: Sequence[CatalogItem], embeddings: Embeddings) -> int:
    batch = points(items, embeddings)
    for start in range(0, len(batch), BATCH):
        client.upsert(name, points=batch[start : start + BATCH], wait=True)
    return len(batch)


def point_alias(client: QdrantClient, alias: str, name: str) -> str:
    """Make `alias` point at `name`: 'created', 'moved' (one atomic delete + create) or 'unchanged'."""
    current = {a.alias_name: a.collection_name for a in client.get_aliases().aliases}
    if current.get(alias) == name:
        return "unchanged"
    create = qm.CreateAliasOperation(create_alias=qm.CreateAlias(collection_name=name, alias_name=alias))
    if alias in current:
        delete = qm.DeleteAliasOperation(delete_alias=qm.DeleteAlias(alias_name=alias))
        client.update_collection_aliases(change_aliases_operations=[delete, create])
        return "moved"
    client.update_collection_aliases(change_aliases_operations=[create])
    return "created"


def count(client: QdrantClient, name: str, **match: str) -> int:
    conditions = [qm.FieldCondition(key=k, match=qm.MatchValue(value=v)) for k, v in match.items()]
    flt = qm.Filter(must=conditions) if conditions else None
    return client.count(name, count_filter=flt, exact=True).count


def wait_green(client: QdrantClient, name: str, timeout: float = 120) -> str:
    """Wait for the optimiser (HNSW build) to finish; returns the last status seen."""
    deadline = time.monotonic() + timeout
    while True:
        status = client.get_collection(name).status
        value = getattr(status, "value", str(status))
        if value == "green" or time.monotonic() > deadline:
            return value
        time.sleep(2)


def verify(
    client: QdrantClient,
    name: str,
    alias: str,
    items: Sequence[CatalogItem],
    embeddings: Embeddings,
    sample: int = 50,
    seed: int = 6,
) -> list[tuple[bool, str]]:
    """Checks for the evidence: counts (all, per type, via the alias), payload indexes, and for a seeded sample the
    stored vectors equal the file's and a search with them finds an identical vector first."""
    results: list[tuple[bool, str]] = []
    total = count(client, name)
    results.append((total == len(items), f"points: {total} (slice rows: {len(items)})"))
    via_alias = count(client, alias)
    where = f"through the alias {alias}" if alias != name else "by collection name (no alias)"
    results.append((via_alias == total, f"points {where}: {via_alias}"))
    expected = Counter(item.product_type for item in items)
    wrong = [t for t, n in sorted(expected.items()) if count(client, name, product_type=t) != n]
    results.append(
        (not wrong, f"per product_type counts match the slice: {len(expected) - len(wrong)}/{len(expected)}")
    )
    colours = Counter(item.color.lower() for item in items if item.color)
    if colours:
        colour, n = colours.most_common(1)[0]
        found = count(client, name, color=colour)
        results.append((found == n, f"color = {colour!r}: {found} (slice: {n})"))
    schema = client.get_collection(name).payload_schema or {}
    keyword = sorted(f for f, info in schema.items() if getattr(info.data_type, "value", info.data_type) == "keyword")
    results.append((keyword == sorted(KEYWORD_FIELDS), f"keyword payload indexes: {', '.join(keyword) or 'none'}"))
    results.append((has_bm25_index(schema), f"text index with BM25 scoring on {TEXT_FIELD}"))
    picked = random.Random(seed).sample(list(items), min(sample, len(items)))  # noqa: S311 not crypto
    records = client.retrieve(name, ids=[point_id(i.item_id) for i in picked], with_vectors=True, with_payload=True)
    by_item = {r.payload["item_id"]: r for r in records}
    for vector_name in NAMED:
        stored, searched = 0, 0
        for item in picked:
            record = by_item.get(item.item_id)
            if record is None:
                continue
            mine = getattr(embeddings, vector_name)[embeddings.row(item.item_id)]
            theirs = np.asarray(record.vector[vector_name], dtype=np.float32)
            stored += float(np.dot(mine, theirs)) >= 0.9999
            exact = qm.SearchParams(exact=True)  # this checks storage, not HNSW recall (M4 measures that)
            hit = client.query_points(name, query=mine.tolist(), using=vector_name, limit=1, search_params=exact)
            hit = hit.points[0]
            searched += hit.score >= 0.9999
        results.append((stored == len(picked), f"{vector_name}: stored vector = file's for {stored}/{len(picked)}"))
        results.append((searched == len(picked), f"{vector_name}: search finds it first for {searched}/{len(picked)}"))
    return results


def index(
    client: QdrantClient,
    name: str,
    alias: str | None,
    items: Sequence[CatalogItem],
    embeddings: Embeddings,
    report: Callable[[str], None] = print,
) -> dict:
    """The whole run: collection, upsert, alias (None: leave every alias alone, M4's challenger, D25). Returns what
    happened, for the evidence."""
    outcome = ensure_collection(client, name, embeddings.dim)
    before = count(client, name)
    report(f"collection {name}: {outcome}, {before} points before")
    written = upsert(client, name, items, embeddings)
    after = count(client, name)
    report(f"upserted {written} points, {after} points after")
    moved = point_alias(client, alias, name) if alias else "not touched"
    return {"collection": outcome, "before": before, "upserted": written, "after": after, "alias": moved}
