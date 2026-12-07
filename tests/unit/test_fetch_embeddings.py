"""The index job's init container (D44): a token from the Container Apps identity endpoint for the job's own identity,
two blobs read with it, the file kept only if it matches its digest; nothing secret printed, nothing sent elsewhere."""

import hashlib
import io
import json
import re
import urllib.error
import urllib.parse

import fetch_embeddings as fe
import pytest

CLIENT = "11111111-2222-3333-4444-555555555555"
ENV = {
    "EMBEDDINGS_URL": "https://stcatalogabc123.blob.core.windows.net/embeddings",
    "IDENTITY_ENDPOINT": "http://localhost:42356/msi/token",
    "IDENTITY_HEADER": "identity-header-value",
    "AZURE_CLIENT_ID": CLIENT,
}
DATA = b"stand-in npz bytes" * 100
DIGEST = hashlib.sha256(DATA).hexdigest()


class Response(io.BytesIO):
    def __init__(self, body: bytes, length: bool = True):
        super().__init__(body)
        self.headers = {"Content-Length": str(len(body))} if length else {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


@pytest.fixture
def server(monkeypatch):
    """A fake identity endpoint and storage account; records every request."""
    state = {"requests": [], "blobs": {"m.npz.sha256": f"{DIGEST}  m.npz\n".encode(), "m.npz": DATA}}

    def open_url(request, timeout):
        url = request.full_url
        state["requests"].append((url, dict(request.header_items())))
        if url.startswith(ENV["IDENTITY_ENDPOINT"]):
            return Response(json.dumps({"access_token": "the-token", "token_type": "Bearer"}).encode())
        name = urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1]
        if name not in state["blobs"]:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return Response(state["blobs"][name])

    monkeypatch.setattr(fe, "open_url", open_url)
    return state


def test_fetches_both_files_with_the_jobs_identity(server, tmp_path):
    line = fe.fetch(ENV, "m", tmp_path)
    assert (tmp_path / "m.npz").read_bytes() == DATA
    assert (tmp_path / "m.npz.sha256").read_text().startswith(DIGEST)
    assert line == f"fetched m.npz ({len(DATA)} bytes, sha256 {DIGEST}) and m.npz.sha256"
    token_url, token_headers = server["requests"][0]
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(token_url).query)
    assert query == {"resource": ["https://storage.azure.com/"], "api-version": ["2019-08-01"], "client_id": [CLIENT]}
    assert token_headers["X-identity-header"] == "identity-header-value"
    for url, headers in server["requests"][1:]:
        assert url.startswith(ENV["EMBEDDINGS_URL"] + "/")
        assert headers["Authorization"] == "Bearer the-token"
        assert headers["X-ms-version"] == fe.BLOB_API_VERSION
    assert not list(tmp_path.glob("*.part"))


def test_a_file_that_differs_from_its_digest_is_not_kept(server, tmp_path):
    server["blobs"]["m.npz"] = DATA + b"changed"
    with pytest.raises(fe.FetchError, match=re.escape("differs from m.npz.sha256")):
        fe.fetch(ENV, "m", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_malformed_digest_file_is_not_kept(server, tmp_path):
    server["blobs"]["m.npz.sha256"] = b"not a digest\n"
    with pytest.raises(fe.FetchError, match="expected"):
        fe.fetch(ENV, "m", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_missing_blob_names_the_status_only(server, tmp_path):
    del server["blobs"]["m.npz"]
    with pytest.raises(fe.FetchError) as error:
        fe.fetch(ENV, "m", tmp_path)
    assert str(error.value) == "m.npz: the storage account answered 404"
    assert not (tmp_path / "m.npz").exists()


def test_a_file_declared_over_the_limit_is_refused_before_reading(server, tmp_path, monkeypatch):
    monkeypatch.setattr(fe, "MAX_BYTES", len(DATA) - 1)
    with pytest.raises(fe.FetchError, match=rf"m\.npz is {len(DATA)} bytes, more than"):
        fe.fetch(ENV, "m", tmp_path)
    assert not list(tmp_path.glob("m.npz*.part")) and not (tmp_path / "m.npz").exists()


def test_a_stream_over_the_limit_is_cut_off(server, tmp_path, monkeypatch):
    """No Content-Length (a chunked answer): the count while reading stops it."""
    monkeypatch.setattr(fe, "MAX_BYTES", len(DATA) - 1)
    real = fe.open_url

    def without_length(request, timeout):
        response = real(request, timeout)
        response.headers = {}
        return response

    monkeypatch.setattr(fe, "open_url", without_length)
    with pytest.raises(fe.FetchError, match=r"m\.npz is more than"):
        fe.fetch(ENV, "m", tmp_path)
    assert not list(tmp_path.glob("m.npz*.part")) and not (tmp_path / "m.npz").exists()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("EMBEDDINGS_URL", "http://stcatalogabc123.blob.core.windows.net/embeddings"),
        ("EMBEDDINGS_URL", "https://evil.example.com/embeddings"),
        ("EMBEDDINGS_URL", "https://stcatalogabc123.blob.core.windows.net.evil.example/embeddings"),
        ("IDENTITY_ENDPOINT", "http://169.254.169.254/metadata/identity/oauth2/token"),
        ("IDENTITY_ENDPOINT", "https://evil.example.com/token"),
        ("IDENTITY_ENDPOINT", "http://localhost.evil.example/token"),
        ("IDENTITY_HEADER", ""),
        ("AZURE_CLIENT_ID", ""),
        ("AZURE_CLIENT_ID", "not-a-guid"),
    ],
)
def test_settings_are_checked_before_any_request(server, tmp_path, name, value):
    with pytest.raises(fe.FetchError):
        fe.fetch({**ENV, name: value}, "m", tmp_path)
    assert server["requests"] == []


def test_the_token_is_never_printed(server, tmp_path, capsys, monkeypatch):
    del server["blobs"]["m.npz"]
    monkeypatch.setattr("sys.argv", ["fetch_embeddings.py", "--model", "m"])
    monkeypatch.setattr(fe.os, "environ", ENV)
    monkeypatch.setattr(fe.vectors, "FOLDER", tmp_path)
    assert fe.main() == 1
    out = capsys.readouterr().out
    assert out == "FAIL m.npz: the storage account answered 404\n"
    assert "the-token" not in out and "identity-header-value" not in out
