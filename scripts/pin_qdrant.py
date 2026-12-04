"""Pin the Qdrant image by digest (D6): pull versions.env QDRANT_IMAGE, read the digest Docker resolved, and write it
into versions.env, docker-compose.yml and .github/workflows/ci.yml in one go.

uv run python scripts/pin_qdrant.py            pull, then write the digest the registry served
uv run python scripts/pin_qdrant.py --check    exit 1 unless all three files carry the same pinned reference

The digest is the image index (all platforms), the value Docker Hub shows for the tag; pulling `<image>@<digest>`
later gets exactly these bytes, or fails.
"""

import argparse
import re
import subprocess
import sys
import time

import versions

DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
UNPINNED = "sha256:" + "0" * 64
FILES = [versions.ROOT / "docker-compose.yml", versions.ROOT / ".github" / "workflows" / "ci.yml"]


def references(text: str, image: str) -> list[str]:
    """Every `<image>@sha256:<hex>` in a file."""
    return re.findall(re.escape(image) + r"@sha256:[0-9a-f]{64}", text)


def rewrite(image: str, digest: str) -> list[str]:
    """Put `digest` into versions.env and every reference to `image` in FILES; returns what changed."""
    if not DIGEST.match(digest) or digest == UNPINNED:
        raise ValueError(f"not a usable digest: {digest!r}")
    changed = []
    env = versions.VERSIONS.read_text(encoding="utf-8")
    new_env, count = re.subn(r"(?m)^QDRANT_DIGEST=.*$", f"QDRANT_DIGEST={digest}", env)
    if count != 1:
        raise ValueError("versions.env must have exactly one QDRANT_DIGEST line")
    if new_env != env:
        versions.VERSIONS.write_text(new_env, encoding="utf-8")
        changed.append("versions.env")
    for path in FILES:
        text = path.read_text(encoding="utf-8")
        if len(references(text, image)) != 1:
            raise ValueError(f"{path.name} must reference {image}@sha256:… exactly once")
        new_text = re.sub(re.escape(image) + r"@sha256:[0-9a-f]{64}", f"{image}@{digest}", text)
        if new_text != text:
            path.write_text(new_text, encoding="utf-8")
            changed.append(str(path.relative_to(versions.ROOT)))
    return changed


def check() -> list[str]:
    """Problems with the pin: unpinned, or the three files disagree."""
    values = versions.load()
    image, digest = values["QDRANT_IMAGE"], values["QDRANT_DIGEST"]
    found = []
    if not DIGEST.match(digest):
        found.append(f"versions.env QDRANT_DIGEST is not sha256:<64 hex>: {digest!r}")
    elif digest == UNPINNED:
        found.append("Qdrant is not pinned yet: run uv run python scripts/pin_qdrant.py")
    for path in FILES:
        refs = references(path.read_text(encoding="utf-8"), image)
        if refs != [f"{image}@{digest}"]:
            found.append(f"{path.relative_to(versions.ROOT)} has {refs or 'no reference'}, not {image}@{digest}")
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
    parser.add_argument("--check", action="store_true", help="compare the three files, change nothing")
    args = parser.parse_args()
    if args.check:
        problems = check()
        for problem in problems:
            print(f"FAIL {problem}")
        if not problems:
            print(f"OK   {versions.qdrant_ref()} in versions.env, docker-compose.yml, ci.yml")
        return 1 if problems else 0
    image = versions.load()["QDRANT_IMAGE"]
    digest = pull(image)
    changed = rewrite(image, digest)
    print(f"pinned {image}@{digest}")
    print("changed: " + (", ".join(changed) if changed else "nothing (already pinned to this digest)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
