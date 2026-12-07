"""The embeddings file (D14): what scripts/embed_catalog.py computes and scripts/index_catalog.py loads into Qdrant.

data/embeddings/<model id>.npz (gitignored) holds, row for row, `item_ids`, `image` and `title` vectors (float32,
unit length) and `meta`: model id and revision, sha256 of dataset/slice.csv, versions. Splitting the two steps
keeps torch out of indexing: CI indexes fake vectors with the same code, and a re-index needs no model.

Beside it, `<model id>.npz.sha256` (D35): the file's sha256, written when the file is. The file is the hand-off
between the ingest job's two steps (two containers sharing a volume locally, Azure Files in M6), so the indexer
reads it only through `load_checked`, which refuses a file without its digest or with another one (a partial copy,
a file replaced under it).
"""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from catalog import ROOT

FOLDER = ROOT / "data" / "embeddings"
NAMED = ("image", "title")  # the named vectors of every point (D13)


@dataclass
class Embeddings:
    item_ids: list[str]
    image: np.ndarray
    title: np.ndarray
    meta: dict

    def __post_init__(self):
        n = len(self.item_ids)
        if len(set(self.item_ids)) != n:
            raise ValueError("item ids repeat")
        for name in NAMED:
            vectors = getattr(self, name)
            if vectors.dtype != np.float32 or vectors.ndim != 2 or vectors.shape[0] != n:
                raise ValueError(f"{name}: expected float32 ({n}, dim), got {vectors.dtype} {vectors.shape}")
            if not np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-3):
                raise ValueError(f"{name}: rows are not unit length")
        if self.image.shape[1] != self.title.shape[1]:
            raise ValueError("image and title vectors differ in size")

    @property
    def dim(self) -> int:
        return int(self.image.shape[1])

    def row(self, item_id: str) -> int:
        return self.item_ids.index(item_id)


def path_for(model_id: str, folder: Path | None = None) -> Path:
    return (folder or FOLDER) / f"{model_id}.npz"


def save(embeddings: Embeddings, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.stem + ".part.npz")
    np.savez(
        partial,
        item_ids=np.array(embeddings.item_ids, dtype=np.str_),
        image=embeddings.image,
        title=embeddings.title,
        meta=np.array(json.dumps(embeddings.meta, sort_keys=True)),
    )
    partial.replace(path)
    seal(path)


def digest_path(path: Path) -> Path:
    return path.with_name(path.name + ".sha256")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def seal(path: Path) -> str:
    """Write `<file>.sha256` (`<hex>  <name>`, sha256sum's format) for the file as it is now; returns the digest."""
    digest = sha256_of(path)
    target = digest_path(path)
    partial = target.with_name(target.name + ".part")
    partial.write_text(f"{digest}  {path.name}\n", encoding="utf-8")
    partial.replace(target)
    return digest


def sealed_digest(path: Path) -> str | None:
    """The digest recorded beside the file, or None without one."""
    target = digest_path(path)
    if not target.is_file():
        return None
    digest, _, name = target.read_text(encoding="utf-8").strip().partition("  ")
    if name != path.name or len(digest) != 64:
        raise ValueError(f"{target.name}: expected '<sha256>  {path.name}'")
    return digest


def load_checked(path: Path) -> tuple[Embeddings, str]:
    """(the embeddings, their file's sha256), only if the file matches the digest written beside it."""
    expected = sealed_digest(path)
    if expected is None:
        raise ValueError(f"{digest_path(path).name} is missing: run scripts/embed_catalog.py (it writes both)")
    actual = sha256_of(path)
    if actual != expected:
        raise ValueError(f"{path.name}: sha256 {actual[:12]}… differs from {digest_path(path).name} {expected[:12]}…")
    return load(path), actual


def load(path: Path) -> Embeddings:
    with np.load(path, allow_pickle=False) as data:
        return Embeddings(
            item_ids=[str(i) for i in data["item_ids"]],
            image=data["image"],
            title=data["title"],
            meta=json.loads(str(data["meta"])),
        )
