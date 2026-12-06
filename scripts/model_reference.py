"""The model drift check (D15): embed fixed probes (catalog/probe.py) with the index model and compare them with
the reference vectors committed in tests/model/reference-<model id>.json.

uv run python scripts/model_reference.py --write    first run on the laptop: write the reference file
uv run python scripts/model_reference.py            compare (same check as `uv run pytest -m model`)

A torch, open_clip, transformers or pillow upgrade that changes what the model returns shows up here as a cosine
below MIN_COSINE, before it silently changes search results. The colour check (red picture nearer "red" than
"blue", and the other way round) catches a model that loads but is wired wrong (preprocessing, tokenizer).
"""

import argparse
import json
import sys

import embed_catalog
import numpy as np
import versions

from catalog import encoders, manifest, probe

FOLDER = versions.ROOT / "tests" / "model"
MIN_COSINE = 0.999


def reference_path(model_id: str):
    return FOLDER / f"reference-{model_id}.json"


def measure(encoder: encoders.Encoder) -> dict:
    image = encoder.embed_images([probe.png(probe.pattern())])[0]
    text = encoder.embed_texts([probe.TEXT])[0]
    names = sorted(probe.COLOURS)
    pictures = encoder.embed_images([probe.png(probe.solid(c)) for c in names])
    words = encoder.embed_texts([probe.COLOUR_TEXT.format(c) for c in names])
    similarity = pictures @ words.T
    return {"image": image, "text": text, "colours": names, "colour_similarity": similarity}


def colour_check(measured: dict) -> list[tuple[bool, str]]:
    similarity, names = measured["colour_similarity"], measured["colours"]
    results = []
    for row, colour in enumerate(names):
        best = names[int(np.argmax(similarity[row]))]
        scores = ", ".join(f"{n} {similarity[row][col]:.3f}" for col, n in enumerate(names))
        results.append((best == colour, f"{colour} picture is nearest '{best}' ({scores})"))
    return results


def compare(measured: dict, reference: dict, pinned: manifest.Manifest) -> list[tuple[bool, str]]:
    results = [
        (reference["model"] == pinned.id, f"reference model {reference['model']}"),
        (reference["revision"] == pinned.revision, f"reference revision {reference['revision'][:12]}"),
    ]
    for kind in ("image", "text"):
        cosine = float(np.dot(measured[kind], np.asarray(reference[kind], dtype=np.float32)))
        results.append((cosine >= MIN_COSINE, f"{kind} probe: cosine with the reference {cosine:.6f}"))
    return results + colour_check(measured)


def as_reference(measured: dict, pinned: manifest.Manifest) -> dict:
    return {
        "model": pinned.id,
        "revision": pinned.revision,
        "versions": embed_catalog.versions_of(),
        "text_probe": probe.TEXT,
        "image": [round(float(v), 7) for v in measured["image"]],
        "text": [round(float(v), 7) for v in measured["text"]],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="write the reference file (first run only)")
    parser.add_argument("--model", help="model id with a manifest (default: versions.env INDEX_MODEL)")
    args = parser.parse_args()
    pinned = manifest.load(args.model or versions.load()["INDEX_MODEL"])
    path = reference_path(pinned.id)
    if args.write and path.is_file():
        print(f"FAIL {path.relative_to(versions.ROOT)} exists; --write is for the first run only")
        return 1
    if not args.write and not path.is_file():
        print(f"FAIL {path.relative_to(versions.ROOT)} is missing: run with --write once")
        return 1
    measured = measure(encoders.load(pinned.id))
    if args.write:
        checks = colour_check(measured)
        if all(ok for ok, _ in checks):
            path.write_text(json.dumps(as_reference(measured, pinned), indent=1) + "\n", encoding="utf-8")
    else:
        checks = compare(measured, json.loads(path.read_text(encoding="utf-8")), pinned)
    for ok, text in checks:
        print(f"{'OK  ' if ok else 'FAIL'} {text}")
    failed = sum(not ok for ok, _ in checks)
    if args.write and not failed:
        print(f"wrote {path.relative_to(versions.ROOT)}")
    print(f"DRIFT CHECK {'PASSED' if not failed else 'FAILED'}: {len(checks) - failed}/{len(checks)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
