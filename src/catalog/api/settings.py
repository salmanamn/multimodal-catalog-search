"""API settings from the environment (D21): the same names on the laptop (.env), in CI and, from M6, as Container
Apps settings. Defaults for the model and the scoring come from the search profile (D27); nothing else configures
the app."""

from collections.abc import Mapping
from dataclasses import dataclass

from catalog import profile as profiles

DEFAULT_IMAGE_BASE = "https://amazon-berkeley-objects.s3.amazonaws.com/images/small"


@dataclass(frozen=True)
class Settings:
    qdrant_url: str
    qdrant_api_key: str
    alias: str
    encoder: str  # a model id with a manifest, or "fake" (CI, tests)
    fake_dim: int
    image_base: str
    threads: int | None
    text_vector: str  # default scoring per kind of query (profile names, D26)
    image_vector: str
    similar_vector: str

    @classmethod
    def from_env(cls, env: Mapping[str, str], profile: profiles.Profile | None = None) -> "Settings":
        profile = profile or profiles.load()
        key = env.get("QDRANT_API_KEY", "")
        if len(key) < 32:
            raise ValueError("QDRANT_API_KEY is missing or shorter than 32 characters")
        image_base = env.get("IMAGE_BASE", DEFAULT_IMAGE_BASE).rstrip("/")
        if not image_base.startswith("https://"):
            raise ValueError("IMAGE_BASE must be an https:// URL")
        threads = env.get("ENCODER_THREADS", "")
        chosen = {
            "TEXT_VECTOR": (env.get("TEXT_VECTOR", profile.text), profiles.TEXT_VECTORS),
            "IMAGE_VECTOR": (env.get("IMAGE_VECTOR", profile.image), profiles.IMAGE_VECTORS),
            "SIMILAR_VECTOR": (env.get("SIMILAR_VECTOR", profile.similar), profiles.IMAGE_VECTORS),
        }
        for name, (value, allowed) in chosen.items():
            if value not in allowed:
                raise ValueError(f"{name} must be one of {', '.join(allowed)}")
        return cls(
            qdrant_url=env.get("QDRANT_URL", "http://127.0.0.1:6333"),
            qdrant_api_key=key,
            alias=env.get("INDEX_ALIAS", "catalog"),
            encoder=env.get("ENCODER", profile.model),
            fake_dim=int(env.get("FAKE_DIM", "768")),
            image_base=image_base,
            threads=int(threads) if threads else None,
            text_vector=chosen["TEXT_VECTOR"][0],
            image_vector=chosen["IMAGE_VECTOR"][0],
            similar_vector=chosen["SIMILAR_VECTOR"][0],
        )
