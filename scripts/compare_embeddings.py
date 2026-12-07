"""Compare two embeddings files row by row (D35): the ingest job's file, made in the container, against the one the
laptop made in M2, to show the image computes the same vectors (and so M4's numbers hold for it).

python scripts/compare_embeddings.py REFERENCE CANDIDATE [--min-cosine 0.9999]

Same item ids in the same order, the same model, revision and slice, and for each named vector the smallest
per-row cosine and the largest absolute difference. Matching = every row's cosine at least --min-cosine (float
sums can differ in the last bits between thread counts; a different model or picture would be far below).
"""

import argparse
import sys
from pathlib import Path

import numpy as np

from catalog import vectors

KEYS = ("model", "revision", "slice_sha256")


def compare(reference: vectors.Embeddings, candidate: vectors.Embeddings, min_cosine: float) -> list[tuple[bool, str]]:
    checks = [
        (reference.item_ids == candidate.item_ids, f"item ids: {len(candidate.item_ids)} rows, same order"),
    ]
    for key in KEYS:
        same = reference.meta.get(key) == candidate.meta.get(key)
        checks.append(
            (same, f"{key}: {candidate.meta.get(key)}" + ("" if same else f" (reference: {reference.meta.get(key)})"))
        )
    if not checks[0][0]:
        return checks
    for name in vectors.NAMED:
        mine, theirs = getattr(reference, name), getattr(candidate, name)
        if mine.shape != theirs.shape:
            checks.append((False, f"{name}: shapes {mine.shape} and {theirs.shape}"))
            continue
        cosine = float(np.min(np.sum(mine * theirs, axis=1)))
        largest = float(np.max(np.abs(mine - theirs)))
        checks.append(
            (cosine >= min_cosine, f"{name}: smallest row cosine {cosine:.6f}, largest difference {largest:.2e}")
        )
    return checks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--min-cosine", type=float, default=0.9999)
    args = parser.parse_args()
    checks = compare(vectors.load(args.reference), vectors.load(args.candidate), args.min_cosine)
    failed = sum(not ok for ok, _ in checks)
    print("# Embeddings compared (scripts/compare_embeddings.py)")
    print(
        f"reference: {args.reference.name}; candidate: {args.candidate.name}; rows match at cosine >= {args.min_cosine}"
    )
    for ok, text in checks:
        print(f"{'OK  ' if ok else 'FAIL'} {text}")
    print(f"EMBEDDINGS {'MATCH' if not failed else 'DIFFER'}: {len(checks) - failed}/{len(checks)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
