"""API settings from the environment (D21): the same names on the laptop (.env), in CI and, from M6, as Container
Apps settings. Nothing else configures the app."""

from collections.abc import Mapping
from dataclasses import dataclass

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

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        key = env.get("QDRANT_API_KEY", "")
        if len(key) < 32:
            raise ValueError("QDRANT_API_KEY is missing or shorter than 32 characters")
        image_base = env.get("IMAGE_BASE", DEFAULT_IMAGE_BASE).rstrip("/")
        if not image_base.startswith("https://"):
            raise ValueError("IMAGE_BASE must be an https:// URL")
        threads = env.get("ENCODER_THREADS", "")
        return cls(
            qdrant_url=env.get("QDRANT_URL", "http://127.0.0.1:6333"),
            qdrant_api_key=key,
            alias=env.get("INDEX_ALIAS", "catalog"),
            encoder=env.get("ENCODER", "siglip2-b16-256"),
            fake_dim=int(env.get("FAKE_DIM", "768")),
            image_base=image_base,
            threads=int(threads) if threads else None,
        )
