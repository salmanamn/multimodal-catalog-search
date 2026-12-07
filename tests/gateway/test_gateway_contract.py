"""The gateway contract (D37): what a client of the search service may rely on at the edge, whichever gateway serves
it — the nginx stand-in now, API Management in M6. Only the gateway's base URL and two subscription keys are needed:

    uv run --env-file .env pytest -m gateway          (GATEWAY_URL, GATEWAY_KEY_PRIMARY, GATEWAY_KEY_SECONDARY)

The API behind it must be ready with the slice indexed (real or fake vectors: nothing here depends on ranking). The
rate-limit test runs last and waits for the limit to recover.
"""

import io
import os
import re
import time

import abo
import httpx2
import pytest
import versions
from PIL import Image

pytestmark = pytest.mark.gateway

URL = os.environ.get("GATEWAY_URL", "http://127.0.0.1:8080")
PRIMARY = os.environ.get("GATEWAY_KEY_PRIMARY", "")
SECONDARY = os.environ.get("GATEWAY_KEY_SECONDARY", "")
HEADER = "Ocp-Apim-Subscription-Key"
STATUS = "/status-0123456789abcdef"
REQUEST_ID = re.compile(r"^[0-9a-f]{32}$")


@pytest.fixture(scope="module")
def client():
    if len(PRIMARY) < 32 or len(SECONDARY) < 32:
        pytest.fail("GATEWAY_KEY_PRIMARY and GATEWAY_KEY_SECONDARY are needed (run with --env-file .env)")
    with httpx2.Client(base_url=URL, timeout=60) as session:
        yield session


@pytest.fixture(scope="module")
def item_id() -> str:
    return abo.read_slice(versions.ROOT / "dataset" / "slice.csv")[0].item_id


def key(value: str = PRIMARY) -> dict[str, str]:
    return {HEADER: value}


def jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 60, 30)).save(buffer, "JPEG")
    return buffer.getvalue()


def gateway_error(response, status: int) -> dict:
    """A gateway-made error: the status, JSON in APIM's shape, a request id."""
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    assert set(body) == {"statusCode", "message"} and body["statusCode"] == status
    assert REQUEST_ID.match(response.headers.get("x-request-id", ""))
    return body


def test_the_status_endpoint_needs_no_key(client):
    response = client.get(STATUS)
    assert response.status_code == 200


def test_a_missing_key_is_refused(client):
    body = gateway_error(client.post("/v1/search/text", json={"query": "sofa"}), 401)
    assert "missing" in body["message"]


def test_a_wrong_key_is_refused(client):
    body = gateway_error(client.post("/v1/search/text", json={"query": "sofa"}, headers=key("x" * 64)), 401)
    assert "invalid" in body["message"]


def test_the_key_must_match_exactly(client):
    for near in sorted({PRIMARY[:-1], PRIMARY + "0", PRIMARY.swapcase()} - {PRIMARY}):
        gateway_error(client.post("/v1/search/text", json={"query": "sofa"}, headers=key(near)), 401)


@pytest.mark.parametrize("which", ["primary", "secondary"])
def test_both_keys_reach_the_api(client, which):
    response = client.post(
        "/v1/search/text", json={"query": "sofa", "limit": 3}, headers=key(PRIMARY if which == "primary" else SECONDARY)
    )
    assert response.status_code == 200
    assert len(response.json()["results"]) == 3
    assert REQUEST_ID.match(response.headers["x-request-id"])


def test_a_picture_upload_passes(client):
    files = {"file": ("p.jpg", jpeg(), "image/jpeg")}
    response = client.post("/v1/search/image", files=files, data={"limit": "2"}, headers=key())
    assert response.status_code == 200
    assert len(response.json()["results"]) == 2


def test_similar_items_pass_with_their_query_string(client, item_id):
    response = client.get(f"/v1/items/{item_id}/similar", params={"limit": 4}, headers=key())
    assert response.status_code == 200
    assert len(response.json()["results"]) == 4


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/healthz"),
        ("GET", "/readyz"),
        ("GET", "/openapi.json"),
        ("GET", "/docs"),
        ("GET", "/v1/search/text"),
        ("DELETE", "/v1/search/image"),
        ("POST", "/v1/items/B000BIZF06/similar"),
        ("GET", "/v1/items/not-an-id!/similar"),
        ("GET", "/v1/items/B000BIZF06/similar/extra"),
        ("GET", "/"),
    ],
)
def test_only_the_three_operations_are_routed(client, method, path):
    """The API's health, OpenAPI and docs routes stay inside; a wrong method is not an operation either."""
    gateway_error(client.request(method, path, headers=key()), 404)


def test_an_unknown_route_is_not_found_even_without_a_key(client):
    gateway_error(client.get("/admin"), 404)


def test_a_body_over_the_limit_is_refused_at_the_edge(client):
    big = b"\xff\xd8\xff" + b"\0" * (3 * 1024 * 1024)
    response = client.post("/v1/search/image", files={"file": ("big.jpg", big, "image/jpeg")}, headers=key())
    gateway_error(response, 413)


def test_the_apis_own_errors_pass_through_unchanged(client):
    response = client.post("/v1/search/text", json={"query": "sofa", "limit": 99}, headers=key())
    assert response.status_code == 422
    assert set(response.json()) == {"error", "fields"}  # the API's shape (D18), not the gateway's
    response = client.get("/v1/items/B000NOTREAL/similar", headers=key())
    assert response.status_code == 404
    assert set(response.json()) == {"error", "fields"}


def test_no_server_version_and_no_backend_header(client):
    response = client.post("/v1/search/text", json={"query": "sofa", "limit": 1}, headers=key())
    server = response.headers.get("server", "")
    assert not re.search(r"\d", server), server
    assert "uvicorn" not in server.lower()
    assert response.headers.get("x-content-type-options") == "nosniff"


def test_requests_over_the_rate_limit_get_429_then_recover(client):
    """Cheap requests (an unknown item: one point lookup) as fast as possible: beyond the burst some are refused
    with 429 and Retry-After; a few seconds later the subscription is served again."""
    statuses, limited = [], None
    for _ in range(150):
        response = client.get("/v1/items/B000NOTREAL/similar", headers=key())
        statuses.append(response.status_code)
        if response.status_code == 429 and limited is None:
            limited = response
    assert set(statuses) <= {404, 429}
    assert limited is not None, "no 429 in 150 requests"
    gateway_error(limited, 429)
    assert int(limited.headers["retry-after"]) >= 1
    time.sleep(3)
    assert client.get("/v1/items/B000NOTREAL/similar", headers=key()).status_code == 404
