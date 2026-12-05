"""Embedding the slice (D14) with the fake encoder: rows follow the slice, every picture is checked against its
sha256 first, and the embeddings file round-trips."""

import hashlib

import abo
import embed_catalog
import index_catalog
import numpy as np
import pytest
from conftest import image_path

from catalog import encoders, manifest, vectors


def catalog(tmp_path, n=70):
    items, sums = [], {}
    for k in range(n):
        path = image_path(k + 1)
        data = b"\xff\xd8\xff" + f"picture {k}".encode()
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_bytes(data)
        sums[path] = hashlib.sha256(data).hexdigest()
        kind = ("CHAIR", "SHOES", "RUG")[k % 3]
        items.append(
            abo.Item(f"B{k:04d}", f"i{k}", path, 200, 256, kind, "Red" if k % 5 == 0 else "", "", f"{kind} {k}")
        )
    return items, sums


def test_rows_follow_the_slice_and_match_single_calls(tmp_path):
    items, sums = catalog(tmp_path)
    fake = encoders.FakeEncoder(dim=8)
    lines = []
    image, title, timings = embed_catalog.embed(fake, items, tmp_path, sums, batch=16, report=lines.append)
    assert image.shape == title.shape == (70, 8)
    assert np.array_equal(image[37], fake.embed_images([(tmp_path / items[37].path).read_bytes()])[0])
    assert np.array_equal(title[69], fake.embed_texts([items[69].item_name])[0])
    assert set(timings) == {"images", "titles"}
    assert lines == []  # 5 batches of 16: no progress line before the 10th batch


def test_progress_lines_every_tenth_batch(tmp_path):
    items, sums = catalog(tmp_path)
    lines = []
    embed_catalog.embed(encoders.FakeEncoder(dim=8), items, tmp_path, sums, batch=4, report=lines.append)
    assert [line.split("(")[0].strip() for line in lines] == ["images 40/70"]


def test_a_changed_picture_is_refused(tmp_path):
    items, sums = catalog(tmp_path, n=3)
    (tmp_path / items[1].path).write_bytes(b"\xff\xd8\xffchanged")
    with pytest.raises(ValueError, match="sha256 differs"):
        embed_catalog.embed(encoders.FakeEncoder(dim=8), items, tmp_path, sums)


def test_an_unsafe_path_is_refused_before_reading(tmp_path):
    with pytest.raises(ValueError, match="unsafe image path"):
        embed_catalog.read_image(tmp_path, "../../etc/passwd.jpg", "0" * 64)


def test_embeddings_file_roundtrip(tmp_path):
    items, sums = catalog(tmp_path, n=5)
    fake = encoders.FakeEncoder(dim=8)
    image, title, _ = embed_catalog.embed(fake, items, tmp_path, sums)
    saved = vectors.Embeddings([i.item_id for i in items], image, title, {"model": "fake", "n": 5})
    vectors.save(saved, tmp_path / "e.npz")
    loaded = vectors.load(tmp_path / "e.npz")
    assert loaded.item_ids == saved.item_ids and loaded.meta == saved.meta
    assert np.array_equal(loaded.image, image) and np.array_equal(loaded.title, title)
    assert not list(tmp_path.glob("*.part.npz"))


def test_embeddings_refuse_bad_shapes():
    unit = np.eye(2, dtype=np.float32)
    with pytest.raises(ValueError, match="repeat"):
        vectors.Embeddings(["a", "a"], unit, unit, {})
    with pytest.raises(ValueError, match="float32"):
        vectors.Embeddings(["a", "b"], unit.astype(np.float64), unit, {})
    with pytest.raises(ValueError, match="unit length"):
        vectors.Embeddings(["a", "b"], unit * 2, unit, {})
    with pytest.raises(ValueError, match="differ in size"):
        vectors.Embeddings(["a"], np.eye(1, 2, dtype=np.float32), np.eye(1, 3, dtype=np.float32), {})


def test_a_stale_embeddings_file_is_named(tmp_path):
    pinned = manifest.load("siglip2-b16-256")
    meta = {"model": pinned.id, "revision": "0" * 40, "slice_sha256": "abc"}
    assert index_catalog.stale(meta, pinned, "abc") == [f"revision is {'0' * 40!r}, expected {pinned.revision!r}"]
    assert index_catalog.stale({**meta, "revision": pinned.revision}, pinned, "abc") == []


def test_summary_names_model_rows_and_rates(tmp_path):
    items, sums = catalog(tmp_path, n=4)
    image, title, timings = embed_catalog.embed(encoders.FakeEncoder(dim=8), items, tmp_path, sums)
    meta = {"model": "fake", "revision": "r", "slice_sha256": "s", "versions": {"python": "3.13"}}
    text = embed_catalog.summary(vectors.Embeddings([i.item_id for i in items], image, title, meta), timings, 4, False)
    assert "rows: 4, vectors per row: image + title, dim 8, float32\n" in text
    assert "norms: image 1.0000 to 1.0000" in text
    assert text.endswith("EMBEDDED: 4 rows\n")
