"""Read versions.env (D6): KEY=VALUE lines, `#` comments. The shell scripts source the same file."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSIONS = ROOT / "versions.env"


def load(path: Path | None = None) -> dict[str, str]:
    path = path or VERSIONS
    values = {}
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or not key.isidentifier():
            raise ValueError(f"{path.name}:{number}: not KEY=VALUE: {raw!r}")
        values[key] = value
    return values


def image_ref(name: str, values: dict[str, str] | None = None) -> str:
    """A pinned image reference, <NAME>_IMAGE@<NAME>_DIGEST: QDRANT (docker-compose.yml, ci.yml), PYTHON (Dockerfile),
    NGINX (gateway/Dockerfile), FLOCI (docker-compose.yml, ci.yml)."""
    values = values or load()
    return f"{values[f'{name}_IMAGE']}@{values[f'{name}_DIGEST']}"


def qdrant_ref(values: dict[str, str] | None = None) -> str:
    return image_ref("QDRANT", values)
