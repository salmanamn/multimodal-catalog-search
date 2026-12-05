"""The real index model on the laptop (D15): `uv run pytest -m model`. Needs the files from scripts/fetch_model.py,
the embed group and the reference written by `scripts/model_reference.py --write`. CI never runs these."""

import json

import model_reference
import numpy as np
import pytest
import versions

from catalog import encoders, manifest

pytestmark = pytest.mark.model

PINNED = manifest.load(versions.load()["INDEX_MODEL"])


@pytest.fixture(scope="module")
def encoder():
    problems = manifest.verify_local(PINNED)
    if problems:
        pytest.fail("model files missing or wrong: " + "; ".join(problems) + " (run scripts/fetch_model.py)")
    return encoders.load(PINNED.id)


@pytest.fixture(scope="module")
def measured(encoder):
    return model_reference.measure(encoder)


def test_vectors_have_the_manifest_size_and_unit_length(measured):
    for kind in ("image", "text"):
        assert measured[kind].shape == (PINNED.dim,)
        assert abs(float(np.linalg.norm(measured[kind])) - 1) < 1e-4


def test_colours_are_told_apart(measured):
    for ok, text in model_reference.colour_check(measured):
        assert ok, text


def test_no_drift_from_the_reference(measured):
    path = model_reference.reference_path(PINNED.id)
    reference = json.loads(path.read_text(encoding="utf-8"))
    for ok, text in model_reference.compare(measured, reference, PINNED):
        assert ok, text


def test_the_same_input_gives_the_same_vector(encoder):
    first = encoder.embed_texts(["oak dining table", "blue running shoes"])
    again = encoder.embed_texts(["blue running shoes", "oak dining table"])
    assert np.allclose(first, again[::-1], atol=1e-5)  # order and batch position don't matter
