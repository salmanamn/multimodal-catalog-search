"""Build the catalog slice (D3) from the ABO metadata in data/abo/ (scripts/fetch-abo.sh) into dataset/slice.csv.

uv run python scripts/build_slice.py                       write dataset/slice.csv (+ --evidence)
uv run python scripts/build_slice.py --check               exit 1 unless dataset/slice.csv is what the data gives
uv run python scripts/build_slice.py --evidence FILE       also write the summary to FILE (docs/evidence/…)

Parameters come from versions.env (SLICE_TYPES, SLICE_PER_TYPE, SLICE_SEED); the licence file must name CC BY 4.0.
"""

import argparse
import sys
from pathlib import Path

import abo
import versions

DATA = versions.ROOT / "data" / "abo"
LISTINGS = DATA / "archives" / "abo-listings.tar"
IMAGES = DATA / "images" / "metadata" / "images.csv.gz"
LICENCE = DATA / "LICENSE-CC-BY-4.0.txt"
SLICE = versions.ROOT / "dataset" / "slice.csv"


def build(listings: Path, images_csv: Path, types: int, per_type: int, seed: int):
    images, refused = abo.read_images(images_csv)
    items, reasons = abo.eligible(abo.read_listings(listings), images)
    picked, chosen = abo.select(items, types, per_type, seed)
    return picked, chosen, reasons, len(images), refused


def summary(licence: str, picked, chosen, reasons, image_rows: int, refused: int, params: dict[str, str]) -> str:
    lines = [
        "# M1 dataset slice (scripts/build_slice.py)",
        f"licence: {licence}",
        f"parameters: types={params['SLICE_TYPES']} per_type={params['SLICE_PER_TYPE']} seed={params['SLICE_SEED']}",
        f"image index rows: {image_rows} (refused for an unsafe path: {refused})",
    ]
    left_out = sorted(r for r in reasons if r not in ("listings read", "eligible"))
    lines.append(f"listings read: {reasons['listings read']}")
    lines += [f"  left out, {reason}: {reasons[reason]}" for reason in left_out]
    lines.append(f"eligible: {reasons['eligible']}")
    lines.append("chosen product types (eligible items):")
    lines += [f"  {product_type}: {count}" for product_type, count in chosen]
    lines.append(f"slice rows: {len(picked)}")
    lines.append(f"distinct images: {len({item.image_id for item in picked})}")
    with_color = sum(bool(item.color) for item in picked)
    with_brand = sum(bool(item.brand) for item in picked)
    lines.append(f"rows with a colour: {with_color}, with a brand: {with_brand}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="compare with dataset/slice.csv, write nothing")
    parser.add_argument("--evidence", type=Path, help="write the summary to this file too")
    args = parser.parse_args()
    params = versions.load()
    for path in (LISTINGS, IMAGES, LICENCE):
        if not path.is_file():
            print(f"FAIL {path.relative_to(versions.ROOT)} is missing: run ./scripts/fetch-abo.sh")
            return 1
    licence = abo.licence_line(LICENCE)
    if abo.LICENCE_MARK not in licence:
        print(f"FAIL the licence file does not name CC BY 4.0: its first line is {licence!r} (D2: stop and decide)")
        return 1
    picked, chosen, reasons, image_rows, refused = build(
        LISTINGS, IMAGES, int(params["SLICE_TYPES"]), int(params["SLICE_PER_TYPE"]), int(params["SLICE_SEED"])
    )
    text = summary(licence, picked, chosen, reasons, image_rows, refused, params)
    print(text, end="")
    if args.check:
        if not SLICE.is_file():
            print("FAIL dataset/slice.csv is missing")
            return 1
        if abo.read_slice(SLICE) != picked:
            print("FAIL dataset/slice.csv is not what the data and versions.env give: rebuild it")
            return 1
        print("OK   dataset/slice.csv matches")
        return 0
    SLICE.parent.mkdir(exist_ok=True)
    abo.write_slice(picked, SLICE)
    print(f"wrote {SLICE.relative_to(versions.ROOT)}: {len(picked)} rows")
    if args.evidence:
        args.evidence.write_text(text, encoding="utf-8")
        print(f"wrote {args.evidence}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
