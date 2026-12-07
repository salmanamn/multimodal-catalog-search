"""The Terraform stack against the rest of the repo (D39 to D47): the apps run the image the way compose runs it, the
names, ports, keys and paths agree, and the envs take their pins from versions.env. The policies (test_iac_policy.py)
check the planned values; these tests check what a plan can't show (the image's own contract)."""

import re

import pytest
import tfconfig
import versions
import yaml
from qdrant_client import QdrantClient

ROOT = versions.ROOT
APPS = "modules/containerapps"


def compose() -> dict:
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text())


def app(name: str) -> dict:
    return tfconfig.resource(APPS, "azurerm_container_app", name)


def env_of(container: dict) -> dict:
    return {e["name"]: e.get("value") or f"secret:{e['secret_name']}" for e in container.get("env", [])}


def test_the_api_listens_where_the_image_does():
    dockerfile = (ROOT / "Dockerfile").read_text()
    port = int(re.search(r"^EXPOSE (\d+)$", dockerfile, re.M)[1])
    api = app("api")
    assert api["ingress"][0]["target_port"] == port == 8000
    container = api["template"][0]["container"][0]
    for probe in ("startup_probe", "readiness_probe", "liveness_probe"):
        assert container[probe][0]["port"] == port


def test_the_probes_use_the_apis_own_routes():
    source = (ROOT / "src" / "catalog" / "api" / "app.py").read_text()
    container = app("api")["template"][0]["container"][0]
    for probe in ("startup_probe", "readiness_probe", "liveness_probe"):
        path = container[probe][0]["path"]
        assert f'@app.get("{path}"' in source, probe
    assert container["readiness_probe"][0]["path"] == "/readyz"  # ready only with points behind the alias (D21)


def test_the_startup_probe_waits_as_long_as_the_image_healthcheck():
    """M5: checking and loading the model takes more than 120 s in a container; the image allows 300 s (D33)."""
    start_period = int(re.search(r"--start-period=(\d+)s", (ROOT / "Dockerfile").read_text())[1])
    probe = app("api")["template"][0]["container"][0]["startup_probe"][0]
    assert probe["initial_delay"] + probe["interval_seconds"] * probe["failure_count_threshold"] >= start_period
    assert probe["initial_delay"] <= 60 and probe["failure_count_threshold"] <= 240  # azurerm's limits


def test_qdrant_url_names_the_port():
    """Inside the environment an app answers on its ingress port 80; qdrant-client adds 6333 to a URL without a
    port, which nothing answers there (D42)."""
    url = tfconfig.load(APPS)["locals"]["qdrant_url"]
    assert url == "http://${var.names.qdrant}:80"
    assert QdrantClient(
        url="http://ca-catalog-qdrant", api_key="x" * 32, check_compatibility=False
    )._client.rest_uri.endswith(":6333")
    assert QdrantClient(
        url="http://ca-catalog-qdrant:80", api_key="x" * 32, check_compatibility=False
    )._client.rest_uri.endswith(":80")
    for name in ("api",):
        assert env_of(app(name)["template"][0]["container"][0])["QDRANT_URL"] == "${local.qdrant_url}"
    job = tfconfig.resource(APPS, "azurerm_container_app_job", "index")
    assert env_of(job["template"][0]["container"][0])["QDRANT_URL"] == "${local.qdrant_url}"


def test_the_keys_go_where_compose_puts_them():
    """The API reads with the read-only key, the indexer writes with the read-write key, Qdrant holds both (D36)."""
    lab = compose()["services"]
    api = env_of(app("api")["template"][0]["container"][0])
    assert api["QDRANT_API_KEY"] == "secret:qdrant-read-only-api-key"
    assert lab["api"]["environment"]["QDRANT_API_KEY"].startswith("${QDRANT_READ_ONLY_API_KEY")
    job = tfconfig.resource(APPS, "azurerm_container_app_job", "index")
    assert env_of(job["template"][0]["container"][0])["QDRANT_API_KEY"] == "secret:qdrant-api-key"
    assert lab["ingest-index"]["environment"]["QDRANT_API_KEY"].startswith("${QDRANT_API_KEY")
    qdrant = env_of(app("qdrant")["template"][0]["container"][0])
    assert {k: v for k, v in qdrant.items() if k.startswith("QDRANT__SERVICE__")} == {
        "QDRANT__SERVICE__API_KEY": "secret:qdrant-api-key",
        "QDRANT__SERVICE__READ_ONLY_API_KEY": "secret:qdrant-read-only-api-key",
    }
    assert set(lab["qdrant"]["environment"]) >= {"QDRANT__SERVICE__API_KEY", "QDRANT__SERVICE__READ_ONLY_API_KEY"}
    assert qdrant["QDRANT__TELEMETRY_DISABLED"] == lab["qdrant"]["environment"]["QDRANT__TELEMETRY_DISABLED"]
    assert app("api")["secret"] == [
        {
            "name": "qdrant-read-only-api-key",
            "identity": "${var.identities.api.id}",
            "key_vault_secret_id": "${local.vault_secrets}/qdrant-read-only-api-key",
        }
    ]


def test_the_index_job_runs_compose_s_command_after_the_fetch():
    job = tfconfig.resource(APPS, "azurerm_container_app_job", "index")
    [init], [main] = job["template"][0]["init_container"], job["template"][0]["container"]
    assert main["command"] == compose()["services"]["ingest-index"]["command"]
    assert init["command"] == ["python", "scripts/fetch_embeddings.py"]
    assert (ROOT / "scripts" / "fetch_embeddings.py").is_file()
    assert init["image"] == main["image"] == "${var.images.api}"  # the same image, another command (D35)
    mount = "/app/data/embeddings"
    assert init["volume_mounts"][0]["path"] == main["volume_mounts"][0]["path"] == mount
    assert f"embeddings:{mount}:ro" in compose()["services"]["ingest-index"]["volumes"]
    assert job["template"][0]["volume"] == [{"name": "embeddings", "storage_type": "EmptyDir"}]
    assert env_of(init)["AZURE_CLIENT_ID"] == "${var.identities.index.client_id}"
    assert job["manual_trigger_config"] == [{"parallelism": 1, "replica_completion_count": 1}]


@pytest.mark.parametrize(
    ("kind", "name"),
    [("azurerm_container_app", "api"), ("azurerm_container_app", "qdrant"), ("azurerm_container_app_job", "index")],
)
def test_resources_are_a_valid_consumption_size(kind, name):
    """Consumption: CPU in steps of 0.25 up to 4, memory twice the CPU in Gi, counted over every container."""
    template = tfconfig.resource(APPS, kind, name)["template"][0]
    containers = template.get("container", []) + template.get("init_container", [])
    cpu = sum(float(c["cpu"]) for c in containers)
    memory = sum(float(c["memory"].removesuffix("Gi")) for c in containers)
    assert (cpu * 4).is_integer() and 0.25 <= cpu <= 4
    assert memory == 2 * cpu


def test_the_api_has_the_memory_m5_measured():
    """M5: 2.0 of 3 GB used with the model loaded (D33); Container Apps gets 4 Gi."""
    container = app("api")["template"][0]["container"][0]
    assert float(container["memory"].removesuffix("Gi")) >= 3


def test_qdrant_image_and_digest_come_from_versions_env():
    values = versions.load()
    stack = tfconfig.load("modules/stack")["locals"]
    repository = values["QDRANT_IMAGE"].split(":")[0]
    assert stack["images"]["qdrant"] == f"${{local.names.registry}}.azurecr.io/{repository}@${{var.qdrant_digest}}"
    for env in ("envs/local", "envs/azure"):
        module = tfconfig.load(env)["module"]["stack"]
        pattern = re.search(r'regex\("(.+?)", local\.versions\)', module["qdrant_digest"])[1]
        [digest] = re.findall(pattern.replace("\\\\", "\\"), (ROOT / "versions.env").read_text())
        assert digest == values["QDRANT_DIGEST"]


def test_diagnostics_go_to_the_platform_workspace_by_name():
    for env in ("envs/local", "envs/azure"):
        module = tfconfig.load(env)["module"]["stack"]
        assert module["log_analytics_workspace_id"].endswith(
            "/resourceGroups/rg-slz-platform/providers/Microsoft.OperationalInsights/workspaces/log-slz-platform"
        )
    azure = (ROOT / "infra" / "envs" / "azure" / "main.tf").read_text()
    assert "azurerm_log_analytics_workspace" not in azure  # a data source would list its shared keys


def test_operator_ranges_are_ipv4_and_never_a_slash_31():
    """The registry, vault and storage firewalls take IPv4 only; storage refuses /31 (D41, PR #6's review)."""
    condition = tfconfig.load("modules/stack")["variable"]["operator_ip_ranges"]["validation"][0]["condition"]
    pattern = re.search(r'regex\("(.+?)", range\)', condition)[1].replace("\\\\", "\\")
    for good in ("203.0.113.10/32", "203.0.113.0/24", "203.0.113.8/29", "203.0.113.8/30"):
        assert re.fullmatch(pattern, good), good
    for bad in ("203.0.113.10/31", "203.0.113.0/23", "2001:db8::/64", "2001:db8::1/128", "203.0.113.10"):
        assert not re.fullmatch(pattern, bad), bad
    storage = (ROOT / "infra" / "modules" / "storage" / "main.tf").read_text()
    assert 'trimsuffix(range, "/32")' in storage


def test_the_azure_env_has_no_backend_and_no_state():
    """D1: validated and scanned, never planned or applied."""
    providers = (ROOT / "infra" / "envs" / "azure" / "providers.tf").read_text()
    assert 'backend "' not in providers
    assert not (ROOT / "infra" / "envs" / "azure" / "backend.hcl").exists()
    assert "skip_import_check_on_create_and_allow_overwriting_existing_resources =" not in providers


def test_the_local_env_points_at_floci():
    providers = (ROOT / "infra" / "envs" / "local" / "providers.tf").read_text()
    assert 'metadata_host = "localhost:4577"' in providers
    assert 'environment   = "stack"' in providers
