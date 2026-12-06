"""The search profile (D27): valid names only, the API's defaults come from it, the environment still overrides,
and versions.env agrees with it about the index model."""

import pytest
import versions

from catalog import manifest
from catalog import profile as profiles
from catalog.api.settings import Settings

KEY = {"QDRANT_API_KEY": "k" * 32}


def test_the_committed_profile_loads_and_round_trips():
    chosen = profiles.load()
    assert profiles.dump(chosen) == profiles.PATH.read_text(encoding="utf-8")


def test_versions_index_model_is_the_profiles():
    assert versions.load()["INDEX_MODEL"] == profiles.load().model


def test_both_ab_models_are_pinned_by_a_manifest():
    params = versions.load()
    incumbent, challenger = manifest.load(params["AB_INCUMBENT"]), manifest.load(params["AB_CHALLENGER"])
    assert (incumbent.dim, challenger.dim) == (768, 512)
    assert profiles.load().model in (incumbent.id, challenger.id)


def test_the_challenger_manifest_pins_safetensors_only():
    pinned = manifest.load("openclip-b32-laion2b")
    assert pinned.revision == "1a25a446712ba5ee05982a381eed697ef9b435cf" and pinned.licence == "mit"
    names = sorted(f.name for f in pinned.files)
    assert names == ["open_clip_config.json", "open_clip_model.safetensors"]


@pytest.mark.parametrize(
    "change",
    [{"model": "Bad Model"}, {"text": "bm25"}, {"image": "hybrid-bm25"}, {"similar": "everything"}],
)
def test_invalid_profiles_are_refused(change):
    fields = {"model": "m", "text": "image", "image": "image", "similar": "image", "decided": "test", **change}
    with pytest.raises(ValueError):
        profiles.Profile(**fields)


def test_unknown_or_missing_keys_are_refused(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text('{"model": "m", "text": "image", "image": "image", "similar": "image"}', encoding="utf-8")
    with pytest.raises(ValueError, match="keys"):
        profiles.load(path)


def test_settings_take_the_profiles_defaults():
    chosen = profiles.Profile("some-model", "hybrid-bm25", "hybrid", "title", "test")
    settings = Settings.from_env(KEY, profile=chosen)
    assert (settings.encoder, settings.text_vector, settings.image_vector, settings.similar_vector) == (
        "some-model",
        "hybrid-bm25",
        "hybrid",
        "title",
    )


def test_the_environment_overrides_the_profile():
    env = {**KEY, "ENCODER": "fake", "TEXT_VECTOR": "title", "IMAGE_VECTOR": "title", "SIMILAR_VECTOR": "hybrid"}
    settings = Settings.from_env(env)
    assert (settings.encoder, settings.text_vector, settings.image_vector, settings.similar_vector) == (
        "fake",
        "title",
        "title",
        "hybrid",
    )


@pytest.mark.parametrize("name", ["TEXT_VECTOR", "IMAGE_VECTOR", "SIMILAR_VECTOR"])
def test_a_wrong_vector_setting_is_refused(name):
    value = "hybrid-bm25" if name != "TEXT_VECTOR" else "bm25"
    with pytest.raises(ValueError, match=name):
        Settings.from_env({**KEY, name: value})
