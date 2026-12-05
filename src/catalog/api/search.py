"""Search over the alias (D20, D21): text, picture and similar-to-an-item queries, with keyword filters.

The encoder runs under a lock: one model call at a time per process (torch already uses every core for one batch,
and two at once only fight over them). Qdrant is always addressed through the alias, never a collection name.
"""

import re
import threading
from dataclasses import dataclass, field

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client import models as qm

from catalog import encoders, index
from catalog.api.contracts import Filters, Hit, Vector

# The same rule as scripts/abo.py IMAGE_PATH (a unit test keeps them equal): only such paths become URLs
IMAGE_PATH = re.compile(r"^[0-9a-f]{2}/[0-9a-f]{6,64}\.(?:jpg|png)$")
ITEM_ID = re.compile(r"^[A-Za-z0-9]{1,20}$")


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

    def _query(self, vector: np.ndarray, using: Vector, limit: int, flt: qm.Filter | None) -> list[Hit]:
        try:
            response = self.client.query_points(
                self.alias, query=vector.tolist(), using=using, limit=limit, query_filter=flt, with_payload=True
            )
        except Exception as exc:
            raise BackendUnavailable(type(exc).__name__) from None
        return self._hits(response.points)

    def text(self, query: str, limit: int, using: Vector, filters: Filters) -> list[Hit]:
        with self.lock:
            vector = self.encoder.embed_texts([query])[0]
        return self._query(vector, using, limit, build_filter(filters))

    def image(self, data: bytes, limit: int, using: Vector, filters: Filters) -> list[Hit]:
        with self.lock:
            vector = self.encoder.embed_images([data])[0]
        return self._query(vector, using, limit, build_filter(filters))

    def similar(self, item_id: str, limit: int, using: Vector, filters: Filters) -> list[Hit] | None:
        """Items nearest to a catalog item's stored vector, the item itself left out; None if it isn't indexed."""
        if not ITEM_ID.match(item_id):
            return None
        try:
            records = self.client.retrieve(self.alias, ids=[index.point_id(item_id)], with_vectors=[using])
        except Exception as exc:
            raise BackendUnavailable(type(exc).__name__) from None
        if not records:
            return None
        vector = np.asarray(records[0].vector[using], dtype=np.float32)
        return self._query(vector, using, limit, build_filter(filters, exclude_item=item_id))

    def points(self) -> int:
        try:
            return self.client.count(self.alias, exact=True).count
        except Exception as exc:
            raise BackendUnavailable(type(exc).__name__) from None
