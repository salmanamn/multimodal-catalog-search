"""The committed dataset files (D3, D4): dataset/slice.csv is the slice versions.env describes, and
dataset/images.sha256 covers exactly its images. CI has no images; these checks need none."""

from collections import Counter

import abo
import fetch_images
import versions

ROOT = versions.ROOT
PARAMS = versions.load()


def slice_items() -> list[abo.Item]:
    return abo.read_slice(ROOT / "dataset" / "slice.csv")


def test_slice_has_the_shape_versions_env_says():
    items = slice_items()
    types, per_type = int(PARAMS["SLICE_TYPES"]), int(PARAMS["SLICE_PER_TYPE"])
    assert len(items) == types * per_type
    assert set(Counter(i.product_type for i in items).values()) == {per_type}
    assert len(Counter(i.product_type for i in items)) == types


def test_slice_has_no_repeats_and_is_sorted():
    items = slice_items()
    assert len({i.item_id for i in items}) == len(items)
    assert len({i.image_id for i in items}) == len(items)
    assert len({i.path for i in items}) == len(items)
    assert items == sorted(items, key=lambda i: (i.product_type, i.item_id))


def test_every_row_has_a_name_and_a_safe_path():
    for item in slice_items():
        assert item.item_name, item.item_id
        assert abo.IMAGE_PATH.match(item.path), item.path
        assert item.width > 0 and item.height > 0, item.item_id


def test_checksums_cover_exactly_the_slice():
    sums = fetch_images.read_sums(ROOT / "dataset" / "images.sha256")
    assert set(sums) == {i.path for i in slice_items()}
    assert all(len(d) == 64 and set(d) <= set("0123456789abcdef") for d in sums.values())


def test_sources_are_checksummed():
    lines = (ROOT / "dataset" / "sources.sha256").read_text().splitlines()
    names = [line.split("  ", 1)[1] for line in lines]
    assert names == ["archives/abo-listings.tar", "images/metadata/images.csv.gz", "LICENSE-CC-BY-4.0.txt"]


def test_attribution_is_in_the_repo():
    text = (ROOT / "DATA_LICENSE.md").read_text()
    assert "CC BY 4.0" in text
    assert "Amazon.com" in text
    assert "https://creativecommons.org/licenses/by/4.0/" in text
