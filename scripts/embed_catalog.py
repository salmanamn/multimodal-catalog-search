"""Embed the catalog slice (D14): every row of dataset/slice.csv gets an `image` vector (its picture) and a `title`
vector (its English item name) from the index model, saved to data/embeddings/<model id>.npz.

uv run python scripts/embed_catalog.py                      embed, unless the file already matches model + slice
uv run python scripts/embed_catalog.py --force              embed again anyway
uv run python scripts/embed_catalog.py --evidence FILE      also write the summary to FILE

Writes <model id>.npz.sha256 beside the file (D35): scripts/index_catalog.py reads nothing else. Each picture is
checked against dataset/images.sha256 before it is read. Runs on the CPU, a few minutes for 5,000
rows; a progress line every 320 rows. Model id: versions.env INDEX_MODEL.
"""

import argparse
import hashlib
import os
import platform
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import abo
import fetch_images
import numpy as np
import versions

from catalog import encoders, manifest, vectors

SLICE = versions.ROOT / "dataset" / "slice.csv"
SUMS = versions.ROOT / "dataset" / "images.sha256"
IMAGES = versions.ROOT / "data" / "abo" / "images" / "small"
BATCH = 32
REPORT_EVERY = 10  # batches


def slice_sha256() -> str:
    return hashlib.sha256(SLICE.read_bytes()).hexdigest()


def read_image(folder: Path, path: str, expected: str) -> bytes:
    if not abo.IMAGE_PATH.match(path):
        raise ValueError(f"unsafe image path {path!r}")
    data = (folder / path).read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"{path}: sha256 differs from dataset/images.sha256 (run scripts/fetch_images.py)")
    return data


def embed(
    encoder: encoders.Encoder,
    items: Sequence[abo.Item],
    image_folder: Path,
    sums: dict[str, str],
    batch: int = BATCH,
    report: Callable[[str], None] = print,
) -> tuple[np.ndarray, np.ndarray, dict[str, float]]:
    """(image vectors, title vectors, seconds per part). Rows follow `items`."""
    timings = {}
    started = time.perf_counter()
    image_parts = []
    for start in range(0, len(items), batch):
        chunk = items[start : start + batch]
        image_parts.append(encoder.embed_images([read_image(image_folder, i.path, sums[i.path]) for i in chunk]))
        if (start // batch + 1) % REPORT_EVERY == 0:
            done = start + len(chunk)
            rate = done / (time.perf_counter() - started)
            report(f"     images {done}/{len(items)} ({rate:.1f}/s)")
    timings["images"] = time.perf_counter() - started
    started = time.perf_counter()
    title_parts = [
        encoder.embed_texts([i.item_name for i in items[start : start + batch]])
        for start in range(0, len(items), batch)
    ]
    timings["titles"] = time.perf_counter() - started
    return np.concatenate(image_parts), np.concatenate(title_parts), timings


def reusable(path: Path) -> bool:
    """A file from before M5 has no digest beside it: seal it as it is. One whose digest differs was changed after
    it was written, or whose digest file is malformed: embed again (D35)."""
    try:
        recorded = vectors.sealed_digest(path)
    except ValueError:  # not "<sha256>  <name>": rebuild rather than stop
        return False
    if recorded is None:
        vectors.seal(path)
        return True
    return recorded == vectors.sha256_of(path)


def versions_of() -> dict[str, str]:
    found = {"python": platform.python_version()}
    for module in ("torch", "open_clip", "transformers", "PIL"):
        try:
            found[module] = __import__(module).__version__
        except ImportError:
            found[module] = "not installed"
    return found


def summary(result: vectors.Embeddings, timings: dict[str, float], threads: int, reused: bool) -> str:
    meta = result.meta
    n = len(result.item_ids)
    image_norms = np.linalg.norm(result.image, axis=1)
    title_norms = np.linalg.norm(result.title, axis=1)
    cross = float(np.mean(np.sum(result.image * result.title, axis=1)))
    lines = [
        "# Embeddings (scripts/embed_catalog.py)",
        f"model: {meta['model']} at {meta['revision']}",
        f"slice: dataset/slice.csv sha256 {meta['slice_sha256']}",
        "versions: " + ", ".join(f"{k} {v}" for k, v in sorted(meta["versions"].items())),
        f"rows: {n}, vectors per row: image + title, dim {result.dim}, float32",
    ]
    if reused:
        lines.append("reused: data/embeddings file already matched model and slice (use --force to embed again)")
    else:
        lines.append(f"cpu threads: {threads}, batch {BATCH}")
        lines.append(f"images: {timings['images']:.1f} s ({n / timings['images']:.1f}/s)")
        lines.append(f"titles: {timings['titles']:.1f} s ({n / timings['titles']:.1f}/s)")
    lines.append(
        f"norms: image {image_norms.min():.4f} to {image_norms.max():.4f}, "
        f"title {title_norms.min():.4f} to {title_norms.max():.4f}"
    )
    lines.append(f"mean cosine(image, own title): {cross:.3f}")
    lines.append(f"EMBEDDED: {n} rows")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", help="model id with a manifest (default: versions.env INDEX_MODEL)")
    parser.add_argument("--force", action="store_true", help="embed even if the file matches")
    parser.add_argument("--threads", type=int, help="torch CPU threads (default: torch's choice)")
    parser.add_argument("--evidence", type=Path, help="write the summary to this file too")
    args = parser.parse_args()
    pinned = manifest.load(args.model or versions.load()["INDEX_MODEL"])
    items = abo.read_slice(SLICE)
    sums = fetch_images.read_sums(SUMS)
    target = vectors.path_for(pinned.id)
    wanted = {"model": pinned.id, "revision": pinned.revision, "slice_sha256": slice_sha256()}
    reused = False
    timings: dict[str, float] = {}
    threads = 0
    if target.is_file() and not args.force:
        existing = vectors.load(target)
        if all(existing.meta.get(k) == v for k, v in wanted.items()) and reusable(target):
            result, reused = existing, True
    if not reused:
        print(f"load {pinned.id} (verifying {len(pinned.files)} files first)", flush=True)
        encoder = encoders.load(pinned.id, threads=args.threads)
        threads = encoder._torch.get_num_threads()
        print(f"embed {len(items)} rows: images, then titles", flush=True)
        image, title, timings = embed(encoder, items, IMAGES, sums, report=lambda s: print(s, flush=True))
        meta = {**wanted, "versions": versions_of(), "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        result = vectors.Embeddings([i.item_id for i in items], image, title, meta)
        vectors.save(result, target)
        print(f"wrote {os.path.relpath(target, versions.ROOT)}")
    text = summary(result, timings, threads, reused)
    print(text, end="")
    if args.evidence:
        args.evidence.write_text(text, encoding="utf-8")
        print(f"wrote {args.evidence}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
