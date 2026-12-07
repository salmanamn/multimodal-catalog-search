"""Fetch the embeddings file for the index job on Azure (D44): the init container of `caj-catalog-index` runs this
before `scripts/index_catalog.py`, in the same image, into the volume both share (data/embeddings/).

python scripts/fetch_embeddings.py                 <INDEX_MODEL>.npz and its .sha256 from EMBEDDINGS_URL
python scripts/fetch_embeddings.py --model ID      another model's file

EMBEDDINGS_URL is the blob container (https://<account>.blob.core.windows.net/embeddings), which the operator fills
from the laptop. The job's user-assigned identity (AZURE_CLIENT_ID) gets a Storage token from the Container Apps
identity endpoint (IDENTITY_ENDPOINT, IDENTITY_HEADER: set by the platform), then the two blobs are read with it.
The file is kept only if it matches the digest beside it; index_catalog.py checks it again before Qdrant (D35).
Standard library only: no Azure SDK in the image. The token and the identity header are never printed.
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import versions

from catalog import vectors

STORAGE_RESOURCE = "https://storage.azure.com/"
IDENTITY_API_VERSION = "2019-08-01"
BLOB_API_VERSION = "2024-11-04"  # bearer tokens need 2017-11-09 or later
CONTAINER_URL = re.compile(r"^https://[a-z0-9]{3,24}\.blob\.core\.windows\.net/[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])$")
# The platform's token endpoint is local to the replica; a token is never sent anywhere else
IDENTITY_URL = re.compile(r"^http://(localhost|127\.0\.0\.1)(:\d{1,5})?/[^?#]*$")
CLIENT_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
MAX_BYTES = 256 * 1024 * 1024  # the file is about 30 MB (5,000 rows x 2 x 768 float32)
MAX_DIGEST_BYTES = 1024
CHUNK = 1024 * 1024

open_url = urllib.request.urlopen  # tests replace it


class FetchError(Exception):
    pass


def settings(env) -> tuple[str, str, str, str]:
    """(container URL, identity endpoint, identity header, client id), each checked."""
    container = env.get("EMBEDDINGS_URL", "").rstrip("/")
    if not CONTAINER_URL.match(container):
        raise FetchError("EMBEDDINGS_URL must be https://<account>.blob.core.windows.net/<container>")
    endpoint = env.get("IDENTITY_ENDPOINT", "")
    if not IDENTITY_URL.match(endpoint):
        raise FetchError("IDENTITY_ENDPOINT must be the platform's local endpoint (http://localhost:<port>/...)")
    header = env.get("IDENTITY_HEADER", "")
    if not header:
        raise FetchError("IDENTITY_HEADER is missing: is a managed identity assigned to the job?")
    client_id = env.get("AZURE_CLIENT_ID", "").lower()
    if not CLIENT_ID.match(client_id):
        raise FetchError("AZURE_CLIENT_ID must be the user-assigned identity's client id (a GUID)")
    return container, endpoint, header, client_id


def token(endpoint: str, header: str, client_id: str) -> str:
    query = urllib.parse.urlencode(
        {"resource": STORAGE_RESOURCE, "api-version": IDENTITY_API_VERSION, "client_id": client_id}
    )
    request = urllib.request.Request(f"{endpoint}?{query}", headers={"X-IDENTITY-HEADER": header})
    try:
        with open_url(request, timeout=30) as response:
            body = json.loads(response.read(64 * 1024))
    except urllib.error.HTTPError as error:
        raise FetchError(f"the identity endpoint answered {error.code}") from None
    except (urllib.error.URLError, ValueError) as error:
        raise FetchError(f"no token from the identity endpoint ({type(error).__name__})") from None
    value = body.get("access_token") if isinstance(body, dict) else None
    if not isinstance(value, str) or not value:
        raise FetchError("the identity endpoint's answer has no access_token")
    return value


def download(url: str, bearer: str, target: Path, limit: int) -> int:
    """GET a blob into target (through target.part, renamed at the end); returns its size."""
    request = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {bearer}", "x-ms-version": BLOB_API_VERSION}
    )
    partial = target.with_name(target.name + ".part")
    size = 0
    try:
        with open_url(request, timeout=60) as response, partial.open("wb") as handle:
            declared = response.headers.get("Content-Length")
            if declared is not None and int(declared) > limit:
                raise FetchError(f"{target.name} is {declared} bytes, more than {limit}")
            for chunk in iter(lambda: response.read(CHUNK), b""):
                size += len(chunk)
                if size > limit:
                    raise FetchError(f"{target.name} is more than {limit} bytes")
                handle.write(chunk)
    except urllib.error.HTTPError as error:
        partial.unlink(missing_ok=True)
        raise FetchError(f"{target.name}: the storage account answered {error.code}") from None
    except urllib.error.URLError as error:
        partial.unlink(missing_ok=True)
        raise FetchError(f"{target.name}: storage not reachable ({type(error).__name__})") from None
    except FetchError:
        partial.unlink(missing_ok=True)
        raise
    partial.replace(target)
    return size


def fetch(env, model: str, folder: Path | None = None) -> str:
    """Both files into the folder; the summary line. Leaves nothing behind when the file doesn't match its digest."""
    container, endpoint, header, client_id = settings(env)
    bearer = token(endpoint, header, client_id)
    target = vectors.path_for(model, folder)
    target.parent.mkdir(parents=True, exist_ok=True)
    sidecar = vectors.digest_path(target)
    download(f"{container}/{sidecar.name}", bearer, sidecar, MAX_DIGEST_BYTES)
    size = download(f"{container}/{target.name}", bearer, target, MAX_BYTES)
    try:
        expected = vectors.sealed_digest(target)
        actual = vectors.sha256_of(target)
        if actual != expected:
            raise FetchError(f"{target.name}: sha256 {actual[:12]}… differs from {sidecar.name} {str(expected)[:12]}…")
    except (ValueError, FetchError) as error:
        target.unlink(missing_ok=True)
        sidecar.unlink(missing_ok=True)
        raise FetchError(str(error)) from None
    return f"fetched {target.name} ({size} bytes, sha256 {actual}) and {sidecar.name}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", help="model id (default: versions.env INDEX_MODEL)")
    args = parser.parse_args()
    try:
        print(fetch(os.environ, args.model or versions.load()["INDEX_MODEL"]))
    except FetchError as error:
        print(f"FAIL {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
