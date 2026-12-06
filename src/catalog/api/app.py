"""The FastAPI app (D17 to D21).

    uv run --env-file .env uvicorn --factory catalog.api.app:create_app_from_env --host 127.0.0.1 --port 8000

POST /v1/search/text      JSON TextSearch
POST /v1/search/image     multipart: file (JPEG/PNG/WebP, at most 2 MB) + limit, vector, product_type, color, brand
GET  /v1/items/{item_id}/similar?limit=&vector=&product_type=&color=&brand=
GET  /healthz             the process answers
GET  /readyz              the encoder is loaded and the alias answers with at least one point

`vector` picks the scoring (catalog/profile.py: image, title, hybrid, and hybrid-bm25 for text); left out, the search
profile's default for that kind of query applies (D27), and the response says which was used.

Errors are JSON `{"error": <fixed text>, "fields": [<field names>]}`; nothing the client sent is echoed (D18). The one
exception is a body over the size limit, refused before the app sees it: Starlette's plain-text 413 (D19).
Endpoints are plain `def`: FastAPI runs them in its thread pool, so a model call doesn't block the event loop.
"""

import logging
import os
import re
import time
import warnings
from typing import Annotated

from fastapi import FastAPI, File, Form, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from qdrant_client import QdrantClient
from starlette.exceptions import HTTPException

from catalog import encoders
from catalog.api import images
from catalog.api.contracts import (
    MAX_LIMIT,
    ErrorResponse,
    Filters,
    ImageVector,
    Ready,
    SearchResponse,
    TextSearch,
    TextVector,
)
from catalog.api.search import BackendUnavailable, Searcher
from catalog.api.settings import Settings

log = logging.getLogger("catalog.api")
# The key crosses plain HTTP to 127.0.0.1 or, on Azure, inside the Container Apps environment only (D6)
warnings.filterwarnings("ignore", message="Api key is used with an insecure connection")
JSON_LIMIT = 16 * 1024  # bytes of request body for the JSON and GET endpoints
UPLOAD_LIMIT = images.MAX_BYTES + 64 * 1024  # the picture plus multipart overhead and the small form fields
FIELD_NAME = re.compile(r"^[a-z_]{1,30}$")
KNOWN_FIELDS = {"query", "limit", "vector", "filters", "product_type", "color", "brand", "file", "item_id"}
ERRORS = {
    400: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    413: {"model": ErrorResponse},
    415: {"model": ErrorResponse},
    422: {"model": ErrorResponse},
    503: {"model": ErrorResponse},
}


def error(status: int, message: str, fields: list[str] | None = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": message, "fields": fields or []})


def field_path(loc: tuple) -> str:
    """Where a validation error is, by known field names and list positions only: an unknown key the client sent
    becomes `<unknown>`, so the response can't carry the client's text."""
    if loc and loc[0] in ("body", "query", "path", "form"):
        loc = loc[1:]  # where the value came from; "query" is also a field name, so only the first part
    parts = []
    for part in loc:
        if isinstance(part, int):
            parts.append(str(part))
        elif isinstance(part, str) and FIELD_NAME.match(part) and part in KNOWN_FIELDS:
            parts.append(part)
        else:
            parts.append("<unknown>")
    return ".".join(parts) or "<request>"


def filters_from(product_type: list[str], color: list[str], brand: list[str]) -> Filters:
    return Filters(product_type=product_type, color=color, brand=brand)


def build_encoder(settings: Settings) -> encoders.Encoder:
    if settings.encoder == "fake":
        return encoders.FakeEncoder(dim=settings.fake_dim)
    return encoders.load(settings.encoder, threads=settings.threads)


def create_app(settings: Settings, encoder: encoders.Encoder | None = None, client: QdrantClient | None = None):
    encoder = encoder or build_encoder(settings)
    client = client or QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key, timeout=10)
    searcher = Searcher(client, settings.alias, encoder, settings.image_base)
    app = FastAPI(
        title="Multimodal catalog search",
        version="0.4.0",
        max_body_size=JSON_LIMIT,
        form_limits={"max_files": 1, "max_fields": 3 * 20 + 2, "max_part_size": 1024},
    )
    app.state.searcher = searcher

    @app.exception_handler(RequestValidationError)
    def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = sorted(
            {"<body>" if e.get("type") == "json_invalid" else field_path(tuple(e.get("loc", ()))) for e in exc.errors()}
        )
        return error(422, "invalid request", fields)

    @app.exception_handler(HTTPException)
    def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        messages = {404: "not found", 405: "method not allowed", 413: "request body too large"}
        return error(exc.status_code, messages.get(exc.status_code, "bad request"))

    @app.exception_handler(images.ImageRejected)
    def rejected(_: Request, exc: images.ImageRejected) -> JSONResponse:
        return error(exc.status, exc.message)

    @app.exception_handler(BackendUnavailable)
    def unavailable(_: Request, exc: BackendUnavailable) -> JSONResponse:
        log.warning("search backend unavailable: %s", exc)  # the exception class only (search.py)
        return error(503, "search backend unavailable")

    def respond(hits, using: TextVector, started: float) -> SearchResponse:
        took = round((time.perf_counter() - started) * 1000, 1)
        return SearchResponse(results=hits, model=encoder.name, vector=using, took_ms=took)

    @app.post("/v1/search/text", response_model=SearchResponse, responses=ERRORS)
    def search_text(body: TextSearch) -> SearchResponse:
        started = time.perf_counter()
        using = body.vector or settings.text_vector
        hits = searcher.text(body.query, body.limit, using, body.filters)
        return respond(hits, using, started)

    @app.post("/v1/search/image", response_model=SearchResponse, responses=ERRORS, max_body_size=UPLOAD_LIMIT)
    def search_image(
        file: Annotated[UploadFile, File()],
        limit: Annotated[int, Form(ge=1, le=MAX_LIMIT)] = 10,
        vector: Annotated[ImageVector | None, Form()] = None,
        product_type: Annotated[list[str], Form()] = [],  # noqa: B006 FastAPI copies defaults per request
        color: Annotated[list[str], Form()] = [],  # noqa: B006
        brand: Annotated[list[str], Form()] = [],  # noqa: B006
    ) -> SearchResponse:
        started = time.perf_counter()
        data = file.file.read(images.MAX_BYTES + 1)
        images.check(data)
        try:
            filters = filters_from(product_type, color, brand)
        except ValidationError as exc:
            raise RequestValidationError(exc.errors()) from None
        using = vector or settings.image_vector
        hits = searcher.image(data, limit, using, filters)
        return respond(hits, using, started)

    @app.get("/v1/items/{item_id}/similar", response_model=SearchResponse, responses=ERRORS)
    def similar(
        item_id: str,
        limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 10,
        vector: Annotated[ImageVector | None, Query()] = None,
        product_type: Annotated[list[str], Query()] = [],  # noqa: B006
        color: Annotated[list[str], Query()] = [],  # noqa: B006
        brand: Annotated[list[str], Query()] = [],  # noqa: B006
    ) -> SearchResponse:
        started = time.perf_counter()
        try:
            filters = filters_from(product_type, color, brand)
        except ValidationError as exc:
            raise RequestValidationError(exc.errors()) from None
        using = vector or settings.similar_vector
        hits = searcher.similar(item_id, limit, using, filters)
        if hits is None:
            raise HTTPException(404)
        return respond(hits, using, started)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/readyz", response_model=Ready, responses={503: {"model": ErrorResponse}})
    def readyz():
        try:
            points = searcher.points()
        except BackendUnavailable as exc:
            log.warning("not ready: %s", exc)
            return error(503, "not ready")
        if points < 1:
            return error(503, "not ready")
        return Ready(status="ready", model=encoder.name, points=points)

    return app


def create_app_from_env() -> FastAPI:
    """uvicorn's --factory entry point: settings from the environment, the real encoder unless ENCODER=fake."""
    logging.basicConfig(level=logging.INFO)
    return create_app(Settings.from_env(os.environ))
