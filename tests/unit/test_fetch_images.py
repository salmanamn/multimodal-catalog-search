"""Downloading the slice's images (D4) from a local HTTP server that plays the ABO bucket."""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import abo
import fetch_images
import pytest
from conftest import image_path

JPEG = b"\xff\xd8\xff\xe0" + b"jpeg-body" * 10
PNG = b"\x89PNG\r\n\x1a\n" + b"png-body" * 10


class Bucket(BaseHTTPRequestHandler):
    files: ClassVar[dict[str, bytes]] = {}
    flaky: ClassVar[dict[str, int]] = {}  # path -> how many 500s before it answers
    requests: ClassVar[list[str]] = []

    def do_GET(self):
        Bucket.requests.append(self.path)
        if Bucket.flaky.get(self.path, 0) > 0:
            Bucket.flaky[self.path] -= 1
            self.send_response(500)
            self.end_headers()
            return
        body = Bucket.files.get(self.path)
        self.send_response(200 if body is not None else 404)
        self.end_headers()
        if body is not None:
            self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def bucket():
    Bucket.files, Bucket.flaky, Bucket.requests = {}, {}, []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Bucket)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def items(*paths: str) -> list[abo.Item]:
    return [abo.Item(f"B{n}", f"i{n}", p, 200, 256, "CHAIR", "", "", "x") for n, p in enumerate(paths)]


def serve(path: str, body: bytes) -> None:
    Bucket.files[f"/images/small/{path}"] = body


def test_urls_only_from_http_bases_and_safe_paths():
    assert (
        fetch_images.url_for("https://b.example/", "8c/8ccb5859.jpg")
        == "https://b.example/images/small/8c/8ccb5859.jpg"
    )
    with pytest.raises(ValueError, match="http"):
        fetch_images.url_for("file:///etc", "8c/8ccb5859.jpg")
    with pytest.raises(ValueError, match="unsafe"):
        fetch_images.url_for("https://b.example", "../8ccb5859.jpg")


def test_files_must_be_the_image_their_suffix_says():
    fetch_images.check_bytes("8c/8ccb5859.jpg", JPEG)
    fetch_images.check_bytes("8c/8ccb5859.png", PNG)
    with pytest.raises(ValueError, match="not a JPG"):
        fetch_images.check_bytes("8c/8ccb5859.jpg", PNG)
    with pytest.raises(ValueError, match="larger than"):
        fetch_images.check_bytes("8c/8ccb5859.jpg", JPEG + b"x" * fetch_images.MAX_BYTES)


def test_sums_file_roundtrip_in_sha256sum_format(tmp_path):
    found = {"8c/8ccb5859.jpg": "a" * 64, "01/01020304.png": "b" * 64}
    fetch_images.write_sums(found, tmp_path / "s")
    assert (tmp_path / "s").read_text().splitlines()[0] == "b" * 64 + "  small/01/01020304.png"
    assert fetch_images.read_sums(tmp_path / "s") == found
    (tmp_path / "s").write_text("abc small/x.jpg\n")
    with pytest.raises(ValueError, match="not '<sha256>  small/<path>'"):
        fetch_images.read_sums(tmp_path / "s")


def test_record_then_verify(bucket, tmp_path):
    a, b = image_path(1), image_path(2).replace(".jpg", ".png")
    serve(a, JPEG)
    serve(b, PNG)
    first = fetch_images.run(bucket, items(a, b), tmp_path, None, workers=2, attempts=1, backoff=0)
    assert [r[3] for r in first] == ["fetched", "fetched"]
    assert (tmp_path / "small" / a).read_bytes() == JPEG
    sums = {r[0]: r[1] for r in first}
    again = fetch_images.run(bucket, items(a, b), tmp_path, sums, workers=2, attempts=1, backoff=0)
    assert [r[3] for r in again] == ["present", "present"]
    assert len(Bucket.requests) == 2  # nothing downloaded twice
    assert "fetched: 0, already present: 2, failed: 0" in fetch_images.summary(again, recorded=False)


def test_a_damaged_local_file_is_downloaded_again(bucket, tmp_path):
    a = image_path(1)
    serve(a, JPEG)
    sums = {a: fetch_images.sha256(JPEG)}
    (tmp_path / "small" / a).parent.mkdir(parents=True)
    (tmp_path / "small" / a).write_bytes(JPEG[:5])
    [result] = fetch_images.run(bucket, items(a), tmp_path, sums, workers=1, attempts=1, backoff=0)
    assert result[3] == "fetched"
    assert (tmp_path / "small" / a).read_bytes() == JPEG


def test_a_changed_remote_file_fails_the_checksum_and_is_not_kept(bucket, tmp_path):
    a = image_path(1)
    serve(a, JPEG + b"changed")
    [result] = fetch_images.run(bucket, items(a), tmp_path, {a: fetch_images.sha256(JPEG)}, 1, 1, 0)
    assert result[3] == "FAIL checksum differs from dataset/images.sha256"
    assert not (tmp_path / "small" / a).exists()


def test_missing_and_non_image_files_fail(bucket, tmp_path):
    a, b = image_path(1), image_path(2)
    serve(b, b"<html>error page</html>")
    results = fetch_images.run(bucket, items(a, b), tmp_path, None, workers=2, attempts=1, backoff=0)
    assert results[0][3].startswith("FAIL HTTPError")
    assert results[1][3] == f"FAIL ValueError: {b}: not a JPG file"
    assert not list(tmp_path.rglob("*.jpg*"))  # no partial or bad file left behind


def test_server_errors_are_retried(bucket, tmp_path):
    a = image_path(1)
    serve(a, JPEG)
    Bucket.flaky[f"/images/small/{a}"] = 2
    [result] = fetch_images.run(bucket, items(a), tmp_path, None, workers=1, attempts=3, backoff=0)
    assert result[3] == "fetched"
    assert len(Bucket.requests) == 3


def test_a_404_is_not_retried(bucket, tmp_path):
    [result] = fetch_images.run(bucket, items(image_path(1)), tmp_path, None, workers=1, attempts=5, backoff=0)
    assert result[3].startswith("FAIL HTTPError")
    assert len(Bucket.requests) == 1
