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


def qdrant_ref(values: dict[str, str] | None = None) -> str:
    """The pinned image reference used by docker-compose.yml and ci.yml: <image>@<digest>."""
    values = values or load()
    return f"{values['QDRANT_IMAGE']}@{values['QDRANT_DIGEST']}"
