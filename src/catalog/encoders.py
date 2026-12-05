"""Encoders (D10, D12): one interface, two implementations.

- `OpenClipEncoder`: a real CLIP-family model through open_clip, loaded from a local folder that matches its
  manifest (D11), offline, on the CPU. Needs the `embed` dependency group (torch, open_clip, transformers, pillow);
  they are imported only when it is built, so the rest of the package (and CI) runs without them.
- `FakeEncoder`: deterministic vectors from a hash of the input, for CI and unit tests. Not a quality signal:
  equal inputs give equal vectors, anything else is unrelated noise.

Both return float32 arrays of shape (n, dim), each row L2-normalised, so cosine similarity is a dot product.
"""

import hashlib
import io
import os
from typing import Protocol

import numpy as np

from catalog import manifest as manifests


class Encoder(Protocol):
    name: str
    dim: int

    def embed_images(self, images: list[bytes]) -> np.ndarray: ...

    def embed_texts(self, texts: list[str]) -> np.ndarray: ...


def normalise(vectors: np.ndarray) -> np.ndarray:
    vectors = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    if np.any(norms == 0):
        raise ValueError("cannot normalise a zero vector")
    return vectors / norms


class FakeEncoder:
    """Vector = a standard normal draw seeded by sha256(kind, input), normalised. Same input, same vector."""

    def __init__(self, dim: int = 768, name: str = "fake"):
        self.dim = dim
        self.name = name

    def _vector(self, kind: bytes, data: bytes) -> np.ndarray:
        seed = int.from_bytes(hashlib.sha256(kind + b"\0" + data).digest()[:8], "big")
        return np.random.default_rng(seed).standard_normal(self.dim)

    def embed_images(self, images: list[bytes]) -> np.ndarray:
        if not images:
            return np.zeros((0, self.dim), dtype=np.float32)
        return normalise(np.stack([self._vector(b"image", data) for data in images]))

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return normalise(np.stack([self._vector(b"text", text.encode("utf-8")) for text in texts]))


class OpenClipEncoder:
    """open_clip from a verified local folder (`local-dir:` schema): config, safetensors weights and tokenizer files.
    Hugging Face network access is switched off before open_clip and transformers are imported."""

    def __init__(self, folder: os.PathLike, name: str, dim: int, threads: int | None = None):
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        import open_clip
        import torch

        if threads:
            torch.set_num_threads(threads)
        self._torch = torch
        # create_model_from_pretrained raises if the weights don't load (no silent random init)
        self.model, self.preprocess = open_clip.create_model_from_pretrained(f"local-dir:{os.fspath(folder)}")
        self.model.eval()
        self.tokenizer = open_clip.get_tokenizer(f"local-dir:{os.fspath(folder)}")
        self.name = name
        self.dim = dim

    def _check(self, vectors) -> np.ndarray:
        array = vectors.float().cpu().numpy().astype(np.float32)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"{self.name}: got vectors of shape {array.shape}, the manifest says dim {self.dim}")
        return normalise(array)  # already unit length; normalising again guards against float drift

    def embed_images(self, images: list[bytes]) -> np.ndarray:
        from PIL import Image

        tensors = []
        for data in images:
            with Image.open(io.BytesIO(data)) as image:
                tensors.append(self.preprocess(image.convert("RGB")))
        with self._torch.inference_mode():
            return self._check(self.model.encode_image(self._torch.stack(tensors), normalize=True))

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        with self._torch.inference_mode():
            return self._check(self.model.encode_text(self.tokenizer(texts), normalize=True))


def load(model_id: str, threads: int | None = None) -> OpenClipEncoder:
    """The real encoder for a model id; refuses unless the local files match the manifest."""
    pinned = manifests.load(model_id)
    problems = manifests.verify_local(pinned)
    if problems:
        raise RuntimeError(
            f"{model_id}: local files don't match models/{model_id}.manifest: {'; '.join(problems)} "
            "(run scripts/fetch_model.py)"
        )
    return OpenClipEncoder(pinned.folder, pinned.id, pinned.dim, threads)
