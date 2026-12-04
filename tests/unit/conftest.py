"""Synthetic ABO files shaped like the real ones (abo.py's docstring): a listings tar with 16 JSON-lines members and an
images.csv.gz. The real format is first met on the laptop (M1 Step 8); these keep the logic honest meanwhile."""

import gzip
import io
import json
import tarfile
from pathlib import Path

import pytest


def listing(item_id: str, image_id: str | None, product_type: str | None, names: dict[str, str], **extra) -> dict:
    record = {
        "item_id": item_id,
        "item_name": [{"language_tag": tag, "value": value} for tag, value in names.items()],
        "domain_name": "amazon.com",
    }
    if image_id is not None:
        record["main_image_id"] = image_id
    if product_type is not None:
        record["product_type"] = [{"value": product_type}]
    for field, value in extra.items():
        record[field] = [{"language_tag": "en_US", "value": value}]
    return record


def write_listings_tar(path: Path, records: list[dict], prefix: str = "", members: int = 16) -> Path:
    """Spread `records` over listings_0 … listings_f (record n in file n % 16), gzip each, put them in a tar."""
    files: dict[int, list[str]] = {n: [] for n in range(members)}
    for n, record in enumerate(records):
        files[n % members].append(json.dumps(record))
    with tarfile.open(path, "w") as tar:
        for n, lines in files.items():
            data = gzip.compress(("\n".join(lines) + "\n").encode())
            info = tarfile.TarInfo(f"{prefix}listings/metadata/listings_{n:x}.json.gz")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        licence = b"Attribution 4.0 International\n"
        info = tarfile.TarInfo(f"{prefix}LICENSE-CC-BY-4.0.txt")
        info.size = len(licence)
        tar.addfile(info, io.BytesIO(licence))
    return path


def write_images_csv(path: Path, rows: list[tuple[str, str]], compress: bool = True) -> Path:
    text = "image_id,height,width,path\n" + "".join(f"{i},256,200,{p}\n" for i, p in rows)
    path.write_bytes(gzip.compress(text.encode()) if compress else text.encode())
    return path


def image_path(n: int) -> str:
    digest = f"{n:08x}"
    return f"{digest[:2]}/{digest}.jpg"


@pytest.fixture
def catalog(tmp_path: Path) -> tuple[Path, Path]:
    """3 types: CHAIR 6 eligible, SHOES 5, LAMP 2 — plus one record for every reason to leave a listing out."""
    records, rows = [], []
    n = 0
    for product_type, count in (("CHAIR", 6), ("SHOES", 5), ("LAMP", 2)):
        for _ in range(count):
            n += 1
            records.append(listing(f"B{n:04d}", f"img{n}", product_type, {"en_US": f"{product_type} {n}"}))
            rows.append((f"img{n}", image_path(n)))
    records += [
        listing("B9001", "img9001", "CHAIR", {"de_DE": "Stuhl"}),  # no English name
        listing("B9002", None, "CHAIR", {"en_US": "no image"}),  # no main image
        listing("B9003", "img-unknown", "CHAIR", {"en_US": "image not indexed"}),
        listing("B9004", "img9004", None, {"en_US": "no type"}),
        listing("B0001", "img1", "CHAIR", {"en_US": "duplicate item id"}),
        listing("B9005", "img2", "CHAIR", {"en_US": "shares B0002's picture"}),
        listing("B9006", "img9006", "CHAIR", {"en_US": "unsafe path"}),
    ]
    rows += [("img9004", image_path(9004)), ("img9006", "../../etc/passwd.jpg")]
    return write_listings_tar(tmp_path / "abo-listings.tar", records), write_images_csv(
        tmp_path / "images.csv.gz", rows
    )
