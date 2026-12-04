"""The slice rules (D3) and the ABO readers (D4) on synthetic files shaped like the real ones."""

import gzip
from collections import Counter

import abo
import pytest
from conftest import image_path, listing, write_images_csv, write_listings_tar


def test_english_prefers_en_us_then_other_english_tags():
    assert abo.english(
        [{"language_tag": "de_DE", "value": "Stuhl"}, {"language_tag": "en_US", "value": " Chair "}]
    ) == ("Chair")
    assert abo.english([{"language_tag": "en_IN", "value": "B"}, {"language_tag": "en_GB", "value": "A"}]) == "A"
    assert abo.english([{"language_tag": "en_US", "value": "  "}, {"language_tag": "en_GB", "value": "A"}]) == "A"
    assert abo.english([{"language_tag": "fr_FR", "value": "Chaise"}]) == ""
    assert abo.english(None) == ""
    assert abo.english("Chair") == ""


def test_text_is_one_line():
    assert abo.clean("Desk\nlamp,  brass\t") == "Desk lamp, brass"


def test_first_value_for_untagged_fields():
    assert abo.first_value([{"value": ""}, {"value": "SHOES"}]) == "SHOES"
    assert abo.first_value([]) == ""
    assert abo.first_value({"value": "SHOES"}) == ""


@pytest.mark.parametrize(
    ("path", "safe"),
    [
        ("8c/8ccb5859.jpg", True),
        ("0a/0a1b2c3d.png", True),
        ("../8ccb5859.jpg", False),
        ("8c/../../x.jpg", False),
        ("/8c/8ccb5859.jpg", False),
        ("8C/8CCB5859.jpg", False),
        ("8c/8ccb5859.gif", False),
        ("8c/8ccb5859.jpg?x=1", False),
        ("8c/sub/8ccb5859.jpg", False),
    ],
)
def test_only_abo_shaped_paths_are_safe(path, safe):
    assert bool(abo.IMAGE_PATH.match(path)) is safe


def test_listings_are_read_from_the_tar_in_member_order(tmp_path):
    records = [listing(f"B{n:02d}", f"i{n}", "CHAIR", {"en_US": str(n)}) for n in range(20)]
    tar = write_listings_tar(tmp_path / "l.tar", records, prefix="abo-listings/")
    ids = [r["item_id"] for r in abo.read_listings(tar)]
    # record n sits in file n % 16, files read 0…f: B00, B16, B01, B17, B02, …, B15
    assert ids[:4] == ["B00", "B16", "B01", "B17"]
    assert sorted(ids) == sorted(r["item_id"] for r in records)


def test_a_tar_without_sixteen_listing_files_is_refused(tmp_path):
    tar = write_listings_tar(tmp_path / "l.tar", [listing("B1", "i1", "CHAIR", {"en_US": "x"})], members=15)
    with pytest.raises(ValueError, match="expected 16 listings files"):
        list(abo.read_listings(tar))


def test_image_index_reads_gzip_or_plain_and_refuses_unsafe_paths(tmp_path):
    rows = [("a", image_path(1)), ("b", "../b.jpg")]
    for compress in (True, False):
        images, refused = abo.read_images(write_images_csv(tmp_path / f"i{compress}.csv.gz", rows, compress))
        assert images == {"a": abo.ImageRow(image_path(1), 200, 256)}
        assert refused == 1


def test_image_index_needs_its_columns(tmp_path):
    path = tmp_path / "i.csv.gz"
    path.write_bytes(gzip.compress(b"image_id,path\na,8c/8ccb5859.jpg\n"))
    with pytest.raises(ValueError, match="lacks columns"):
        abo.read_images(path)


def test_eligibility_and_its_reasons(catalog):
    tar, csv_path = catalog
    images, refused = abo.read_images(csv_path)
    items, reasons = abo.eligible(abo.read_listings(tar), images)
    assert refused == 1
    assert Counter(i.product_type for i in items) == {"CHAIR": 6, "SHOES": 5, "LAMP": 2}
    assert reasons["no English item name"] == 1
    assert reasons["no main image"] == 1
    assert reasons["main image not in the image index"] == 2  # img-unknown, and img9006 whose path was refused
    assert reasons["no product type"] == 1
    assert reasons["duplicate item_id"] == 1
    assert reasons["main image shared with another item"] == 1
    assert reasons["eligible"] == 13
    first = next(i for i in items if i.item_id == "B0001")
    assert first.item_name == "CHAIR 1"  # the first B0001 seen, not the duplicate
    assert len({i.image_id for i in items}) == len(items)


def test_selection_is_deterministic_and_balanced(catalog):
    tar, csv_path = catalog
    images, _ = abo.read_images(csv_path)
    items, _ = abo.eligible(abo.read_listings(tar), images)
    picked, chosen = abo.select(items, types=2, per_type=3, seed=6)
    assert chosen == [("CHAIR", 6), ("SHOES", 5)]  # LAMP has too few
    assert Counter(i.product_type for i in picked) == {"CHAIR": 3, "SHOES": 3}
    assert picked == sorted(picked, key=lambda i: (i.product_type, i.item_id))
    assert abo.select(list(reversed(items)), types=2, per_type=3, seed=6)[0] == picked  # input order doesn't matter
    others = {tuple(i.item_id for i in abo.select(items, 2, 3, seed)[0]) for seed in range(20)}
    assert len(others) > 1  # the seed matters


def test_ties_between_types_are_broken_by_name(catalog):
    tar, csv_path = catalog
    images, _ = abo.read_images(csv_path)
    items, _ = abo.eligible(abo.read_listings(tar), images)
    _, chosen = abo.select(items, types=3, per_type=2, seed=6)
    assert [t for t, _ in chosen] == ["CHAIR", "SHOES", "LAMP"]
    trimmed = [i for i in items if i.product_type != "CHAIR" or i.item_id <= "B0005"]  # CHAIR 5 = SHOES 5
    _, chosen = abo.select(trimmed, types=2, per_type=2, seed=6)
    assert [t for t, _ in chosen] == ["CHAIR", "SHOES"]


def test_too_few_big_types_is_an_error(catalog):
    tar, csv_path = catalog
    images, _ = abo.read_images(csv_path)
    items, _ = abo.eligible(abo.read_listings(tar), images)
    with pytest.raises(ValueError, match="only 2 product types have at least 5"):
        abo.select(items, types=3, per_type=5, seed=6)


def test_slice_csv_roundtrip_keeps_awkward_text(tmp_path):
    item = abo.Item("B1", "i1", image_path(1), 200, 256, "CHAIR", "", 'Brand "X", Inc.', "Chair, oak; 2-pack")
    abo.write_slice([item], tmp_path / "s.csv")
    assert abo.read_slice(tmp_path / "s.csv") == [item]
    assert (tmp_path / "s.csv").read_text().splitlines()[0] == ",".join(abo.FIELDS)


def test_slice_with_an_unsafe_path_is_refused(tmp_path):
    item = abo.Item("B1", "i1", "../x.jpg", 1, 1, "CHAIR", "", "", "x")
    abo.write_slice([item], tmp_path / "s.csv")
    with pytest.raises(ValueError, match="unsafe image path"):
        abo.read_slice(tmp_path / "s.csv")


def test_licence_line_from_gzip_or_plain(tmp_path):
    plain = tmp_path / "l.txt"
    plain.write_text("\n\nAttribution 4.0 International\n\n=====\n")
    packed = tmp_path / "l.gz"
    packed.write_bytes(gzip.compress(plain.read_bytes()))
    assert abo.licence_line(plain) == abo.licence_line(packed) == "Attribution 4.0 International"
    plain.write_text("Copyright Amazon.com\n\nCreative Commons Attribution 4.0 International Public License\n")
    assert abo.licence_line(plain) == "Creative Commons Attribution 4.0 International Public License"
    plain.write_text("Creative Commons Attribution-NonCommercial 4.0 International\n")
    assert abo.LICENCE_MARK not in abo.licence_line(plain)
