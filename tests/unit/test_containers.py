"""The files that define the containers (D32 to D38), checked as text: the Dockerfile, .dockerignore, compose, the
gateway's image and policies, the CI job. scripts/container_check.py checks the same things on running containers
(laptop and CI); these tests make each property a unit test, so tests_must_fail.py can break it on purpose."""

import re
import subprocess

import pytest
import versions
import yaml

ROOT = versions.ROOT
GATEWAY = ROOT / "gateway"
HARDENED = {"api", "gateway", "ingest-embed", "ingest-index"}


def compose() -> dict:
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text())


def services() -> dict:
    return compose()["services"]


def dockerfile() -> str:
    return (ROOT / "Dockerfile").read_text()


def stages(text: str) -> dict[str, str]:
    """Stage name -> its instructions (FROM line included, comment lines left out)."""
    code = "\n".join(line for line in text.splitlines() if not line.startswith("#"))
    parts = re.split(r"(?m)^(?=FROM )", code)
    found = {}
    for part in parts:
        match = re.match(r"FROM \S+ AS (\S+)", part)
        if match:
            found[match.group(1)] = part
    return found


def template() -> str:
    return (GATEWAY / "templates" / "gateway.conf.template").read_text()


# --- The image (D32) -------------------------------------------------------------------------------------------------


def test_every_stage_starts_from_the_pinned_python():
    text = dockerfile()
    assert f"ARG PYTHON_REF={versions.image_ref('PYTHON')}\n" in text
    froms = re.findall(r"(?m)^FROM (\S+)", text)
    assert froms and all(ref in ("${PYTHON_REF}", "base", "builder-base") for ref in froms)
    assert set(stages(text)) == {"builder-base", "builder-ci", "builder", "base", "api-ci", "api"}


def test_the_runtime_runs_as_a_numeric_non_root_user():
    base = stages(dockerfile())["base"]
    assert base.rstrip().endswith("USER 10001:10001")  # the last instruction: the targets inherit it
    assert "useradd --uid 10001 --gid 10001 --no-create-home" in base
    for target in ("api", "api-ci"):
        assert "USER" not in stages(dockerfile())[target]  # no target switches back


def test_the_runtime_has_no_package_installer():
    base = stages(dockerfile())["base"]
    assert "python -m pip uninstall --yes --quiet pip" in base
    assert "ensurepip" in base
    for target in ("base", "api", "api-ci"):
        assert "uv sync" not in stages(dockerfile())[target] and "pip install" not in stages(dockerfile())[target]


def test_the_runtime_stays_offline_and_writes_only_to_tmp():
    base = stages(dockerfile())["base"]
    for setting in (
        "HF_HUB_OFFLINE=1",
        "TRANSFORMERS_OFFLINE=1",
        "HOME=/tmp",
        "HF_HOME=/tmp/hf",
        "TORCH_HOME=/tmp/torch",
    ):
        assert setting in base


def test_the_model_comes_from_its_named_context_and_is_checked_while_building():
    api = stages(dockerfile())["api"]
    assert "COPY --from=model . /app/${MODEL_PATH}/" in api
    assert 'RUN ["python", "scripts/fetch_model.py", "--offline"]' in api
    assert api.index("COPY --from=model") < api.index("COPY src/ src/")  # the 1.5 GB layer before the code
    assert "ENCODER=fake" in stages(dockerfile())["api-ci"] and "ENCODER" not in api


def test_both_targets_get_the_same_files():
    copies = {t: re.findall(r"(?m)^COPY (?!--from)(.+)$", stages(dockerfile())[t]) for t in ("api", "api-ci")}
    assert copies["api"] == copies["api-ci"]
    assert "--group embed" in stages(dockerfile())["builder"] and "embed" not in stages(dockerfile())["builder-ci"]


def test_the_build_context_is_an_allowlist():
    lines = [line for line in (ROOT / ".dockerignore").read_text().splitlines() if line and not line.startswith("#")]
    assert lines[0] == "*"
    allowed = {line[1:].rstrip("/") for line in lines if line.startswith("!")}
    assert allowed == {"pyproject.toml", "uv.lock", "versions.env", "src", "scripts", "models", "dataset"}


def test_the_api_listens_without_a_server_header_and_has_a_healthcheck():
    base = stages(dockerfile())["base"]
    assert '"--no-server-header"' in base and '"catalog.api.app:create_app_from_env"' in base
    assert "HEALTHCHECK" in base and "/healthz" in base


# --- Compose: hardening and topology (D33, D35, D36, D38) ---------------------------------------------------------


@pytest.mark.parametrize("name", sorted(HARDENED))
def test_every_service_of_ours_is_hardened(name):
    service = services()[name]
    assert service["read_only"] is True
    assert service["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in service["security_opt"]
    assert any(t.startswith("/tmp:") for t in service["tmpfs"])
    assert service["mem_limit"] and service["pids_limit"] > 0
    assert "user" not in service  # the image's own non-root user


def test_qdrant_drops_capabilities_too():
    qdrant = services()["qdrant"]
    assert qdrant["cap_drop"] == ["ALL"] and "no-new-privileges:true" in qdrant["security_opt"]


def test_only_the_gateway_is_published_and_the_backend_is_internal():
    found = services()
    assert "ports" not in found["api"]
    assert found["gateway"]["ports"] == ["127.0.0.1:8080:8080"]
    assert compose()["networks"]["backend"] == {"internal": True}
    assert found["api"]["networks"] == ["backend"]
    assert sorted(found["gateway"]["networks"]) == ["backend", "edge"]
    assert sorted(found["qdrant"]["networks"]) == ["backend", "lab"]
    assert found["ingest-index"]["networks"] == ["backend"]


def test_the_api_reads_qdrant_with_the_read_only_key():
    found = services()
    assert found["api"]["environment"]["QDRANT_API_KEY"].startswith("${QDRANT_READ_ONLY_API_KEY:?")
    assert found["ingest-index"]["environment"]["QDRANT_API_KEY"].startswith("${QDRANT_API_KEY:?")
    assert "environment" not in found["ingest-embed"]  # no key at all: it never talks to Qdrant


def test_the_ingest_steps_are_split_and_the_embedder_has_no_network():
    found = services()
    embed, index = found["ingest-embed"], found["ingest-index"]
    assert embed["network_mode"] == "none" and "networks" not in embed
    assert embed["command"] == ["python", "scripts/embed_catalog.py"]
    assert index["command"] == ["python", "scripts/index_catalog.py"]
    assert "./data/abo/images/small:/app/data/abo/images/small:ro" in embed["volumes"]
    assert "embeddings:/app/data/embeddings" in embed["volumes"]
    assert index["volumes"] == ["embeddings:/app/data/embeddings:ro"]  # no pictures, the file read-only
    assert embed["profiles"] == index["profiles"] == ["ingest"]


def test_the_api_and_the_job_run_one_image_that_is_never_pulled():
    found = services()
    for name in ("api", "ingest-embed", "ingest-index"):
        assert found[name]["image"] == "${API_IMAGE:-catalog-api:local}"
        assert found[name]["pull_policy"] == "never"
    assert versions.load()["API_IMAGE_NAME"] == "catalog-api"


# --- The gateway stand-in (D37) ------------------------------------------------------------------------------------


def test_the_gateway_image_is_pinned_and_runs_unprivileged():
    text = (GATEWAY / "Dockerfile").read_text()
    assert f"FROM {versions.image_ref('NGINX')}\n" in text
    assert versions.load()["NGINX_IMAGE"].startswith("nginxinc/nginx-unprivileged:")
    assert text.rstrip().endswith("USER 101")
    assert "NGINX_ENVSUBST_FILTER=^GATEWAY_KEY_" in text and "NGINX_ENVSUBST_OUTPUT_DIR=/tmp/conf.d" in text


def test_nginx_writes_only_under_tmp_and_hides_its_version():
    conf = (GATEWAY / "nginx.conf").read_text()
    assert "server_tokens off;" in conf
    assert "include /tmp/conf.d/*.conf;" in conf
    paths = re.findall(r"(?m)^\s*(?:pid|\w+_temp_path)\s+(\S+);", conf)
    assert len(paths) == 6 and all(p.startswith("/tmp/") for p in paths)


def test_the_gateway_routes_exactly_three_operations():
    operations = re.search(r'map "\$request_method \$uri" \$operation \{(.*?)\n\}', template(), re.S).group(1)
    entries = re.findall(r'^\s*"([^"]+)"\s+"([^"]+)";', operations, re.M)
    assert entries == [
        ("POST /v1/search/text", "search-text"),
        ("POST /v1/search/image", "search-image"),
        ("~^GET /v1/items/[A-Za-z0-9]{1,20}/similar$", "similar"),
    ]
    assert 'if ($operation = "") {\n            return 404;' in template()


def test_the_gateway_needs_one_of_two_keys_and_never_forwards_it():
    text = template()
    keys = re.search(r"map \$http_ocp_apim_subscription_key \$subscription \{(.*?)\n\}", text, re.S).group(1)
    # anchored, case-sensitive regular expressions: nginx compares a map's plain strings ignoring case
    assert re.findall(r'"~\^(\$\{\w+\})\$"', keys) == ["${GATEWAY_KEY_PRIMARY}", "${GATEWAY_KEY_SECONDARY}"]
    assert 'default "";' in keys
    assert 'if ($http_ocp_apim_subscription_key = "") {\n            return 401' in text
    assert 'if ($subscription = "") {\n            return 401' in text
    assert 'proxy_set_header Ocp-Apim-Subscription-Key "";' in text
    location = text[text.index("location / {") :]
    assert location.index('if ($subscription = "")') < location.index("proxy_pass")


def test_the_gateway_limits_rate_and_body():
    text = template()
    assert "limit_req_zone $subscription zone=per_subscription:1m rate=20r/s;" in text
    assert "limit_req zone=per_subscription burst=40 nodelay;" in text
    assert "limit_req_status 429;" in text
    assert "client_max_body_size 2112k;" in text  # 2 MB + 64 KB = the API's upload limit (D19)
    assert "add_header Retry-After 1 always;" in text


def test_the_gateway_answers_its_own_errors_as_apim_shaped_json():
    text = template()
    for status in (400, 404, 413, 429, 503, 504):
        assert re.search(rf"return {status} '\{{\"statusCode\":{status},\"message\":\"[^\"]+\"\}}';", text), status
    assert "proxy_intercept_errors" not in text  # the API's own errors pass through


def test_the_gateway_logs_no_key_and_no_query_string():
    log_format = re.search(r"log_format gateway (.*?);", template(), re.S).group(1)
    assert "$request_uri" not in log_format and "$args" not in log_format and "$http_" not in log_format
    assert "$request_id" in log_format


def run_check(env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["sh", str(GATEWAY / "05-check-keys.sh")],
        env={"PATH": "/usr/bin:/bin", "NGINX_ENVSUBST_OUTPUT_DIR": env.pop("OUT"), **env},
        capture_output=True,
        text=True,
        check=False,
    )


GOOD = {"GATEWAY_KEY_PRIMARY": "a" * 64, "GATEWAY_KEY_SECONDARY": "b" * 64}


def test_the_key_check_accepts_two_good_keys(tmp_path):
    result = run_check({**GOOD, "OUT": str(tmp_path / "conf.d")})
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "conf.d").is_dir()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"GATEWAY_KEY_SECONDARY": ""}, "GATEWAY_KEY_SECONDARY is missing or shorter than 32"),
        ({"GATEWAY_KEY_PRIMARY": "a" * 31}, "GATEWAY_KEY_PRIMARY is missing or shorter than 32"),
        ({"GATEWAY_KEY_PRIMARY": "a" * 101}, "GATEWAY_KEY_PRIMARY is longer than 100"),
        ({"GATEWAY_KEY_PRIMARY": "a" * 40 + '";'}, "may hold only letters"),
        ({"GATEWAY_KEY_SECONDARY": "a" * 64}, "must differ"),
    ],
)
def test_the_key_check_refuses_weak_keys(tmp_path, change, message):
    result = run_check({**GOOD, **change, "OUT": str(tmp_path / "conf.d")})
    assert result.returncode == 1
    assert message in result.stderr
    assert not (tmp_path / "conf.d").exists()


def test_the_key_check_runs_first():
    """The image's entrypoint runs /docker-entrypoint.d/ in `sort -V` order; the template is rendered by 20-…"""
    text = (GATEWAY / "Dockerfile").read_text()
    assert "COPY --chmod=0755 05-check-keys.sh /docker-entrypoint.d/05-check-keys.sh" in text


# --- CI (D38) -------------------------------------------------------------------------------------------------------


def test_ci_runs_the_lab_with_the_ci_image():
    job = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())["jobs"]["containers"]
    runs = [step.get("run", "") for step in job["steps"]]
    assert job["env"]["API_IMAGE"] == "catalog-api:ci"
    assert 'docker build --target api-ci --tag "$API_IMAGE" .' in runs
    order = [
        next(i for i, r in enumerate(runs) if r.startswith(prefix))
        for prefix in (
            "docker build",
            "docker compose up",
            "uv run --no-sync python scripts/seed_fake.py",
            "uv run --no-sync python scripts/container_check.py",
            "uv run --no-sync pytest -m gateway",
            "./scripts/install-trivy.sh",
            "uv run --no-sync python scripts/scan_images.py",
        )
    ]
    assert order == sorted(order)
    for name in ("QDRANT_API_KEY", "QDRANT_READ_ONLY_API_KEY", "GATEWAY_KEY_PRIMARY", "GATEWAY_KEY_SECONDARY"):
        value = job["env"][name]
        assert len(value) >= 32 and re.fullmatch(r"[A-Za-z0-9_-]+", value), name
    assert job["env"]["GATEWAY_KEY_PRIMARY"] != job["env"]["GATEWAY_KEY_SECONDARY"]


def test_trivy_is_pinned_by_version_and_checksum():
    values = versions.load()
    assert re.fullmatch(r"\d+\.\d+\.\d+", values["TRIVY_VERSION"])
    assert re.fullmatch(r"[0-9a-f]{64}", values["TRIVY_SHA256"])
    path = ROOT / "scripts" / "install-trivy.sh"
    assert path.stat().st_mode & 0o111, "chmod +x scripts/install-trivy.sh (CI runs it directly)"
    script = path.read_text()
    assert 'echo "$TRIVY_SHA256  $work/$tarball" | sha256sum --check --quiet' in script
    assert script.index("sha256sum --check") < script.index("tar -xzf")
