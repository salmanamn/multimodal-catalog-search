"""The lab and CI use one pinned Qdrant, reachable only from the laptop, with a key (D6, D9)."""

import shutil

import pin_qdrant
import pytest
import versions
import yaml

ROOT = versions.ROOT


def compose() -> dict:
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text())


def ci() -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())


def test_qdrant_is_pinned_the_same_everywhere():
    assert pin_qdrant.check() == []


def test_compose_and_ci_use_the_versions_env_reference():
    ref = versions.qdrant_ref()
    assert compose()["services"]["qdrant"]["image"] == ref
    assert ci()["jobs"]["integration"]["services"]["qdrant"]["image"] == ref


def test_compose_publishes_on_loopback_only():
    for port in compose()["services"]["qdrant"]["ports"]:
        assert port.startswith("127.0.0.1:"), port


def test_qdrant_needs_a_key_and_sends_no_telemetry():
    local = compose()["services"]["qdrant"]["environment"]
    assert local["QDRANT__SERVICE__API_KEY"].startswith("${QDRANT_API_KEY:?")
    assert local["QDRANT__TELEMETRY_DISABLED"] == "true"
    job = ci()["jobs"]["integration"]
    service = job["services"]["qdrant"]["env"]
    assert service["QDRANT__TELEMETRY_DISABLED"] == "true"
    # service env can't read the env context: the same literal twice, a CI-only key (no secret exists to leak)
    assert len(service["QDRANT__SERVICE__API_KEY"]) >= 32
    assert job["env"]["QDRANT_API_KEY"] == service["QDRANT__SERVICE__API_KEY"]


def test_the_non_root_image():
    assert versions.load()["QDRANT_IMAGE"].endswith("-unprivileged")


def test_secrets_and_data_are_never_committed():
    ignored = (ROOT / ".gitignore").read_text().splitlines()
    assert ".env" in ignored
    assert "data/" in ignored
    assert "QDRANT_API_KEY=\n" in (ROOT / ".env.example").read_text()


def test_ci_reads_nothing_secret_and_writes_nothing():
    workflow = ci()
    assert workflow["permissions"] == {"contents": "read"}
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert "secrets." not in text
    for job in workflow["jobs"].values():
        checkout = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@"))
        assert checkout["with"]["persist-credentials"] is False


@pytest.fixture
def copy(tmp_path, monkeypatch):
    """versions.env, docker-compose.yml and ci.yml copied to tmp_path; pin_qdrant pointed at the copies."""
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    for name in ("versions.env", "docker-compose.yml", ".github/workflows/ci.yml"):
        shutil.copy(ROOT / name, tmp_path / name)
    monkeypatch.setattr(versions, "ROOT", tmp_path)
    monkeypatch.setattr(versions, "VERSIONS", tmp_path / "versions.env")
    monkeypatch.setattr(pin_qdrant, "FILES", [tmp_path / "docker-compose.yml", tmp_path / ".github/workflows/ci.yml"])
    return tmp_path


def test_pin_writes_one_digest_into_all_three_files(copy):
    digest = "sha256:" + "e7" * 32
    changed = pin_qdrant.rewrite("qdrant/qdrant:v1.20.3-unprivileged", digest)
    assert changed == ["versions.env", "docker-compose.yml", ".github/workflows/ci.yml"]
    assert pin_qdrant.check() == []
    assert versions.load()["QDRANT_DIGEST"] == digest
    assert pin_qdrant.rewrite("qdrant/qdrant:v1.20.3-unprivileged", digest) == []


def test_pin_refuses_the_placeholder_and_junk(copy):
    with pytest.raises(ValueError, match="not a usable digest"):
        pin_qdrant.rewrite("qdrant/qdrant:v1.20.3-unprivileged", pin_qdrant.UNPINNED)
    with pytest.raises(ValueError, match="not a usable digest"):
        pin_qdrant.rewrite("qdrant/qdrant:v1.20.3-unprivileged", "latest")


def test_check_finds_a_file_that_drifted(copy):
    pin_qdrant.rewrite("qdrant/qdrant:v1.20.3-unprivileged", "sha256:" + "e7" * 32)
    path = copy / "docker-compose.yml"
    path.write_text(path.read_text().replace("e7" * 32, "c5" * 32))
    [problem] = pin_qdrant.check()
    assert problem.startswith("docker-compose.yml has")


def test_check_reports_the_unpinned_placeholder(copy):
    current = versions.load()["QDRANT_DIGEST"]
    for path in [copy / "versions.env", *pin_qdrant.FILES]:
        path.write_text(path.read_text().replace(current, pin_qdrant.UNPINNED))
    assert pin_qdrant.check() == ["Qdrant is not pinned yet: run uv run python scripts/pin_qdrant.py"]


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
