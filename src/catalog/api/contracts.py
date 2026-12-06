"""Request and response contracts (D18). Requests refuse unknown fields; sizes are bounded; the same shapes go into
the OpenAPI document that API Management imports later (M6)."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MAX_LIMIT = 50
MAX_QUERY = 200
MAX_VALUES = 20  # per filter field

Keyword = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
# What a query is scored against (catalog/profile.py, D26). Leaving it out takes the profile's default (D27).
TextVector = Literal["image", "title", "hybrid", "hybrid-bm25"]
ImageVector = Literal["image", "title", "hybrid"]  # pictures and similar items: no words for BM25


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Filters(Strict):
    """Exact values; a field with several values matches any of them, fields combine with AND."""

    product_type: list[Keyword] = Field(default_factory=list, max_length=MAX_VALUES)
    color: list[Keyword] = Field(default_factory=list, max_length=MAX_VALUES)
    brand: list[Keyword] = Field(default_factory=list, max_length=MAX_VALUES)


class TextSearch(Strict):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUERY)]
    limit: int = Field(10, ge=1, le=MAX_LIMIT)
    vector: TextVector | None = None  # None: the profile's default for text queries
    filters: Filters = Field(default_factory=Filters)


class Hit(BaseModel):
    item_id: str
    score: float
    product_type: str
    item_name: str
    color: str | None = None
    brand: str | None = None
    image_url: str | None = None


class SearchResponse(BaseModel):
    results: list[Hit]
    model: str
    vector: TextVector  # the scoring used, the default resolved; hybrid scores are fused ranks, not cosines
    took_ms: float


class ErrorResponse(BaseModel):
    error: str
    fields: list[str] = Field(default_factory=list)


class Ready(BaseModel):
    status: Literal["ready"]
    model: str
    points: int
