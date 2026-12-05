"""Downloading model files (D11) from a local HTTP server that plays the Hub: redirects, resumed transfers, a server
that ignores Range, broken connections, wrong or oversized files, and the tree listing."""

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import fetch_model
import pytest

from catalog import manifest

REVISION = "0123456789abcdef0123456789abcdef01234567"
WEIGHTS = bytes(range(256)) * 40  # 10,240 bytes
CONFIG = b'{"model_cfg": {}}\n'


def git_sha1(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()  # noqa: S324 git's blob id


def pinned_text(weights: bytes = WEIGHTS) -> str:
    return (
        f"id m1\nrepo owner/name\nrevision {REVISION}\nlicence apache-2.0\ndim 4\n"
        f"file config.json {len(CONFIG)} git-sha1 {git_sha1(CONFIG)}\n"
        f"file weights.safetensors {len(weights)} sha256 {hashlib.sha256(weights).hexdigest()}\n"
    )


class Hub(BaseHTTPRequestHandler):
    files: ClassVar[dict[str, bytes]] = {}
    break_after: ClassVar[dict[str, list[int]]] = {}  # path -> byte counts at which successive replies stop short
    ignore_range: ClassVar[bool] = False
    requests: ClassVar[list[tuple[str, str]]] = []

    def do_GET(self):
        Hub.requests.append((self.path, self.headers.get("Range", "")))
        if self.path.startswith("/owner/name/resolve/"):  # the Hub answers resolve with a redirect to its CDN
            self.send_response(302)
            self.send_header("Location", "/cdn/" + self.path.rsplit("/", 1)[1])
            self.end_headers()
            return
        if self.path == f"/api/models/owner/name/tree/{REVISION}":
            body = json.dumps(
                [
                    {"type": "file", "path": "config.json", "size": len(CONFIG), "oid": git_sha1(CONFIG)},
                    {
                        "type": "file",
                        "path": "weights.safetensors",
                        "size": len(WEIGHTS),
                        "oid": "1" * 40,
                        "lfs": {"oid": hashlib.sha256(WEIGHTS).hexdigest(), "size": len(WEIGHTS)},
                    },
                ]
            ).encode()
            self._send(200, body)
            return
        name = self.path.removeprefix("/cdn/")
        body = Hub.files.get(name)
        if body is None:
            self._send(404, b"")
            return
        start = 0
        wanted = self.headers.get("Range", "")
        if wanted and not Hub.ignore_range:
            start = int(wanted.removeprefix("bytes=").rstrip("-"))
            if start >= len(body):
                self._send(416, b"")
                return
        stops = Hub.break_after.get(name) or []
        cut = stops.pop(0) if stops else None
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(body) - start))
        self.end_headers()
        self.wfile.write(body[start:] if cut is None else body[start:cut])
        if cut is not None:
            self.close_connection = True

    def _send(self, code: int, body: bytes):
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def hub():
    Hub.files = {"config.json": CONFIG, "weights.safetensors": WEIGHTS}
    Hub.break_after, Hub.ignore_range, Hub.requests = {}, False, []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Hub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def fetch(base, folder, text=None, attempts=3):
    pinned = manifest.parse(text or pinned_text())
    return pinned, manifest.fetch(base, pinned, folder, attempts=attempts, backoff=0, report=lambda _: None)


def outcomes(results):
    return [outcome for _, outcome in results]


def test_fetch_then_everything_present(hub, tmp_path):
    pinned, results = fetch(hub, tmp_path)
    assert outcomes(results) == ["fetched", "fetched"]
    assert (tmp_path / "weights.safetensors").read_bytes() == WEIGHTS
    assert manifest.verify_local(pinned, tmp_path) == []
    count = len(Hub.requests)
    _, again = fetch(hub, tmp_path)
    assert outcomes(again) == ["present", "present"]
    assert len(Hub.requests) == count  # nothing downloaded twice
    assert not list(tmp_path.glob("*.part"))


def test_a_broken_transfer_resumes_with_a_range_request(hub, tmp_path):
    Hub.break_after["weights.safetensors"] = [4000]
    _, results = fetch(hub, tmp_path)
    assert outcomes(results) == ["fetched", "fetched"]
    ranges = [r for path, r in Hub.requests if path == "/cdn/weights.safetensors"]
    assert ranges == ["", "bytes=4000-"]
    assert (tmp_path / "weights.safetensors").read_bytes() == WEIGHTS


def test_a_partial_file_from_an_earlier_run_is_continued(hub, tmp_path):
    (tmp_path / "weights.safetensors.part").write_bytes(WEIGHTS[:7000])
    _, results = fetch(hub, tmp_path)
    assert outcomes(results)[1] == "fetched"
    assert ("/cdn/weights.safetensors", "bytes=7000-") in Hub.requests


def test_a_server_that_ignores_range_restarts_the_file(hub, tmp_path):
    Hub.ignore_range = True
    (tmp_path / "weights.safetensors.part").write_bytes(b"x" * 7000)  # wrong bytes: a restart must replace them
    _, results = fetch(hub, tmp_path)
    assert outcomes(results)[1] == "fetched"
    assert (tmp_path / "weights.safetensors").read_bytes() == WEIGHTS


def test_a_wrong_file_is_removed_never_kept(hub, tmp_path):
    Hub.files["weights.safetensors"] = WEIGHTS[:-1] + b"!"
    _, results = fetch(hub, tmp_path)
    assert outcomes(results)[1] == "FAIL downloaded file: sha256 differs from the manifest (removed; run again)"
    assert not (tmp_path / "weights.safetensors").exists()
    assert not (tmp_path / "weights.safetensors.part").exists()


def test_more_bytes_than_the_manifest_says_is_refused(hub, tmp_path):
    Hub.files["weights.safetensors"] = WEIGHTS + b"extra"
    _, results = fetch(hub, tmp_path)
    assert outcomes(results)[1].startswith("FAIL ValueError: the server sent more than")
    assert not (tmp_path / "weights.safetensors").exists()


def test_a_404_is_final(hub, tmp_path):
    del Hub.files["config.json"]
    _, results = fetch(hub, tmp_path, attempts=5)
    assert outcomes(results)[0].startswith("FAIL HTTPError")
    assert [p for p, _ in Hub.requests].count("/cdn/config.json") == 1


def test_a_damaged_local_file_is_downloaded_again(hub, tmp_path):
    (tmp_path / "config.json").write_bytes(b"x" * len(CONFIG))
    _, results = fetch(hub, tmp_path)
    assert outcomes(results)[0] == "fetched"
    assert (tmp_path / "config.json").read_bytes() == CONFIG


def test_the_tree_listing_matches_and_a_change_is_found(hub):
    pinned = manifest.parse(pinned_text())
    assert manifest.compare_with_hub(pinned, manifest.fetch_tree(hub, pinned)) == []
    other = manifest.parse(pinned_text(WEIGHTS + b"!"))
    problems = manifest.compare_with_hub(other, manifest.fetch_tree(hub, other))
    assert problems == [f"weights.safetensors: the Hub says {len(WEIGHTS)} bytes, the manifest {len(WEIGHTS) + 1}"]


def test_summary_reports_every_file_and_the_verdict(hub, tmp_path, monkeypatch):
    pinned, results = fetch(hub, tmp_path)
    monkeypatch.setattr(manifest, "ROOT", tmp_path)
    monkeypatch.setattr(manifest.Manifest, "folder", property(lambda _: tmp_path))
    text = fetch_model.summary(pinned, results)
    assert "OK   weights.safetensors: fetched\n" in text
    assert f"  {hashlib.sha256(CONFIG).hexdigest()}  config.json\n" in text
    assert text.endswith("MODEL VERIFIED: 2/2 files\n")


def test_progress_lines_for_a_resumed_file(hub, tmp_path):
    big = bytes(range(256)) * 20480  # 5 MiB: a mark every MiB (the minimum step)
    Hub.files["weights.safetensors"] = big
    (tmp_path / "weights.safetensors.part").write_bytes(big[: 3 * 1024 * 1024 + 5])
    lines = []
    pinned = manifest.parse(pinned_text(big))
    manifest.fetch(hub, pinned, tmp_path, attempts=1, backoff=0, report=lines.append)
    assert lines == [
        f"get  config.json ({len(CONFIG)} bytes)",
        "get  weights.safetensors (5242880 bytes)",
        "     weights.safetensors: 4 of 5 MiB",
    ]
