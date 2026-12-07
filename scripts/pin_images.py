"""Pin the base images by digest (D6, D32): pull each versions.env <NAME>_IMAGE, read the digest Docker resolved,
and write it into versions.env and every file that uses the image, in one go. Replaces M1's pin_qdrant.py.

uv run python scripts/pin_images.py                   pull all four, then write the digests the registry served
uv run python scripts/pin_images.py --only PYTHON     one image (QDRANT, PYTHON, NGINX or FLOCI)
uv run python scripts/pin_images.py --check           exit 1 unless every file carries versions.env's reference

The digest is the image index (all platforms), the value Docker Hub shows for the tag; pulling `<image>@<digest>`
later gets exactly these bytes, or fails. Each file must reference its image exactly once.
"""

import argparse
import re
import subprocess
import sys
import time

import versions

DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
UNPINNED = "sha256:" + "0" * 64
ROOT = versions.ROOT
IMAGES = {
    "QDRANT": [ROOT / "docker-compose.yml", ROOT / ".github" / "workflows" / "ci.yml"],
    "PYTHON": [ROOT / "Dockerfile"],
    "NGINX": [ROOT / "gateway" / "Dockerfile"],
    "FLOCI": [ROOT / "docker-compose.yml", ROOT / ".github" / "workflows" / "ci.yml"],
}


def relative(path) -> str:
    return str(path.relative_to(versions.ROOT))


def references(text: str, image: str) -> list[str]:
    """Every `<image>@sha256:<hex>` in a file."""
    return re.findall(re.escape(image) + r"@sha256:[0-9a-f]{64}", text)


def rewrite(name: str, digest: str) -> list[str]:
    """Put `digest` into versions.env <name>_DIGEST and the one reference in each of IMAGES[name]; returns what
    changed."""
    if not DIGEST.match(digest) or digest == UNPINNED:
        raise ValueError(f"not a usable digest: {digest!r}")
    image = versions.load()[f"{name}_IMAGE"]
    changed = []
    env = versions.VERSIONS.read_text(encoding="utf-8")
    new_env, count = re.subn(rf"(?m)^{name}_DIGEST=.*$", f"{name}_DIGEST={digest}", env)
    if count != 1:
        raise ValueError(f"versions.env must have exactly one {name}_DIGEST line")
    if new_env != env:
        versions.VERSIONS.write_text(new_env, encoding="utf-8")
        changed.append("versions.env")
    for path in IMAGES[name]:
        text = path.read_text(encoding="utf-8")
        if len(references(text, image)) != 1:
            raise ValueError(f"{relative(path)} must reference {image}@sha256:… exactly once")
        new_text = re.sub(re.escape(image) + r"@sha256:[0-9a-f]{64}", f"{image}@{digest}", text)
        if new_text != text:
            path.write_text(new_text, encoding="utf-8")
            changed.append(relative(path))
    return changed


def check() -> list[str]:
    """Problems with the pins: an image not pinned yet, or a file that disagrees with versions.env."""
    values = versions.load()
    found = []
    for name, paths in IMAGES.items():
        image, digest = values[f"{name}_IMAGE"], values[f"{name}_DIGEST"]
        if not DIGEST.match(digest):
            found.append(f"versions.env {name}_DIGEST is not sha256:<64 hex>: {digest!r}")
        elif digest == UNPINNED:
            found.append(f"{name} is not pinned yet: run uv run python scripts/pin_images.py")
        for path in paths:
            refs = references(path.read_text(encoding="utf-8"), image)
            if refs != [f"{image}@{digest}"]:
                found.append(f"{relative(path)} has {refs or 'no reference'}, not {image}@{digest}")
    return found


def pull(image: str, attempts: int = 5) -> str:
    """docker pull with retries (large layers on a flaky line), then the digest of what was pulled."""
    for attempt in range(1, attempts + 1):
        result = subprocess.run(["docker", "pull", "-q", image], check=False, capture_output=True, text=True)
        if result.returncode == 0:
            break
        print(f"pull failed (attempt {attempt}/{attempts}): {result.stderr.strip()}")
        if attempt == attempts:
            raise SystemExit(1)
        time.sleep(10)
    repo = image.rsplit(":", 1)[0]
    digests = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{json .RepoDigests}}", image],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    found = sorted(set(re.findall(re.escape(repo) + r"@(sha256:[0-9a-f]{64})", digests)))
    if len(found) != 1:
        raise SystemExit(f"FAIL expected one digest for {repo}, Docker reports {digests.strip()}")
    return found[0]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="compare the files with versions.env, change nothing")
    parser.add_argument("--only", choices=sorted(IMAGES), help="pin one image")
    args = parser.parse_args()
    if args.check:
        problems = check()
        for problem in problems:
            print(f"FAIL {problem}")
        if not problems:
            files = sum(len(paths) for paths in IMAGES.values())
            print(f"OK   {len(IMAGES)} images pinned, the same in versions.env and {files} files")
        return 1 if problems else 0
    for name in [args.only] if args.only else list(IMAGES):
        image = versions.load()[f"{name}_IMAGE"]
        digest = pull(image)
        changed = rewrite(name, digest)
        print(f"pinned {image}@{digest}")
        print("  changed: " + (", ".join(changed) if changed else "nothing (already pinned to this digest)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
