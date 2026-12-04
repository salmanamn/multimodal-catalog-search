"""Reading the Amazon Berkeley Objects metadata (D2, D3, D4), shared by build_slice.py and fetch_images.py.

- Listings: 16 JSON-lines files `listings/metadata/listings_<0-f>.json.gz`, read straight from abo-listings.tar
  (nothing is extracted). Text fields are lists of {"language_tag", "value"}; `product_type` is a list of {"value"}.
- Images: `images/metadata/images.csv.gz` with image_id, height, width, path. The image itself is
  `images/small/<path>` (largest side at most 256 px). A path is lower-case hex: two characters, a slash, the rest.
- Anything downloaded may arrive gzip-compressed or plain (S3 serves the stored bytes); both are read.
"""

import csv
import gzip
import io
import json
import random
import re
import tarfile
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import astuple, dataclass, fields
from pathlib import Path

LISTINGS_MEMBER = re.compile(r"(?:^|/)listings/metadata/listings_[0-9a-f]\.json\.gz$")
LISTINGS_FILES = 16
# The only image paths we will ever turn into a URL or a file name: no "..", no absolute paths, no other suffix.
IMAGE_PATH = re.compile(r"^[0-9a-f]{2}/[0-9a-f]{6,64}\.(?:jpg|png)$")
GZIP_MAGIC = b"\x1f\x8b"
LICENCE_MARK = "Attribution 4.0 International"
WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class ImageRow:
    path: str
    width: int
    height: int


@dataclass(frozen=True)
class Item:
    """One row of dataset/slice.csv."""

    item_id: str
    image_id: str
    path: str
    width: int
    height: int
    product_type: str
    color: str
    brand: str
    item_name: str


FIELDS = [f.name for f in fields(Item)]


def maybe_gunzip(data: bytes) -> bytes:
    return gzip.decompress(data) if data[:2] == GZIP_MAGIC else data


def clean(text: str) -> str:
    """One line of text: newlines and runs of spaces become one space."""
    return WHITESPACE.sub(" ", text).strip()


def english(values: object) -> str:
    """The English value of a multilingual field: en_US first, then the other en_* tags in name order; "" if none."""
    if not isinstance(values, list):
        return ""
    found = {}
    for entry in values:
        if isinstance(entry, dict) and isinstance(entry.get("value"), str):
            tag = entry.get("language_tag")
            if isinstance(tag, str) and tag.startswith("en_") and clean(entry["value"]):
                found.setdefault(tag, clean(entry["value"]))
    if "en_US" in found:
        return found["en_US"]
    return found[min(found)] if found else ""


def first_value(values: object) -> str:
    """The first non-empty value of a list of {"value": …} (product_type has no language tag)."""
    if isinstance(values, list):
        for entry in values:
            if isinstance(entry, dict) and isinstance(entry.get("value"), str) and clean(entry["value"]):
                return clean(entry["value"])
    return ""


def listing_members(tar: tarfile.TarFile) -> list[tarfile.TarInfo]:
    members = sorted((m for m in tar.getmembers() if m.isfile() and LISTINGS_MEMBER.search(m.name)), key=_name)
    if len(members) != LISTINGS_FILES:
        names = ", ".join(m.name for m in members) or "none"
        raise ValueError(f"expected {LISTINGS_FILES} listings files in the archive, found {len(members)}: {names}")
    return members


def _name(member: tarfile.TarInfo) -> str:
    return member.name


def read_listings(tar_path: Path) -> Iterator[dict]:
    """Every listing record, in archive-member order (listings_0 … listings_f), then line order."""
    with tarfile.open(tar_path) as tar:
        for member in listing_members(tar):
            handle = tar.extractfile(member)
            if handle is None:
                raise ValueError(f"cannot read {member.name}")
            data = maybe_gunzip(handle.read())
            for number, line in enumerate(io.StringIO(data.decode("utf-8")), start=1):
                if line.strip():
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError as error:
                        raise ValueError(f"{member.name}:{number}: not JSON ({error.msg})") from None


def read_images(csv_path: Path) -> tuple[dict[str, ImageRow], int]:
    """image_id -> path and size, plus the number of rows refused because their path is not a safe ABO path."""
    text = maybe_gunzip(csv_path.read_bytes()).decode("utf-8")
    reader = csv.DictReader(io.StringIO(text))
    missing = {"image_id", "height", "width", "path"} - set(reader.fieldnames or [])
    if missing:
        raise ValueError(f"{csv_path.name} lacks columns {sorted(missing)} (has {reader.fieldnames})")
    images, refused = {}, 0
    for row in reader:
        if not IMAGE_PATH.match(row["path"]):
            refused += 1
            continue
        images[row["image_id"]] = ImageRow(row["path"], int(row["width"]), int(row["height"]))
    return images, refused


def eligible(records: Iterable[dict], images: dict[str, ImageRow]) -> tuple[list[Item], Counter]:
    """Listings the slice may use, and why the others were left out.

    Kept: an English item name, a main image that is in the image index, a product type. One item per item_id (the
    first seen) and one per main image (the smallest item_id), so no picture appears twice in the catalog.
    """
    reasons: Counter = Counter()
    by_item: dict[str, Item] = {}
    for record in records:
        reasons["listings read"] += 1
        item_id = record.get("item_id")
        if not isinstance(item_id, str) or not item_id:
            reasons["no item_id"] += 1
            continue
        if item_id in by_item:
            reasons["duplicate item_id"] += 1
            continue
        name = english(record.get("item_name"))
        if not name:
            reasons["no English item name"] += 1
            continue
        image_id = record.get("main_image_id")
        if not isinstance(image_id, str) or not image_id:
            reasons["no main image"] += 1
            continue
        image = images.get(image_id)
        if image is None:
            reasons["main image not in the image index"] += 1
            continue
        product_type = first_value(record.get("product_type"))
        if not product_type:
            reasons["no product type"] += 1
            continue
        by_item[item_id] = Item(
            item_id=item_id,
            image_id=image_id,
            path=image.path,
            width=image.width,
            height=image.height,
            product_type=product_type,
            color=english(record.get("color")),
            brand=english(record.get("brand")),
            item_name=name,
        )
    by_image: dict[str, Item] = {}
    for item in sorted(by_item.values(), key=lambda i: i.item_id):
        if item.image_id in by_image:
            reasons["main image shared with another item"] += 1
            continue
        by_image[item.image_id] = item
    kept = sorted(by_image.values(), key=lambda i: i.item_id)
    reasons["eligible"] = len(kept)
    return kept, reasons


def select(items: list[Item], types: int, per_type: int, seed: int) -> tuple[list[Item], list[tuple[str, int]]]:
    """The slice: the `types` most common product types that have at least `per_type` eligible items (ties by name),
    `per_type` items of each drawn with a seeded generator per type. Returns the items (sorted by type, item_id) and
    the chosen types with their eligible counts. Same inputs, same slice, on any machine (string seeds are hashed
    with SHA-512 by `random.Random`, not with Python's per-process hash)."""
    counts = Counter(item.product_type for item in items)
    big_enough = sorted((t for t, n in counts.items() if n >= per_type), key=lambda t: (-counts[t], t))
    if len(big_enough) < types:
        raise ValueError(f"only {len(big_enough)} product types have at least {per_type} eligible items")
    chosen = big_enough[:types]
    by_type: dict[str, list[Item]] = {t: [] for t in chosen}
    for item in items:
        if item.product_type in by_type:
            by_type[item.product_type].append(item)
    picked = []
    for product_type in chosen:
        candidates = sorted(by_type[product_type], key=lambda i: i.item_id)
        picked += random.Random(f"{seed}:{product_type}").sample(candidates, per_type)  # noqa: S311 not crypto
    picked.sort(key=lambda i: (i.product_type, i.item_id))
    return picked, [(t, counts[t]) for t in chosen]


def write_slice(items: list[Item], path: Path) -> None:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(FIELDS)
    for item in items:
        writer.writerow(astuple(item))
    path.write_text(buffer.getvalue(), encoding="utf-8")


def read_slice(path: Path) -> list[Item]:
    reader = csv.DictReader(io.StringIO(path.read_text(encoding="utf-8")))
    if reader.fieldnames != FIELDS:
        raise ValueError(f"{path.name} columns are {reader.fieldnames}, expected {FIELDS}")
    items = []
    for row in reader:
        if not IMAGE_PATH.match(row["path"]):
            raise ValueError(f"{path.name}: unsafe image path {row['path']!r} for item {row['item_id']}")
        items.append(Item(**{**row, "width": int(row["width"]), "height": int(row["height"])}))
    return items


def licence_line(path: Path) -> str:
    """The line of the dataset's licence file that names the licence: the first of its first 30 non-empty lines that
    contains LICENCE_MARK, else its first non-empty line (which build_slice.py then refuses, D2)."""
    lines = [clean(line) for line in maybe_gunzip(path.read_bytes()).decode("utf-8", errors="replace").splitlines()]
    lines = [line for line in lines if line][:30]
    return next((line for line in lines if LICENCE_MARK in line), lines[0] if lines else "")
