"""The encoder interface (D12): the fake encoder CI uses, and the real one refusing unverified files before it
imports torch (so this runs without the embed group)."""

import sys

import numpy as np
import pytest

from catalog import encoders, manifest


def test_fake_vectors_are_unit_length_float32_and_repeatable():
    fake = encoders.FakeEncoder(dim=16)
    images = fake.embed_images([b"a", b"b", b"a"])
    assert images.dtype == np.float32 and images.shape == (3, 16)
    assert np.allclose(np.linalg.norm(images, axis=1), 1.0)
    assert np.array_equal(images[0], images[2])
    assert not np.allclose(images[0], images[1])
    assert np.array_equal(encoders.FakeEncoder(dim=16).embed_images([b"a"])[0], images[0])  # same on any run


def test_fake_images_and_texts_differ_for_the_same_bytes():
    fake = encoders.FakeEncoder(dim=16)
    assert not np.allclose(fake.embed_images([b"chair"]), fake.embed_texts(["chair"]))


def test_fake_empty_batches():
    fake = encoders.FakeEncoder(dim=8)
    assert fake.embed_images([]).shape == (0, 8)
    assert fake.embed_texts([]).shape == (0, 8)


def test_normalise_refuses_a_zero_vector():
    assert np.allclose(encoders.normalise(np.array([[3.0, 4.0]])), [[0.6, 0.8]])
    with pytest.raises(ValueError, match="zero vector"):
        encoders.normalise(np.array([[0.0, 0.0]]))


def test_the_fake_satisfies_the_interface():
    fake: encoders.Encoder = encoders.FakeEncoder()
    assert fake.dim == 768 and fake.name == "fake"


def test_the_real_encoder_refuses_unverified_files_before_importing_torch(tmp_path, monkeypatch):
    monkeypatch.setattr(manifest, "DATA", tmp_path)  # an empty model folder
    loaded = set(sys.modules)
    with pytest.raises(RuntimeError, match=r"local files don't match models/siglip2-b16-256.manifest"):
        encoders.load("siglip2-b16-256")
    assert not {"torch", "open_clip"} & (set(sys.modules) - loaded)
