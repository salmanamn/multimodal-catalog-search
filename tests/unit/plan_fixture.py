"""A small stand-in for `terraform show -json` of envs/local (D47): every resource the stack plans, with the planned
values the policies read, in Terraform's shape (blocks as lists of objects; values known only after apply left out,
as Terraform leaves them out of `after`). The unit tests run infra/policy on it with regopy; the laptop and CI run
the same policies and the same mutations (scripts/iac_must_fail.py) on the real plan.
"""

import copy
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUB = "00000000-0000-0000-0000-000000000001"
SUFFIX = hashlib.sha1(f"{SUB}/local".encode(), usedforsecurity=False).hexdigest()[:6]
RG = f"/subscriptions/{SUB}/resourceGroups/rg-catalog-local"
REGISTRY = f"acrcatalog{SUFFIX}"
VAULT = f"kv-catalog-{SUFFIX}"
STORAGE = f"stcatalog{SUFFIX}"
WORKSPACE = (
    f"/subscriptions/{SUB}/resourceGroups/rg-slz-platform/providers/Microsoft.OperationalInsights/workspaces/"
    "log-slz-platform"
)
DIGEST = "sha256:" + "ab" * 32
APIM_PREFIX = "10.62.0.32/27"


def _policy(name: str) -> str:
    return (ROOT / "infra" / "modules" / "apim" / "policies" / name).read_text(encoding="utf-8")


def _rc(module: str, type_: str, name: str, after: dict, key: str | None = None) -> dict:
    module_address = "module.stack" + (f".module.{module}" if module else "")
    address = f"{module_address}.{type_}.{name}" + (f'["{key}"]' if key else "")
    rc = {"address": address, "module_address": module_address, "mode": "managed", "type": type_, "name": name}
    if key:
        rc["index"] = key
    rc["change"] = {"actions": ["create"], "before": None, "after": after}
    return rc


def _diag(module: str, name: str) -> dict:
    return _rc(
        module,
        "azurerm_monitor_diagnostic_setting",
        name,
        {
            "name": "diag-to-law",
            "log_analytics_workspace_id": WORKSPACE,
            "enabled_log": [{"category_group": "allLogs"}],
        },
    )


def _endpoint(module: str, subresource: str) -> dict:
    after = {"name": f"pe-{module}-{subresource}", "private_service_connection": [{"subresource_names": [subresource]}]}
    return _rc(f"{module}.module.endpoint", "azurerm_private_endpoint", "this", after)


def _probe(path: str, port: int) -> list[dict]:
    return [{"transport": "HTTP", "port": port, "path": path}]


def _env(name: str, value: str | None = None, secret: str | None = None) -> dict:
    return {"name": name, "value": value, "secret_name": secret}


def _secret(name: str) -> dict:
    return {"name": name, "key_vault_secret_id": f"https://{VAULT}.vault.azure.net/secrets/{name}", "value": None}


def _registry() -> list[dict]:
    return [{"server": f"{REGISTRY}.azurecr.io", "username": None, "password_secret_name": None}]


def _workloads() -> list[dict]:
    api_image = f"{REGISTRY}.azurecr.io/catalog-api@{DIGEST}"
    qdrant = {
        "name": "ca-catalog-qdrant",
        "revision_mode": "Single",
        "identity": [{"type": "UserAssigned"}],
        "registry": _registry(),
        "secret": [_secret("qdrant-api-key"), _secret("qdrant-read-only-api-key")],
        "ingress": [
            {
                "external_enabled": False,
                "target_port": 6333,
                "transport": "http",
                "allow_insecure_connections": True,
                "ip_security_restriction": [],
            }
        ],
        "template": [
            {
                "min_replicas": 1,
                "max_replicas": 1,
                "container": [
                    {
                        "name": "qdrant",
                        "image": f"{REGISTRY}.azurecr.io/qdrant/qdrant@{DIGEST}",
                        "cpu": 0.5,
                        "memory": "1Gi",
                        "env": [
                            _env("QDRANT__SERVICE__API_KEY", secret="qdrant-api-key"),
                            _env("QDRANT__SERVICE__READ_ONLY_API_KEY", secret="qdrant-read-only-api-key"),
                            _env("QDRANT__TELEMETRY_DISABLED", "true"),
                        ],
                        "readiness_probe": _probe("/readyz", 6333),
                        "liveness_probe": _probe("/livez", 6333),
                    }
                ],
                "init_container": [],
                "volume": [{"name": "storage", "storage_type": "EmptyDir"}],
            }
        ],
    }
    api = {
        "name": "ca-catalog-api",
        "revision_mode": "Single",
        "identity": [{"type": "UserAssigned"}],
        "registry": _registry(),
        "secret": [_secret("qdrant-read-only-api-key")],
        "ingress": [
            {
                "external_enabled": True,
                "target_port": 8000,
                "transport": "http",
                "allow_insecure_connections": False,
                "ip_security_restriction": [
                    {"name": "apim-only", "action": "Allow", "ip_address_range": APIM_PREFIX, "description": "APIM"}
                ],
            }
        ],
        "template": [
            {
                "min_replicas": 1,
                "max_replicas": 3,
                "container": [
                    {
                        "name": "api",
                        "image": api_image,
                        "cpu": 2,
                        "memory": "4Gi",
                        "env": [
                            _env("QDRANT_URL", "http://ca-catalog-qdrant:80"),
                            _env("QDRANT_API_KEY", secret="qdrant-read-only-api-key"),
                            _env("ENCODER_THREADS", "2"),
                        ],
                        "startup_probe": _probe("/healthz", 8000),
                        "readiness_probe": _probe("/readyz", 8000),
                        "liveness_probe": _probe("/healthz", 8000),
                    }
                ],
                "init_container": [],
            }
        ],
    }
    job = {
        "name": "caj-catalog-index",
        "identity": [{"type": "UserAssigned"}],
        "registry": _registry(),
        "secret": [_secret("qdrant-api-key")],
        "manual_trigger_config": [{"parallelism": 1, "replica_completion_count": 1}],
        "template": [
            {
                "init_container": [
                    {
                        "name": "fetch-embeddings",
                        "image": api_image,
                        "command": ["python", "scripts/fetch_embeddings.py"],
                        "env": [_env("EMBEDDINGS_URL", f"https://{STORAGE}.blob.core.windows.net/embeddings")],
                    }
                ],
                "container": [
                    {
                        "name": "index",
                        "image": api_image,
                        "command": ["python", "scripts/index_catalog.py"],
                        "env": [
                            _env("QDRANT_URL", "http://ca-catalog-qdrant:80"),
                            _env("QDRANT_API_KEY", secret="qdrant-api-key"),
                        ],
                    }
                ],
                "volume": [{"name": "embeddings", "storage_type": "EmptyDir"}],
            }
        ],
    }
    return [
        _rc("containerapps", "azurerm_container_app", "qdrant", qdrant),
        _rc("containerapps", "azurerm_container_app", "api", api),
        _rc("containerapps", "azurerm_container_app_job", "index", job),
    ]


def _roles() -> list[dict]:
    registry = f"{RG}/providers/Microsoft.ContainerRegistry/registries/{REGISTRY}"
    vault = f"{RG}/providers/Microsoft.KeyVault/vaults/{VAULT}"
    container = f"{RG}/providers/Microsoft.Storage/storageAccounts/{STORAGE}/blobServices/default/containers/embeddings"
    workload = {
        "api-acrpull": ("AcrPull", registry),
        "api-read-only-key": ("Key Vault Secrets User", f"{vault}/secrets/qdrant-read-only-api-key"),
        "qdrant-acrpull": ("AcrPull", registry),
        "qdrant-key": ("Key Vault Secrets User", f"{vault}/secrets/qdrant-api-key"),
        "qdrant-read-only-key": ("Key Vault Secrets User", f"{vault}/secrets/qdrant-read-only-api-key"),
        "index-acrpull": ("AcrPull", registry),
        "index-key": ("Key Vault Secrets User", f"{vault}/secrets/qdrant-api-key"),
        "index-embeddings-read": ("Storage Blob Data Reader", container),
    }
    operator = {
        "operator-acrpush": ("AcrPush", registry),
        "operator-secrets": ("Key Vault Secrets Officer", vault),
        "operator-embeddings-file": ("Storage Blob Data Contributor", container),
    }
    rcs = []
    for key, (role, scope) in workload.items():
        after = {"role_definition_name": role, "scope": scope, "principal_type": "ServicePrincipal"}
        rcs.append(_rc("", "azurerm_role_assignment", "workload", after, key))
    for key, (role, scope) in operator.items():
        after = {
            "role_definition_name": role,
            "scope": scope,
            "principal_type": "User",
            "principal_id": "00000000-0000-0000-0000-00000000000a",
        }
        rcs.append(_rc("", "azurerm_role_assignment", "operator", after, key))
    return rcs


def _network() -> list[dict]:
    def subnet(name: str, prefix: str, delegation: str | None) -> dict:
        after = {"name": name, "address_prefixes": [prefix], "delegation": []}
        if delegation:
            after["delegation"] = [{"name": "d", "service_delegation": [{"name": delegation}]}]
        return _rc("network", "azurerm_subnet", name.removeprefix("snet-"), after)

    deny = {"name": "deny-all-inbound", "direction": "Inbound", "access": "Deny", "source_address_prefix": "*"}
    allow = {"name": "allow-container-apps", "direction": "Inbound", "access": "Allow", "source_address_prefix": "x"}
    rcs = [
        _rc(
            "network",
            "azurerm_virtual_network",
            "this",
            {"name": "vnet-catalog-local", "address_space": ["10.62.0.0/24"]},
        ),
        subnet("snet-aca", "10.62.0.0/27", "Microsoft.App/environments"),
        subnet("snet-apim", APIM_PREFIX, "Microsoft.Web/serverFarms"),
        subnet("snet-pe", "10.62.0.64/27", None),
        _rc(
            "network",
            "azurerm_network_security_group",
            "aca",
            {"name": "nsg-vnet-catalog-local-aca", "security_rule": []},
        ),
        _rc(
            "network",
            "azurerm_network_security_group",
            "apim",
            {"name": "nsg-vnet-catalog-local-apim", "security_rule": []},
        ),
        _rc(
            "network",
            "azurerm_network_security_group",
            "pe",
            {"name": "nsg-vnet-catalog-local-pe", "security_rule": [allow, deny]},
        ),
    ]
    for key in ("aca", "apim", "pe"):
        rcs.append(_rc("network", "azurerm_subnet_network_security_group_association", "this", {}, key))
    for key, zone in {
        "registry": "privatelink.azurecr.io",
        "vault": "privatelink.vaultcore.azure.net",
        "blob": "privatelink.blob.core.windows.net",
    }.items():
        rcs.append(_rc("network", "azurerm_private_dns_zone", "this", {"name": zone}, key))
        rcs.append(
            _rc("network", "azurerm_private_dns_zone_virtual_network_link", "this", {"name": f"link-{key}"}, key)
        )
    return rcs


def _data_services() -> list[dict]:
    registry = {
        "name": REGISTRY,
        "sku": "Premium",
        "admin_enabled": False,
        "anonymous_pull_enabled": False,
        "network_rule_set": [
            {"default_action": "Deny", "ip_rule": [{"action": "Allow", "ip_range": "203.0.113.10/32"}]}
        ],
    }
    vault = {
        "name": VAULT,
        "rbac_authorization_enabled": True,
        "purge_protection_enabled": True,
        "network_acls": [{"default_action": "Deny", "bypass": "None", "ip_rules": ["203.0.113.10/32"]}],
    }
    storage = {
        "name": STORAGE,
        "shared_access_key_enabled": False,
        "allow_nested_items_to_be_public": False,
        "min_tls_version": "TLS1_2",
        "network_rules": [{"default_action": "Deny", "bypass": ["None"], "ip_rules": ["203.0.113.10"]}],
    }
    return [
        _rc("registry", "azurerm_container_registry", "this", registry),
        _endpoint("registry", "registry"),
        _diag("registry", "registry"),
        _rc("keyvault", "azurerm_key_vault", "this", vault),
        _endpoint("keyvault", "vault"),
        _diag("keyvault", "vault"),
        _rc("storage", "azurerm_storage_account", "this", storage),
        _rc(
            "storage",
            "azurerm_storage_container",
            "embeddings",
            {"name": "embeddings", "container_access_type": "private"},
        ),
        _endpoint("storage", "blob"),
        _diag("storage", "blob"),
    ]


def _container_apps() -> list[dict]:
    environment = {
        "name": "cae-catalog-local",
        "internal_load_balancer_enabled": True,
        "mutual_tls_enabled": True,
        "logs_destination": "azure-monitor",
        "log_analytics_workspace_id": None,
        "workload_profile": [{"name": "Consumption", "workload_profile_type": "Consumption"}],
    }
    return [
        _rc("containerapps", "azurerm_container_app_environment", "this", environment),
        _diag("containerapps", "environment"),
        _rc("containerapps", "azurerm_private_dns_zone", "environment", {}),
        _rc("containerapps", "azurerm_private_dns_a_record", "apps", {"name": "*", "ttl": 300}),
        _rc(
            "containerapps",
            "azurerm_private_dns_zone_virtual_network_link",
            "environment",
            {"name": "link-environment"},
        ),
        *_workloads(),
    ]


def _apim() -> list[dict]:
    def operation(name: str, method: str, template: str) -> dict:
        after = {"operation_id": name.replace("_", "-"), "method": method, "url_template": template}
        return _rc("apim", "azurerm_api_management_api_operation", name, after)

    api = {
        "name": "catalog-search",
        "path": "v1",
        "protocols": ["https"],
        "subscription_required": True,
        "subscription_key_parameter_names": [{"header": "Ocp-Apim-Subscription-Key", "query": "subscription-key"}],
    }
    return [
        _rc(
            "apim",
            "azurerm_api_management",
            "this",
            {"name": f"apim-catalog-{SUFFIX}", "sku_name": "StandardV2_1", "virtual_network_type": "External"},
        ),
        _rc("apim", "azurerm_api_management_policy", "global", {"xml_content": _policy("global.xml")}),
        _rc("apim", "azurerm_api_management_api", "search", api),
        _rc("apim", "azurerm_api_management_api_policy", "search", {"xml_content": _policy("api.xml")}),
        operation("search_text", "POST", "/search/text"),
        operation("search_image", "POST", "/search/image"),
        operation("similar", "GET", "/items/{item_id}/similar"),
        _rc("apim", "azurerm_api_management_api_operation_policy", "similar", {"xml_content": _policy("similar.xml")}),
        _rc("apim", "azurerm_api_management_product", "catalog", {"product_id": "catalog", "approval_required": True}),
        _rc("apim", "azurerm_api_management_product_api", "catalog", {"product_id": "catalog"}),
        _rc("apim", "azurerm_api_management_subscription", "lab", {"display_name": "lab", "allow_tracing": False}),
        _diag("apim", "apim"),
    ]


def plan() -> dict:
    """A fresh copy of the good plan: 61 resources, every policy satisfied."""
    stack = [
        _rc("", "azurerm_resource_group", "this", {"name": "rg-catalog-local"}),
        *[
            _rc("", "azurerm_user_assigned_identity", "this", {"name": f"id-catalog-{k}"}, k)
            for k in ("api", "index", "qdrant")
        ],
        *_roles(),
    ]
    changes = stack + _network() + _data_services() + _container_apps() + _apim()
    return copy.deepcopy({"format_version": "1.2", "resource_changes": changes})


if __name__ == "__main__":
    # scripts/iac.sh static: the stand-in plan as JSON, for Conftest and iac_must_fail.py without Terraform
    import json
    import sys

    json.dump(plan(), sys.stdout, indent=1)
