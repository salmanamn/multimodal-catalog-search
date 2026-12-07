"""The lab and CI use one pinned Qdrant, reachable only from the laptop, with keys (D6, D9, D36); every base image is
pinned the same way (D32)."""

import shutil

import pin_images
import pytest
import versions
import yaml

ROOT = versions.ROOT


def compose() -> dict:
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text())


def ci() -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())


def test_every_image_is_pinned_the_same_everywhere():
    assert pin_images.check() == []


def test_compose_and_ci_use_the_versions_env_reference():
    ref = versions.qdrant_ref()
    assert compose()["services"]["qdrant"]["image"] == ref
    assert ci()["jobs"]["integration"]["services"]["qdrant"]["image"] == ref


def test_floci_is_the_same_pinned_image_in_compose_and_ci():
    """The Terraform gate's emulator (D47): compose's `iac` profile and CI's iac-plan service run one image."""
    ref = versions.image_ref("FLOCI")
    assert ref.startswith("floci/floci-az:0.18.0@sha256:")
    floci = compose()["services"]["floci-az"]
    assert floci["image"] == ref and floci["profiles"] == ["iac"]
    assert floci["environment"]["FLOCI_AZ_TLS_ENABLED"] == "true"
    service = ci()["jobs"]["iac-plan"]["services"]["floci-az"]
    assert service["image"] == ref and service["env"]["FLOCI_AZ_TLS_ENABLED"] == "true"


def test_compose_publishes_on_loopback_only():
    for name, service in compose()["services"].items():
        for port in service.get("ports", []):
            assert port.startswith("127.0.0.1:"), f"{name}: {port}"


def test_qdrant_needs_a_key_and_sends_no_telemetry():
    local = compose()["services"]["qdrant"]["environment"]
    assert local["QDRANT__SERVICE__API_KEY"].startswith("${QDRANT_API_KEY:?")
    assert local["QDRANT__SERVICE__READ_ONLY_API_KEY"].startswith("${QDRANT_READ_ONLY_API_KEY:?")
    assert local["QDRANT__TELEMETRY_DISABLED"] == "true"
    job = ci()["jobs"]["integration"]
    service = job["services"]["qdrant"]["env"]
    assert service["QDRANT__TELEMETRY_DISABLED"] == "true"
    # service env can't read the env context: the same literals twice, CI-only keys (no secret exists to leak)
    assert len(service["QDRANT__SERVICE__API_KEY"]) >= 32
    assert job["env"]["QDRANT_API_KEY"] == service["QDRANT__SERVICE__API_KEY"]
    assert len(service["QDRANT__SERVICE__READ_ONLY_API_KEY"]) >= 32
    assert job["env"]["QDRANT_READ_ONLY_API_KEY"] == service["QDRANT__SERVICE__READ_ONLY_API_KEY"]
    assert service["QDRANT__SERVICE__READ_ONLY_API_KEY"] != service["QDRANT__SERVICE__API_KEY"]


def test_the_non_root_image():
    assert versions.load()["QDRANT_IMAGE"].endswith("-unprivileged")


def test_secrets_and_data_are_never_committed():
    ignored = (ROOT / ".gitignore").read_text().splitlines()
    assert ".env" in ignored
    assert "data/" in ignored
    example = (ROOT / ".env.example").read_text()
    for key in ("QDRANT_API_KEY", "QDRANT_READ_ONLY_API_KEY", "GATEWAY_KEY_PRIMARY", "GATEWAY_KEY_SECONDARY"):
        assert f"\n{key}=\n" in example  # empty in the example: each laptop makes its own


def test_ci_reads_nothing_secret_and_writes_nothing():
    workflow = ci()
    assert workflow["permissions"] == {"contents": "read"}
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert "secrets." not in text
    for job in workflow["jobs"].values():
        checkout = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@"))
        assert checkout["with"]["persist-credentials"] is False


FILES = ("versions.env", "docker-compose.yml", ".github/workflows/ci.yml", "Dockerfile", "gateway/Dockerfile")


@pytest.fixture
def copy(tmp_path, monkeypatch):
    """versions.env and the five files that use the images, copied to tmp_path; pin_images pointed at the copies,
    every image pinned to a made-up digest."""
    for name in FILES:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    monkeypatch.setattr(versions, "ROOT", tmp_path)
    monkeypatch.setattr(versions, "VERSIONS", tmp_path / "versions.env")
    images = {name: [tmp_path / p.relative_to(ROOT) for p in paths] for name, paths in pin_images.IMAGES.items()}
    monkeypatch.setattr(pin_images, "IMAGES", images)
    for name in images:
        pin_images.rewrite(name, "sha256:" + "a1" * 32)
    return tmp_path


def test_pin_writes_one_digest_into_versions_env_and_its_files(copy):
    digest = "sha256:" + "e7" * 32
    assert pin_images.rewrite("QDRANT", digest) == ["versions.env", "docker-compose.yml", ".github/workflows/ci.yml"]
    assert pin_images.rewrite("PYTHON", digest) == ["versions.env", "Dockerfile"]
    assert pin_images.rewrite("NGINX", digest) == ["versions.env", "gateway/Dockerfile"]
    assert pin_images.rewrite("FLOCI", digest) == ["versions.env", "docker-compose.yml", ".github/workflows/ci.yml"]
    assert pin_images.check() == []
    assert versions.load()["PYTHON_DIGEST"] == digest
    assert pin_images.rewrite("PYTHON", digest) == []


def test_pin_refuses_the_placeholder_and_junk(copy):
    with pytest.raises(ValueError, match="not a usable digest"):
        pin_images.rewrite("PYTHON", pin_images.UNPINNED)
    with pytest.raises(ValueError, match="not a usable digest"):
        pin_images.rewrite("NGINX", "latest")


def test_check_finds_a_file_that_drifted(copy):
    path = copy / "Dockerfile"
    path.write_text(path.read_text().replace("a1" * 32, "c5" * 32))
    [problem] = pin_images.check()
    assert problem.startswith("Dockerfile has")


def test_check_reports_an_image_not_pinned_yet(copy):
    for path in (copy / "versions.env", copy / "gateway" / "Dockerfile"):
        path.write_text(
            path.read_text().replace("NGINX_DIGEST=sha256:" + "a1" * 32, "NGINX_DIGEST=" + pin_images.UNPINNED)
        )
        path.write_text(path.read_text().replace("slim@sha256:" + "a1" * 32, "slim@" + pin_images.UNPINNED))
    assert pin_images.check() == ["NGINX is not pinned yet: run uv run python scripts/pin_images.py"]


def test_ci_never_installs_the_embed_group():
    """torch and the model stay on the laptop (D12): every sync skips the group, no `uv run` syncs it back."""
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    commands = [line.split("run:", 1)[1].strip() for line in text.splitlines() if line.strip().startswith("run: uv ")]
    syncs = [c for c in commands if c.startswith("uv sync")]
    assert syncs and all("--no-group embed" in c for c in syncs)
    runs = [c for c in commands if c.startswith("uv run")]
    assert runs and all(c.startswith("uv run --no-sync") for c in runs)


def test_torch_comes_only_from_the_cpu_index():
    import tomllib

    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    [index] = project["tool"]["uv"]["index"]
    assert (index["url"], index["explicit"]) == ("https://download.pytorch.org/whl/cpu", True)
    sources = project["tool"]["uv"]["sources"]
    assert set(sources) == {"torch", "torchvision"}
    assert all(source == [{"index": index["name"]}] for source in sources.values())
    groups = project["dependency-groups"]
    assert not [d for d in project["project"]["dependencies"] + groups["dev"] if d.startswith(("torch", "open-clip"))]
    assert project["tool"]["uv"]["default-groups"] == ["dev", "embed"]  # the laptop gets the encoder with `uv sync`


def test_the_index_model_has_a_manifest_and_a_reference():
    model = versions.load()["INDEX_MODEL"]
    assert (ROOT / "models" / f"{model}.manifest").is_file()
    assert int(versions.load()["INDEX_VERSION"]) >= 1
    assert versions.load()["INDEX_ALIAS"] == "catalog"


def test_protect_main_requires_every_ci_job():
    text = (ROOT / "scripts" / "protect-main.sh").read_text()
    line = next(line for line in text.splitlines() if line.startswith("CHECKS=("))
    checks = line.removeprefix("CHECKS=(").removesuffix(")").split()
    assert sorted(checks) == sorted(job["name"] for job in ci()["jobs"].values())
    assert "containers" in checks  # M5's fifth required check (D38)
    assert {"iac-static", "iac-plan"} <= set(checks)  # M6's sixth and seventh (D47)
