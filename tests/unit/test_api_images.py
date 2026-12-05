"""Uploaded pictures (D19): size, format by magic bytes, dimensions, unreadable files; through the API and directly."""

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from qdrant_client import QdrantClient
from test_api import DIM, settings

from catalog import encoders
from catalog.api import images
from catalog.api.app import create_app


def encode(size: tuple[int, int], fmt: str) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (10, 20, 30)).save(buffer, fmt)
    return buffer.getvalue()


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_accepted_formats(fmt):
    assert images.check(encode((40, 30), fmt)) == fmt


@pytest.mark.parametrize("fmt", ["GIF", "BMP", "TIFF"])
def test_other_formats_are_415(fmt):
    with pytest.raises(images.ImageRejected) as rejected:
        images.check(encode((40, 30), fmt))
    assert rejected.value.status == 415


def test_a_png_named_jpeg_is_judged_by_its_bytes():
    assert images.check(encode((10, 10), "PNG")) == "PNG"


def test_empty_oversize_and_huge_pictures():
    with pytest.raises(images.ImageRejected) as rejected:
        images.check(b"")
    assert rejected.value.status == 400
    with pytest.raises(images.ImageRejected) as rejected:
        images.check(b"\xff\xd8\xff" + b"\0" * images.MAX_BYTES)
    assert rejected.value.status == 413
    with pytest.raises(images.ImageRejected) as rejected:
        images.check(encode((images.MAX_SIDE + 1, 8), "PNG"))
    assert (rejected.value.status, rejected.value.message) == (413, "the picture is larger than 4096 pixels on a side")
    assert images.check(encode((images.MAX_SIDE, 8), "PNG")) == "PNG"


def test_truncated_and_fake_pictures_are_400():
    for data in (encode((50, 50), "PNG")[:60], b"\xff\xd8\xff" + b"not a jpeg", b"RIFF\0\0\0\0WEBPjunk"):
        with pytest.raises(images.ImageRejected) as rejected:
            images.check(data)
        assert (rejected.value.status, rejected.value.message) == (400, "the file is not a readable picture")


@pytest.fixture
def api():
    app = create_app(settings(), encoders.FakeEncoder(dim=DIM), QdrantClient(":memory:"))
    return TestClient(app, raise_server_exceptions=False)


def test_the_api_answers_with_the_rejection(api):
    response = api.post("/v1/search/image", files={"file": ("x.gif", encode((5, 5), "GIF"), "image/gif")})
    assert response.status_code == 415
    assert response.json() == {"error": "only JPEG, PNG or WebP pictures are accepted", "fields": []}


def test_an_upload_over_the_body_limit_is_refused_before_parsing(api):
    response = api.post("/v1/search/image", files={"file": ("x.jpg", b"\xff\xd8\xff" + b"\0" * (3 * 1024 * 1024))})
    assert response.status_code == 413  # Starlette's limit answers in plain text (D19)


def test_a_file_just_over_the_size_cap_gets_the_json_413(api):
    response = api.post("/v1/search/image", files={"file": ("x.jpg", b"\xff\xd8\xff" + b"\0" * images.MAX_BYTES)})
    assert response.status_code == 413
    assert response.json() == {"error": f"the file is larger than {images.MAX_BYTES} bytes", "fields": []}


def test_a_second_file_is_refused(api):
    files = [("file", ("a.png", encode((5, 5), "PNG"))), ("file", ("b.png", encode((5, 5), "PNG")))]
    assert api.post("/v1/search/image", files=files).status_code in (400, 413, 422)
