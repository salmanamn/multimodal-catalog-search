"""Download the slice's images (D4): images/small/<path> for every row of dataset/slice.csv, from the public ABO
bucket into data/abo/images/small/ (gitignored), checked against dataset/images.sha256.

uv run python scripts/fetch_images.py --record              first run: download, then write dataset/images.sha256
uv run python scripts/fetch_images.py                       download what's missing, verify every file
uv run python scripts/fetch_images.py --evidence FILE       also write the summary to FILE

Each path is checked against abo.IMAGE_PATH before it becomes a URL or a file name; a file must be JPEG or PNG
(by its first bytes, matching its suffix) and at most 2 MB. Files are written to a temporary name and renamed, so
an interrupted run never leaves half a picture under the real name.
"""

import argparse
import hashlib
import os
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import abo
import versions

SLICE = versions.ROOT / "dataset" / "slice.csv"
SUMS = versions.ROOT / "dataset" / "images.sha256"
DEST = versions.ROOT / "data" / "abo" / "images"
MAX_BYTES = 2 * 1024 * 1024
MAGIC = {".jpg": b"\xff\xd8\xff", ".png": b"\x89PNG\r\n\x1a\n"}
USER_AGENT = "multimodal-catalog-search/0.1 (+https://github.com/salmanamn/multimodal-catalog-search)"


def url_for(base: str, path: str) -> str:
    if not base.startswith(("https://", "http://")):
        raise ValueError(f"ABO_BASE must be an http(s) URL: {base!r}")
    if not abo.IMAGE_PATH.match(path):
        raise ValueError(f"unsafe image path {path!r}")
    return f"{base.rstrip('/')}/images/small/{path}"


def check_bytes(path: str, data: bytes) -> None:
    if len(data) > MAX_BYTES:
        raise ValueError(f"{path}: larger than {MAX_BYTES} bytes")
    suffix = Path(path).suffix
    if not data.startswith(MAGIC[suffix]):
        raise ValueError(f"{path}: not a {suffix[1:].upper()} file")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_sums(path: Path) -> dict[str, str]:
    """`<sha256>  small/<path>` lines (sha256sum's format) -> {path: sha256}."""
    sums = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        digest, sep, name = line.partition("  ")
        if not sep or len(digest) != 64 or not name.startswith("small/"):
            raise ValueError(f"{path.name}:{number}: not '<sha256>  small/<path>'")
        sums[name.removeprefix("small/")] = digest
    return sums


def write_sums(found: dict[str, str], path: Path) -> None:
    path.write_text("".join(f"{found[p]}  small/{p}\n" for p in sorted(found)), encoding="utf-8")


def download(url: str, attempts: int, backoff: float) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as error:
            if error.code < 500 and error.code != 429:
                raise  # 403/404 will not change on a retry
            if attempt == attempts:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == attempts:
                raise
        time.sleep(min(backoff * 2 ** (attempt - 1), 30))
    raise AssertionError("unreachable")


def fetch_one(base: str, dest: Path, path: str, expected: str | None, attempts: int, backoff: float) -> tuple:
    """Returns (path, sha256, size, outcome) with outcome 'present', 'fetched' or 'FAIL <reason>'."""
    target = dest / "small" / path
    try:
        if target.is_file():
            data = target.read_bytes()
            if expected is None or sha256(data) == expected:
                check_bytes(path, data)
                return path, sha256(data), len(data), "present"
        data = download(url_for(base, path), attempts, backoff)
        check_bytes(path, data)
        digest = sha256(data)
        if expected is not None and digest != expected:
            return path, digest, len(data), "FAIL checksum differs from dataset/images.sha256"
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        partial.write_bytes(data)
        os.replace(partial, target)
        return path, digest, len(data), "fetched"
    except (ValueError, OSError, urllib.error.URLError) as error:
        return path, None, 0, f"FAIL {type(error).__name__}: {error}"


def run(
    base: str,
    items: list[abo.Item],
    dest: Path,
    sums: dict[str, str] | None,
    workers: int,
    attempts: int,
    backoff: float,
) -> list[tuple]:
    paths = sorted({item.path for item in items})
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(
            pool.map(
                lambda p: fetch_one(base, dest, p, None if sums is None else sums.get(p), attempts, backoff), paths
            )
        )


def summary(results: list[tuple], recorded: bool) -> str:
    outcomes = Counter("FAIL" if r[3].startswith("FAIL") else r[3] for r in results)
    suffixes = Counter(Path(r[0]).suffix for r in results if not r[3].startswith("FAIL"))
    total = sum(r[2] for r in results)
    lines = [
        "# M1 slice images (scripts/fetch_images.py)",
        f"images in the slice: {len(results)}",
        f"fetched: {outcomes['fetched']}, already present: {outcomes['present']}, failed: {outcomes['FAIL']}",
        "by type: " + ", ".join(f"{s[1:]} {n}" for s, n in sorted(suffixes.items())),
        f"bytes: {total} ({total / 1024 / 1024:.1f} MiB)",
        "checksums: " + ("recorded in dataset/images.sha256" if recorded else "all match dataset/images.sha256"),
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--record", action="store_true", help="first run: write dataset/images.sha256")
    parser.add_argument("--evidence", type=Path, help="write the summary to this file too")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.record == SUMS.is_file():
        print("FAIL --record is for the first run (no dataset/images.sha256 yet); later runs verify against it")
        return 1
    items = abo.read_slice(SLICE)
    sums = None if args.record else read_sums(SUMS)
    if sums is not None and set(sums) != {item.path for item in items}:
        print("FAIL dataset/images.sha256 and dataset/slice.csv list different images")
        return 1
    results = run(versions.load()["ABO_BASE"], items, DEST, sums, args.workers, attempts=5, backoff=2.0)
    failures = [r for r in results if r[3].startswith("FAIL")]
    for path, _, _, outcome in failures[:20]:
        print(f"{outcome}: {path}")
    if failures:
        print(f"FAIL {len(failures)} of {len(results)} images; run again (finished files are kept)")
        return 1
    if args.record:
        write_sums({r[0]: r[1] for r in results}, SUMS)
    text = summary(results, args.record)
    print(text, end="")
    if args.evidence:
        args.evidence.write_text(text, encoding="utf-8")
        print(f"wrote {args.evidence}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
