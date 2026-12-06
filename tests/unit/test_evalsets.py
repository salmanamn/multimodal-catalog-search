"""The eval sets (D24): a seeded, stratified split with no overlap, deterministic augmented pictures, name variants
and strict query and judgement files."""

import io

import abo
import pytest
import versions
from PIL import Image

from catalog import evalsets


def item(k: int, product_type: str, name: str = "", brand: str = "", color: str = "") -> abo.Item:
    return abo.Item(f"I{k:04d}", f"m{k}", f"{k:02x}/{k:08x}.jpg", 9, 9, product_type, color, brand, name or f"x{k}")


def photo() -> bytes:
    image = Image.new("RGB", (120, 90))
    for x in range(120):
        for y in range(90):
            image.putpixel((x, y), (x * 2, y * 2, (x + y) % 256))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=95)
    return buffer.getvalue()


ITEMS = [item(k, ("A", "B", "C")[k % 3]) for k in range(60)]


def test_split_is_stratified_disjoint_and_seeded():
    tuning, holdout = evalsets.split(ITEMS, 6, 5)
    assert len(tuning) == len(holdout) == 15
    assert not set(tuning) & set(holdout)
    types = {i.item_id: i.product_type for i in ITEMS}
    for kind in "ABC":
        assert sum(types[i] == kind for i in tuning) == 5 and sum(types[i] == kind for i in holdout) == 5
    assert evalsets.split(list(reversed(ITEMS)), 6, 5) == (tuning, holdout)  # input order doesn't matter
    assert evalsets.split(ITEMS, 7, 5) != (tuning, holdout)


def test_split_refuses_a_type_too_small():
    with pytest.raises(ValueError, match="needs 42"):
        evalsets.split(ITEMS, 6, 21)


def test_the_real_split_has_400_items_on_each_side():
    params = versions.load()
    items = abo.read_slice(versions.ROOT / "dataset" / "slice.csv")
    tuning, holdout = evalsets.split(items, params["EVAL_SEED"], int(params["EVAL_PER_TYPE"]))
    assert len(tuning) == len(holdout) == 400 and not set(tuning) & set(holdout)


def test_augment_is_deterministic_changed_and_a_jpeg():
    data = photo()
    first = evalsets.augment(data, "I0001")
    assert first == evalsets.augment(data, "I0001")
    assert first != data and first != evalsets.augment(data, "I0002")
    with Image.open(io.BytesIO(first)) as image:
        assert image.format == "JPEG"
        assert 120 * 0.8 * 0.7 - 1 <= image.width <= 120 * 0.95 + 1


def test_variants_ignore_brand_and_colour_words():
    items = [
        item(1, "SOFA", "Rivet Revolve Modern Sofa, 80 inch, Grey", "Rivet", "Grey"),
        item(2, "SOFA", "Rivet Revolve Modern Sofa, 80 inch, Blue", "Rivet", "Blue"),
        item(3, "SOFA", "Stone Beam Sofa with Wood Frame", "Stone"),
        item(4, "RUG", "Revolve Modern Sofa 80"),  # 4 of the 5 words of items 1 and 2: 0.8, another type
    ]
    found = evalsets.variants(items)
    assert found["I0001"] == {"I0002", "I0004"} and found["I0002"] == {"I0001", "I0004"}
    assert "I0003" not in found


def test_variants_threshold_is_inclusive_at_seven_tenths():
    # 7 words in common, 10 in the union: 0.7, variants
    assert evalsets.variants([item(1, "X", "a b c d e f g h"), item(2, "X", "a b c d e f g x y")]) == {
        "I0001": {"I0002"},
        "I0002": {"I0001"},
    }
    # 6 in common, 9 in the union: 0.67, not variants
    assert evalsets.variants([item(3, "X", "a b c d e f g"), item(4, "X", "a b c d e f x y")]) == {}
