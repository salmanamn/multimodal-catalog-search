"""Model manifests (D11): models/<id>.manifest pins a Hugging Face repo, a commit and the hash of every file the
encoder needs; this module checks local files against it, compares it with the Hub, and downloads what's missing.

Manifest lines (`#` comments and blank lines ignored):
    id <model id>              repo <owner/name>       revision <40 hex commit>
    licence <spdx id>          dim <vector size>
    file <name> <bytes> sha256|git-sha1 <hex>
sha256 is the Hub's lfs.oid for large files; git-sha1 is git's blob id (sha1 of "blob <size>\\0" + bytes) for small
ones, which the Hub publishes as oid. Both are checked against the bytes on disk, never trusted from a header.
"""

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from http.client import IncompleteRead
from pathlib import Path

from catalog import ROOT

MODELS = ROOT / "models"
DATA = ROOT / "data" / "models"
REVISION = re.compile(r"^[0-9a-f]{40}$")
FILENAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$")  # a plain name: no folder, no "..", no leading dot
HEX = {"sha256": re.compile(r"^[0-9a-f]{64}$"), "git-sha1": re.compile(r"^[0-9a-f]{40}$")}
CHUNK = 1024 * 1024
USER_AGENT = "multimodal-catalog-search/0.2 (+https://github.com/salmanamn/multimodal-catalog-search)"


@dataclass(frozen=True)
class ModelFile:
    name: str
    size: int
    kind: str  # "sha256" or "git-sha1"
    digest: str


@dataclass(frozen=True)
class Manifest:
    id: str
    repo: str
    revision: str
    licence: str
    dim: int
    files: tuple[ModelFile, ...]

    @property
    def folder(self) -> Path:
        """Where the files live: data/models/<owner>--<name>/<revision>/."""
        return DATA / self.repo.replace("/", "--") / self.revision


def parse(text: str, source: str = "manifest") -> Manifest:
    fields: dict[str, str] = {}
    files: list[ModelFile] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, _, rest = line.partition(" ")
        where = f"{source}:{number}"
        if key == "file":
            parts = rest.split()
            if len(parts) != 4 or not parts[1].isdigit():
                raise ValueError(f"{where}: expected 'file <name> <bytes> sha256|git-sha1 <hex>'")
            name, size, kind, digest = parts[0], int(parts[1]), parts[2], parts[3]
            if not FILENAME.match(name):
                raise ValueError(f"{where}: not a plain file name: {name!r}")
            if kind not in HEX or not HEX[kind].match(digest):
                raise ValueError(f"{where}: {kind!r} {digest!r} is not sha256 <64 hex> or git-sha1 <40 hex>")
            if any(f.name == name for f in files):
                raise ValueError(f"{where}: {name} listed twice")
            files.append(ModelFile(name, size, kind, digest))
        elif key in ("id", "repo", "revision", "licence", "dim"):
            if key in fields:
                raise ValueError(f"{where}: {key} given twice")
            fields[key] = rest.strip()
        else:
            raise ValueError(f"{where}: unknown key {key!r}")
    missing = {"id", "repo", "revision", "licence", "dim"} - set(fields)
    if missing:
        raise ValueError(f"{source}: missing {sorted(missing)}")
    if not REVISION.match(fields["revision"]):
        raise ValueError(f"{source}: revision must be a 40-hex commit, not a branch or tag: {fields['revision']!r}")
    if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", fields["repo"]):
        raise ValueError(f"{source}: repo must be <owner>/<name>: {fields['repo']!r}")
    if not files:
        raise ValueError(f"{source}: no files")
    return Manifest(
        fields["id"], fields["repo"], fields["revision"], fields["licence"], int(fields["dim"]), tuple(files)
    )


def load(model_id: str, folder: Path | None = None) -> Manifest:
    path = (folder or MODELS) / f"{model_id}.manifest"
    manifest = parse(path.read_text(encoding="utf-8"), path.name)
    if manifest.id != model_id:
        raise ValueError(f"{path.name} says id {manifest.id!r}")
    return manifest


def digest_of(path: Path, kind: str) -> str:
    """The file's sha256, or its git blob id (sha1 over a "blob <size>\\0" header, then the bytes)."""
    hasher = hashlib.sha256() if kind == "sha256" else hashlib.sha1()
    if kind == "git-sha1":
        hasher.update(f"blob {path.stat().st_size}\0".encode())
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            hasher.update(chunk)
    return hasher.hexdigest()


def sha256_of(path: Path) -> str:
    return digest_of(path, "sha256")


def check_file(path: Path, expected: ModelFile) -> str | None:
    """None when the file is the one the manifest names, else why not."""
    if not path.is_file():
        return "missing"
    if path.stat().st_size != expected.size:
        return f"size {path.stat().st_size}, manifest says {expected.size}"
    if digest_of(path, expected.kind) != expected.digest:
        return f"{expected.kind} differs from the manifest"
    return None


def verify_local(manifest: Manifest, folder: Path | None = None) -> list[str]:
    """Problems with the local copy; [] means every file is present and matches."""
    folder = folder or manifest.folder
    found = []
    for expected in manifest.files:
        problem = check_file(folder / expected.name, expected)
        if problem:
            found.append(f"{expected.name}: {problem}")
    return found


def _url(base: str, *parts: str) -> str:
    if not base.startswith(("https://", "http://")):
        raise ValueError(f"HF_BASE must be an http(s) URL: {base!r}")
    return base.rstrip("/") + "/" + "/".join(parts)


def tree_url(base: str, manifest: Manifest) -> str:
    return _url(base, "api", "models", manifest.repo, "tree", manifest.revision)


def file_url(base: str, manifest: Manifest, name: str) -> str:
    return _url(base, manifest.repo, "resolve", manifest.revision, name)


def compare_with_hub(manifest: Manifest, entries: list[dict]) -> list[str]:
    """Compare the manifest with the Hub's tree listing at the pinned revision (sizes, oids, lfs oids)."""
    by_path = {e.get("path"): e for e in entries if e.get("type") == "file"}
    found = []
    for expected in manifest.files:
        entry = by_path.get(expected.name)
        if entry is None:
            found.append(f"{expected.name}: not in the repo at {manifest.revision[:12]}")
            continue
        lfs = entry.get("lfs") or {}
        size = lfs.get("size", entry.get("size"))
        published = lfs.get("oid") if expected.kind == "sha256" else entry.get("oid")
        if expected.kind == "git-sha1" and lfs:
            found.append(f"{expected.name}: the Hub stores it in LFS; the manifest needs its sha256")
        elif size != expected.size:
            found.append(f"{expected.name}: the Hub says {size} bytes, the manifest {expected.size}")
        elif published != expected.digest:
            found.append(f"{expected.name}: the Hub's {expected.kind} is {published}, the manifest's {expected.digest}")
    return found


def fetch_tree(base: str, manifest: Manifest, timeout: float = 30) -> list[dict]:
    request = urllib.request.Request(tree_url(base, manifest), headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        entries = json.load(response)
    if not isinstance(entries, list):
        raise ValueError("the Hub's tree listing is not a list")
    return entries


def download(
    url: str,
    part: Path,
    size: int,
    attempts: int = 8,
    backoff: float = 5.0,
    progress: Callable[[int], None] | None = None,
) -> None:
    """Download `url` into `part` until it holds exactly `size` bytes, resuming with a Range request after a broken
    transfer. Never writes more than `size` bytes. 4xx (except 416 and 429) is final; the rest is retried."""
    for attempt in range(1, attempts + 1):
        have = part.stat().st_size if part.exists() else 0
        if have > size:
            part.unlink()
            have = 0
        if have == size:
            return
        headers = {"User-Agent": USER_AGENT}
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
                if have and response.status != 206:
                    have = 0  # the server ignored the range: start again
                with part.open("ab" if have else "wb") as handle:
                    while chunk := response.read(CHUNK):
                        if have + len(chunk) > size:
                            raise ValueError(f"the server sent more than the manifest's {size} bytes")
                        handle.write(chunk)
                        have += len(chunk)
                        if progress:
                            progress(have)
            if have == size:
                return
            raise ConnectionError(f"transfer ended at {have} of {size} bytes")
        except urllib.error.HTTPError as error:
            if error.code == 416:  # our range is past the end: the partial file is wrong
                part.unlink(missing_ok=True)
            elif error.code < 500 and error.code != 429:
                raise
            if attempt == attempts:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError, IncompleteRead):
            if attempt == attempts:
                raise
        time.sleep(min(backoff * 2 ** (attempt - 1), 60))
    raise AssertionError("unreachable")


def fetch(
    base: str,
    manifest: Manifest,
    folder: Path | None = None,
    attempts: int = 8,
    backoff: float = 5.0,
    report: Callable[[str], None] = print,
) -> list[tuple[ModelFile, str]]:
    """Make the local folder match the manifest: keep files that match, download the rest (to <name>.part, checked,
    then renamed). Returns (file, outcome) with outcome 'present', 'fetched' or 'FAIL <reason>'."""
    folder = folder or manifest.folder
    folder.mkdir(parents=True, exist_ok=True)
    results = []
    for expected in manifest.files:
        target = folder / expected.name
        if check_file(target, expected) is None:
            results.append((expected, "present"))
            continue
        part = target.with_name(target.name + ".part")
        step = max(expected.size // 10, CHUNK)
        marks = {"next": step}

        def progress(
            have: int, name: str = expected.name, total: int = expected.size, marks: dict = marks, step: int = step
        ) -> None:
            if have >= marks["next"] and have < total:
                report(f"     {name}: {have // CHUNK} of {total // CHUNK} MiB")
                while marks["next"] <= have:  # a resumed file starts past several marks: one line, not a burst
                    marks["next"] += step

        report(f"get  {expected.name} ({expected.size} bytes)")
        try:
            download(file_url(base, manifest, expected.name), part, expected.size, attempts, backoff, progress)
        except (ValueError, OSError, urllib.error.URLError) as error:
            results.append((expected, f"FAIL {type(error).__name__}: {error}"))
            continue
        problem = check_file(part, expected)
        if problem:
            part.unlink()
            results.append((expected, f"FAIL downloaded file: {problem} (removed; run again)"))
            continue
        os.replace(part, target)
        results.append((expected, "fetched"))
    return results
