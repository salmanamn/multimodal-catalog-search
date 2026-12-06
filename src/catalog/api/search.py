"""Search over the alias (D20, D21, D26): text, picture and similar-to-an-item queries, with keyword filters.

A query is scored against one source or several (catalog/profile.py SOURCES): `image` and `title` are the named
vectors, `bm25` is Qdrant's BM25 over the item names (a text query on the full-text index, Qdrant 1.20). Several
sources are merged by reciprocal rank fusion: one prefetch per source, each with the same filter, then RRF (k = 60).

The encoder runs under a lock: one model call at a time per process (torch already uses every core for one batch,
and two at once only fight over them). Qdrant is always addressed through the alias, never a collection name.
The `search_*` methods take vectors already computed, so the eval (D24) measures exactly what the API serves.
"""

import re
import threading
from dataclasses import dataclass, field

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client import models as qm

from catalog import encoders, index
from catalog.api.contracts import Filters, Hit
from catalog.profile import IMAGE_VECTORS, SOURCES

# The same rule as scripts/abo.py IMAGE_PATH (a unit test keeps them equal): only such paths become URLs
IMAGE_PATH = re.compile(r"^[0-9a-f]{2}/[0-9a-f]{6,64}\.(?:jpg|png)$")
ITEM_ID = re.compile(r"^[A-Za-z0-9]{1,20}$")
RRF_K = 60  # the constant of the original RRF paper; Qdrant's own default is smaller
PREFETCH = 50  # candidates per source before fusion (= the largest limit a request may ask for)
BM25 = qm.Bm25Params(k=1.2, b=0.75)  # the usual BM25 values, given explicitly (server defaults aren't documented)


class BackendUnavailable(Exception):
    """Qdrant didn't answer (down, timeout, wrong key, alias missing): the API answers 503."""


def build_filter(filters: Filters, exclude_item: str | None = None) -> qm.Filter | None:
    must: list[qm.Condition] = []
    for name in ("product_type", "color", "brand"):
        values = getattr(filters, name)
        if name == "color":
            values = [v.lower() for v in values]  # stored lower case (D13)
        if values:
            must.append(qm.FieldCondition(key=name, match=qm.MatchAny(any=list(dict.fromkeys(values)))))
    must_not: list[qm.Condition] = []
    if exclude_item is not None:
        must_not.append(qm.HasIdCondition(has_id=[index.point_id(exclude_item)]))
    if not must and not must_not:
        return None
    return qm.Filter(must=must or None, must_not=must_not or None)


def text_query(text: str) -> qm.TextQuery:
    return qm.TextQuery(text=qm.TextQueryInput(query=text, scoring=qm.Bm25Scoring(bm25=BM25)))


def using_of(source: str) -> str:
    """The named vector, or for BM25 the payload field of the full-text index."""
    return index.TEXT_FIELD if source == "bm25" else source


@dataclass
class Searcher:
    client: QdrantClient
    alias: str
    encoder: encoders.Encoder
    image_base: str
    lock: threading.Lock = field(default_factory=threading.Lock)

    def image_url(self, path: object) -> str | None:
        return f"{self.image_base}/{path}" if isinstance(path, str) and IMAGE_PATH.match(path) else None

    def _hits(self, points) -> list[Hit]:
        hits = []
        for point in points:
            payload = point.payload or {}
            hits.append(
                Hit(
                    item_id=payload.get("item_id", ""),
                    score=round(float(point.score), 6),
                    product_type=payload.get("product_type", ""),
                    item_name=payload.get("item_name", ""),
                    color=payload.get("color"),
                    brand=payload.get("brand"),
                    image_url=self.image_url(payload.get("path")),
                )
            )
        return hits

    def run(self, queries: dict[str, object], limit: int, flt: qm.Filter | None) -> list[Hit]:
        """One source: a plain query. Several: a prefetch per source (each filtered), fused by RRF."""
        try:
            if len(queries) == 1:
                ((source, query),) = queries.items()
                response = self.client.query_points(
                    self.alias, query=query, using=using_of(source), limit=limit, query_filter=flt, with_payload=True
                )
            else:
                prefetch = [
                    qm.Prefetch(query=query, using=using_of(source), limit=max(limit, PREFETCH), filter=flt)
                    for source, query in queries.items()
                ]
                response = self.client.query_points(
                    self.alias,
                    prefetch=prefetch,
                    query=qm.RrfQuery(rrf=qm.Rrf(k=RRF_K)),
                    limit=limit,
                    query_filter=flt,
                    with_payload=True,
                )
        except Exception as exc:
            raise BackendUnavailable(type(exc).__name__) from None
        return self._hits(response.points)

    def embed_text(self, query: str) -> np.ndarray:
        with self.lock:
            return self.encoder.embed_texts([query])[0]

    def embed_image(self, data: bytes) -> np.ndarray:
        with self.lock:
            return self.encoder.embed_images([data])[0]

    def search_text(self, vector: np.ndarray, query: str, limit: int, using: str, filters: Filters) -> list[Hit]:
        queries = {s: text_query(query) if s == "bm25" else vector.tolist() for s in SOURCES[using]}
        return self.run(queries, limit, build_filter(filters))

    def search_image(self, vector: np.ndarray, limit: int, using: str, filters: Filters) -> list[Hit]:
        if using not in IMAGE_VECTORS:
            raise ValueError(f"{using!r} can't score a picture")
        return self.run({s: vector.tolist() for s in SOURCES[using]}, limit, build_filter(filters))

    def text(self, query: str, limit: int, using: str, filters: Filters) -> list[Hit]:
        return self.search_text(self.embed_text(query), query, limit, using, filters)

    def image(self, data: bytes, limit: int, using: str, filters: Filters) -> list[Hit]:
        return self.search_image(self.embed_image(data), limit, using, filters)

    def similar(self, item_id: str, limit: int, using: str, filters: Filters) -> list[Hit] | None:
        """Items nearest to a catalog item's stored vectors, the item itself left out; None if it isn't indexed."""
        if using not in IMAGE_VECTORS:
            raise ValueError(f"{using!r} can't score a catalog item")
        if not ITEM_ID.match(item_id):
            return None
        sources = SOURCES[using]
        try:
            records = self.client.retrieve(self.alias, ids=[index.point_id(item_id)], with_vectors=list(sources))
        except Exception as exc:
            raise BackendUnavailable(type(exc).__name__) from None
        if not records:
            return None
        queries = {s: np.asarray(records[0].vector[s], dtype=np.float32).tolist() for s in sources}
        return self.run(queries, limit, build_filter(filters, exclude_item=item_id))

    def points(self) -> int:
        try:
            return self.client.count(self.alias, exact=True).count
        except Exception as exc:
            raise BackendUnavailable(type(exc).__name__) from None
