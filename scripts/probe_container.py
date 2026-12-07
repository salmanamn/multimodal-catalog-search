"""Run inside a container by scripts/container_check.py (D33): what the process can do, as JSON on one line.

python scripts/probe_container.py [--qdrant http://qdrant:6333]

uid/gid; whether it can write to the root filesystem, to /app and to /tmp; whether a connection to the internet
(1.1.1.1:443, three seconds) or to Qdrant's open /readyz gets through; whether pip or uv is on the PATH.
Standard library only: it runs in every image built from the Dockerfile, the CI one included.
"""

import argparse
import json
import os
import shutil
import socket
import tempfile
import urllib.request

OUTSIDE = ("1.1.1.1", 443)


def can_write(folder: str) -> bool:
    try:
        with tempfile.NamedTemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def can_connect(address: tuple[str, int], timeout: float = 3) -> bool:
    try:
        with socket.create_connection(address, timeout=timeout):
            return True
    except OSError:
        return False


def answers(url: str, timeout: float = 3) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status == 200
    except OSError:
        return False


def probe(qdrant: str | None) -> dict:
    return {
        "uid": os.getuid(),
        "gid": os.getgid(),
        "root_writable": can_write("/"),
        "app_writable": can_write("/app"),
        "tmp_writable": can_write("/tmp"),  # noqa: S108 the tmpfs is what's being checked
        "internet": can_connect(OUTSIDE),
        "qdrant": answers(qdrant.rstrip("/") + "/readyz") if qdrant else None,
        "installers": sorted(tool for tool in ("pip", "pip3", "uv") if shutil.which(tool)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--qdrant", help="Qdrant's base URL inside the container's network")
    args = parser.parse_args()
    print(json.dumps(probe(args.qdrant), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
