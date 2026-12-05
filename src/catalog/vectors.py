"""The embeddings file (D14): what scripts/embed_catalog.py computes and scripts/index_catalog.py loads into Qdrant.

data/embeddings/<model id>.npz (gitignored) holds, row for row, `item_ids`, `image` and `title` vectors (float32,
unit length) and `meta`: model id and revision, sha256 of dataset/slice.csv, versions. Splitting the two steps
keeps torch out of indexing: CI indexes fake vectors with the same code, and a re-index needs no model.
"""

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


def load(path: Path) -> Embeddings:
    with np.load(path, allow_pickle=False) as data:
        return Embeddings(
            item_ids=[str(i) for i in data["item_ids"]],
            image=data["image"],
            title=data["title"],
            meta=json.loads(str(data["meta"])),
        )
