"""Against a running Qdrant (D6, D9): CI's service container, or the laptop's compose with
`uv run --env-file .env pytest -m integration`."""

import os

import pytest
import smoke_qdrant

pytestmark = pytest.mark.integration

URL = os.environ.get("QDRANT_URL", "http://127.0.0.1:6333").rstrip("/")
KEY = os.environ.get("QDRANT_API_KEY", "")


@pytest.fixture(scope="module", autouse=True)
def needs_a_key():
    if len(KEY) < 32:
        pytest.fail("QDRANT_API_KEY is missing or short (at least 32 characters)")


def test_probe_needs_no_key():
    assert smoke_qdrant.status(f"{URL}/readyz") == 200


def test_api_refuses_no_key_and_a_wrong_key():
    assert smoke_qdrant.status(f"{URL}/collections") == 401
    assert smoke_qdrant.status(f"{URL}/collections", "not-the-key") in (401, 403)


def test_api_answers_with_the_key():
    assert smoke_qdrant.status(f"{URL}/collections", KEY) == 200


def test_server_is_the_pinned_minor():
    assert smoke_qdrant.server_version(URL, KEY).startswith("1.20.")


def test_roundtrip_returns_the_nearest_point_and_cleans_up():
    nearest, left = smoke_qdrant.roundtrip(URL, KEY)
    assert nearest == 2
    assert left == []
