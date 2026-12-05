"""The committed drift reference (D15) belongs to the pinned model: written on the laptop by
`scripts/model_reference.py --write`, checked here without the model (CI), and against the model by
`uv run pytest -m model`."""

import json

import model_reference
import numpy as np
import versions

from catalog import manifest, probe


def test_reference_matches_the_pinned_model():
    pinned = manifest.load(versions.load()["INDEX_MODEL"])
    reference = json.loads(model_reference.reference_path(pinned.id).read_text(encoding="utf-8"))
    assert (reference["model"], reference["revision"]) == (pinned.id, pinned.revision)
    assert reference["text_probe"] == probe.TEXT
    for kind in ("image", "text"):
        vector = np.asarray(reference[kind], dtype=np.float32)
        assert vector.shape == (pinned.dim,)
        assert abs(float(np.linalg.norm(vector)) - 1) < 1e-4


def test_the_probe_picture_is_fixed():
    pixels = probe.pattern()
    assert pixels.shape == (256, 256, 3) and pixels.dtype == np.uint8
    assert int(pixels.sum()) == 23925935  # any change to the probe needs a new reference
