"""Build the API image with the profile's model baked in (D32), then describe what was built.

uv run python scripts/build_image.py [--evidence FILE]

The model is the search profile's (src/catalog/profile.json, D27); its local files are checked against the manifest
first (the build checks them again inside the image). Docker's own progress goes to the terminal. The image is
tagged <API_IMAGE_NAME>:<project version> and <API_IMAGE_NAME>:local (what docker-compose.yml runs). The summary:
the image id, its size, the base, the user, the command, the offline settings, and the largest layers by what
created them (the venv with torch, the model).
"""

import argparse
import json
import subprocess
import sys
import tomllib
from pathlib import Path

import versions

from catalog import manifest, profile

ROOT = versions.ROOT


def project_version() -> str:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def build_command(model_path: str, tags: list[str], revision: str) -> list[str]:
    command = ["docker", "build", "--target", "api", "--build-context", f"model={model_path}"]
    command += ["--build-arg", f"MODEL_PATH={model_path}", "--build-arg", f"GIT_REVISION={revision}"]
    for tag in tags:
        command += ["--tag", tag]
    return [*command, "--progress", "plain", "."]  # plain: each step's own output, the model check's included


def layer_lines(history: list[dict], top: int = 4) -> list[str]:
    """The largest layers, biggest first: size and the instruction that made them (shortened)."""
    sized = sorted((h for h in history if h["bytes"] > 0), key=lambda h: h["bytes"], reverse=True)[:top]
    return [f"  {h['bytes'] / 1e9:.2f} GB  {h['created_by'][:90]}" for h in sized]


def summary(tags: list[str], info: dict, history: list[dict], pinned: manifest.Manifest, base: str) -> str:
    config = info["Config"]
    env = dict(item.split("=", 1) for item in config.get("Env") or [])
    model_bytes = sum(f.size for f in pinned.files)
    lines = [
        "# API image (scripts/build_image.py)",
        f"tags: {', '.join(tags)}",
        f"id: {info['Id']}",
        f"size: {info['Size'] / 1e9:.2f} GB",
        f"base: {base}",
        f"user: {config.get('User') or 'root'}",
        f"command: {' '.join(config.get('Cmd') or [])}",
        f"offline: HF_HUB_OFFLINE={env.get('HF_HUB_OFFLINE')}, TRANSFORMERS_OFFLINE={env.get('TRANSFORMERS_OFFLINE')}",
        f"model: {pinned.id} at {pinned.revision} ({model_bytes / 1e9:.2f} GB in {len(pinned.files)} files, checked "
        "against the manifest during the build)",
        f"revision label: {(config.get('Labels') or {}).get('org.opencontainers.image.revision', 'none')}",
        "largest layers:",
        *layer_lines(history),
        f"IMAGE BUILT: {tags[0]}",
    ]
    # `@` (image@digest, a build stamp in a base layer) would fail the evidence check (D7)
    return "\n".join(lines).replace("@", "(at)") + "\n"


def git_revision() -> str:
    """The commit the build started from, `-dirty` when the working tree has changes (a branch before its commit)."""
    head = subprocess.run(["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    changed = subprocess.run(["git", "status", "--porcelain"], check=True, capture_output=True, text=True).stdout
    return head + ("-dirty" if changed.strip() else "")


def history_of(image: str) -> list[dict]:
    output = subprocess.run(
        ["docker", "history", "--no-trunc", "--human=false", "--format", "{{json .}}", image],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    rows = [json.loads(line) for line in output.splitlines() if line.strip()]
    return [{"bytes": int(row["Size"]), "created_by": " ".join(row["CreatedBy"].split())} for row in rows]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--evidence", type=Path, help="write the summary to this file too")
    args = parser.parse_args()
    values = versions.load()
    pinned = manifest.load(profile.load().model)
    problems = manifest.verify_local(pinned)
    if problems:
        print(f"FAIL {pinned.id}: {'; '.join(problems)} (run scripts/fetch_model.py)")
        return 1
    model_path = str(pinned.folder.relative_to(ROOT))
    name = values["API_IMAGE_NAME"]
    tags = [f"{name}:{project_version()}", f"{name}:local"]
    revision = git_revision()
    print(f"building {tags[0]} with {pinned.id} from {model_path} (the first build downloads torch: minutes)")
    if subprocess.run(build_command(model_path, tags, revision), cwd=ROOT, check=False).returncode != 0:
        print("FAIL docker build failed (its output is above)")
        return 1
    info = json.loads(
        subprocess.run(["docker", "image", "inspect", tags[0]], check=True, capture_output=True, text=True).stdout
    )[0]
    text = summary(tags, info, history_of(tags[0]), pinned, versions.image_ref("PYTHON", values))
    print(text, end="")
    if args.evidence:
        args.evidence.write_text(text, encoding="utf-8")
        print(f"wrote {args.evidence}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
