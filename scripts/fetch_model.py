"""Download the index model's files (D11) into data/models/<owner>--<name>/<revision>/ (gitignored) and check every
file against models/<id>.manifest before anything loads it.

uv run python scripts/fetch_model.py --check-remote    compare the manifest with the Hub at the pinned commit only
uv run python scripts/fetch_model.py                   download what's missing or wrong, then verify all files
uv run python scripts/fetch_model.py --evidence FILE   also write the summary to FILE

Model id: versions.env INDEX_MODEL, or --model. Large files are downloaded in place with resume (a broken transfer
continues where it stopped); progress lines appear every tenth of a file. Nothing is written under the real name
until its size and hash match.
"""

import argparse
import sys
import urllib.error
from pathlib import Path

import versions

from catalog import manifest


def summary(pinned: manifest.Manifest, results: list[tuple[manifest.ModelFile, str]]) -> str:
    lines = [
        "# M2 index model (scripts/fetch_model.py)",
        f"model: {pinned.id} = {pinned.repo} at {pinned.revision} ({pinned.licence}, dim {pinned.dim})",
        f"folder: {pinned.folder.relative_to(manifest.ROOT)}",
    ]
    for expected, outcome in results:
        lines.append(f"{'FAIL' if outcome.startswith('FAIL') else 'OK  '} {expected.name}: {outcome}")
    total = sum(expected.size for expected, _ in results)
    lines.append(f"bytes: {total} ({total / 1024 / 1024:.1f} MiB)")
    failed = sum(outcome.startswith("FAIL") for _, outcome in results)
    if not failed:
        lines.append("sha256 of every file (the manifest pins small files by git blob id):")
        for expected, _ in results:
            lines.append(f"  {manifest.sha256_of(pinned.folder / expected.name)}  {expected.name}")
    lines.append(f"MODEL {'VERIFIED' if not failed else 'NOT VERIFIED'}: {len(results) - failed}/{len(results)} files")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", help="model id (default: versions.env INDEX_MODEL)")
    parser.add_argument(
        "--check-remote", action="store_true", help="compare the manifest with the Hub, download nothing"
    )
    parser.add_argument("--evidence", type=Path, help="write the summary to this file too")
    args = parser.parse_args()
    values = versions.load()
    pinned = manifest.load(args.model or values["INDEX_MODEL"])
    if args.check_remote:
        try:
            problems = manifest.compare_with_hub(pinned, manifest.fetch_tree(values["HF_BASE"], pinned))
        except (urllib.error.URLError, ValueError) as error:
            print(f"FAIL cannot read the Hub's file list: {error}")
            return 1
        for problem in problems:
            print(f"FAIL {problem}")
        if not problems:
            print(f"OK   {len(pinned.files)} files of {pinned.repo} at {pinned.revision[:12]} match the manifest")
        return 1 if problems else 0
    results = manifest.fetch(values["HF_BASE"], pinned)
    text = summary(pinned, results)
    print(text, end="")
    if args.evidence:
        args.evidence.write_text(text, encoding="utf-8")
        print(f"wrote {args.evidence}")
    return 0 if all(not outcome.startswith("FAIL") for _, outcome in results) else 1


if __name__ == "__main__":
    sys.exit(main())
