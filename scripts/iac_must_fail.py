"""IaC must fail (D47): break one rule at a time in the planned stack and require the Conftest gate to deny it, with
the message that rule gives. The IaC twin of tests_must_fail.py: a mutation the policies let through means a missing
or weakened rule; a mutation whose target isn't in the plan is STALE (the stack changed: update the target, never
delete the mutation).

uv run python scripts/iac_must_fail.py infra/envs/local/plan.json   (after scripts/iac.sh gate wrote the plan)

The unit tests apply the same MUTATIONS to tests/unit/plan_fixture.py's plan and evaluate the policies with regopy,
so a rule and its mutation are checked without Terraform too.
"""

import argparse
import copy
import json
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / "infra" / "policy"
STAND_IN_DIGEST = "sha256:" + "cd" * 32


@dataclass(frozen=True)
class Mutation:
    """`op` is set (the value at `path` in the resource's planned values), remove (the resource), or add (a new
    resource of `target` type, named `path[0]`, with `value` as its planned values, in the module of `module`)."""

    name: str
    target: str  # the end of a resource address (set, remove) or a resource type (add)
    expect: str  # a piece of the deny message
    op: str = "set"
    path: tuple = ()
    value: object = None
    module: str = "module.stack"
    also: tuple = field(default=())  # further (path, value) pairs on the same resource


def _xml_without(piece: str):
    return ("__xml_without__", piece)


MUTATIONS = [
    # Container Apps (D42, D44, D45)
    Mutation(
        "environment-public",
        "azurerm_container_app_environment.this",
        "must be internal",
        path=("internal_load_balancer_enabled",),
        value=False,
    ),
    Mutation(
        "environment-workspace-key",
        "azurerm_container_app_environment.this",
        "azure-monitor",
        path=("logs_destination",),
        value="log-analytics",
    ),
    Mutation(
        "environment-no-mtls",
        "azurerm_container_app_environment.this",
        "mTLS",
        path=("mutual_tls_enabled",),
        value=False,
    ),
    Mutation(
        "azure-files-with-a-key",
        "azurerm_container_app_environment_storage",
        "no Azure Files",
        op="add",
        path=("files",),
        value={"name": "files", "access_key": "stand-in", "access_mode": "ReadWrite"},
        module="module.stack.module.containerapps",
    ),
    Mutation(
        "api-image-by-tag",
        "azurerm_container_app.api",
        "by digest",
        path=("template", 0, "container", 0, "image"),
        value="acrcatalog000000.azurecr.io/catalog-api:0.6.0",
    ),
    Mutation(
        "qdrant-from-docker-hub",
        "azurerm_container_app.qdrant",
        "by digest",
        path=("template", 0, "container", 0, "image"),
        value=f"docker.io/qdrant/qdrant@{STAND_IN_DIGEST}",
    ),
    Mutation(
        "init-container-unpinned",
        "azurerm_container_app_job.index",
        "by digest",
        path=("template", 0, "init_container", 0, "image"),
        value="acrcatalog000000.azurecr.io/catalog-api:latest",
    ),
    Mutation(
        "image-from-another-registry",
        "azurerm_container_app.api",
        "no identity for",
        path=("template", 0, "container", 0, "image"),
        value=f"acrsomeoneelse.azurecr.io/catalog-api@{STAND_IN_DIGEST}",
    ),
    Mutation(
        "system-identity",
        "azurerm_container_app.api",
        "user-assigned identity only",
        path=("identity", 0, "type"),
        value="SystemAssigned",
    ),
    Mutation(
        "registry-password",
        "azurerm_container_app_job.index",
        "never a password_secret_name",
        path=("registry", 0, "password_secret_name"),
        value="registry-password",
    ),
    Mutation(
        "secret-in-configuration",
        "azurerm_container_app.api",
        "has a value in the configuration",
        path=("secret", {"name": "qdrant-read-only-api-key"}, "value"),
        value="stand-in-secret-value",
    ),
    Mutation(
        "secret-from-another-vault",
        "azurerm_container_app.qdrant",
        "reference to the stack's vault",
        path=("secret", {"name": "qdrant-api-key"}, "key_vault_secret_id"),
        value="https://someone-elses-vault.vault.azure.net/secrets/qdrant-api-key",
    ),
    Mutation(
        "key-in-plain-env",
        "azurerm_container_app.api",
        "in plain text",
        path=("template", 0, "container", 0, "env", {"name": "QDRANT_API_KEY"}, "value"),
        value="x" * 40,
    ),
    Mutation(
        "api-open-to-the-vnet",
        "azurerm_container_app.api",
        "allows APIM's subnet",
        path=("ingress", 0, "ip_security_restriction", {"name": "apim-only"}, "ip_address_range"),
        value="10.62.0.0/24",
    ),
    Mutation(
        "api-without-restriction",
        "azurerm_container_app.api",
        "allows APIM's subnet",
        path=("ingress", 0, "ip_security_restriction"),
        value=[],
    ),
    Mutation(
        "api-over-http",
        "azurerm_container_app.api",
        "HTTPS only",
        path=("ingress", 0, "allow_insecure_connections"),
        value=True,
    ),
    Mutation(
        "qdrant-on-the-vnet",
        "azurerm_container_app.qdrant",
        "inside the environment only",
        path=("ingress", 0, "external_enabled"),
        value=True,
    ),
    Mutation(
        "qdrant-two-replicas",
        "azurerm_container_app.qdrant",
        "exactly one replica",
        path=("template", 0, "max_replicas"),
        value=2,
    ),
    Mutation(
        "api-scales-to-zero",
        "azurerm_container_app.api",
        "at least one replica",
        path=("template", 0, "min_replicas"),
        value=0,
    ),
    # Registry, vault, storage (D41, D43, D44)
    Mutation(
        "registry-admin-user", "azurerm_container_registry.this", "no admin user", path=("admin_enabled",), value=True
    ),
    Mutation(
        "registry-open",
        "azurerm_container_registry.this",
        "wider than an operator",
        path=("network_rule_set", 0, "ip_rule", 0, "ip_range"),
        value="0.0.0.0/0",
    ),
    Mutation(
        "registry-without-endpoint",
        "registry.module.endpoint.azurerm_private_endpoint.this",
        "no private endpoint",
        op="remove",
    ),
    Mutation(
        "vault-access-policies",
        "azurerm_key_vault.this",
        "Azure RBAC",
        path=("rbac_authorization_enabled",),
        value=False,
    ),
    Mutation(
        "vault-trusted-services",
        "azurerm_key_vault.this",
        "no trusted-services bypass",
        path=("network_acls", 0, "bypass"),
        value="AzureServices",
    ),
    Mutation(
        "secret-value-in-state",
        "azurerm_key_vault_secret",
        "never by Terraform",
        op="add",
        path=("qdrant",),
        value={"name": "qdrant-api-key", "value": "stand-in"},
        module="module.stack.module.keyvault",
    ),
    Mutation(
        "storage-shared-key",
        "azurerm_storage_account.this",
        "no shared key",
        path=("shared_access_key_enabled",),
        value=True,
    ),
    Mutation(
        "storage-anonymous-blobs",
        "azurerm_storage_account.this",
        "no anonymous blobs",
        path=("allow_nested_items_to_be_public",),
        value=True,
    ),
    # Identity (D43)
    Mutation(
        "contributor-on-the-group",
        'azurerm_role_assignment.workload["api-acrpull"]',
        "not on the stack's list",
        path=("role_definition_name",),
        value="Contributor",
    ),
    Mutation(
        "api-reads-the-whole-vault",
        'azurerm_role_assignment.workload["api-read-only-key"]',
        "one secret's scope",
        path=("scope",),
        value="/subscriptions/x/resourceGroups/rg-catalog-local/providers/Microsoft.KeyVault/vaults/kv-catalog-x",
    ),
    Mutation(
        "index-writes-embeddings",
        'azurerm_role_assignment.workload["index-embeddings-read"]',
        "never writes",
        path=("role_definition_name",),
        value="Storage Blob Data Contributor",
    ),
    Mutation(
        "shared-identity", 'azurerm_user_assigned_identity.this["qdrant"]', "one identity per workload", op="remove"
    ),
    # Network (D40)
    Mutation("apim-subnet-undelegated", "azurerm_subnet.apim", "delegated to", path=("delegation",), value=[]),
    Mutation(
        "subnet-without-nsg",
        'azurerm_subnet_network_security_group_association.this["pe"]',
        "every subnet has",
        op="remove",
    ),
    Mutation(
        "peered",
        "azurerm_virtual_network_peering",
        "not peered",
        op="add",
        path=("to_hub",),
        value={"name": "peer-to-hub"},
        module="module.stack.module.network",
    ),
    Mutation(
        "endpoint-subnet-open",
        "azurerm_network_security_group.pe",
        "denies all other inbound",
        path=("security_rule", {"name": "deny-all-inbound"}, "access"),
        value="Allow",
    ),
    # API Management (D46)
    Mutation(
        "apim-developer-tier", "azurerm_api_management.this", "Standard v2", path=("sku_name",), value="Developer_1"
    ),
    Mutation(
        "apim-without-vnet",
        "azurerm_api_management.this",
        "outbound VNet integration",
        path=("virtual_network_type",),
        value="None",
    ),
    Mutation(
        "api-over-plain-http",
        "azurerm_api_management_api.search",
        "HTTPS only",
        path=("protocols",),
        value=["http", "https"],
    ),
    Mutation(
        "api-without-key",
        "azurerm_api_management_api.search",
        "a subscription key",
        path=("subscription_required",),
        value=False,
    ),
    Mutation(
        "operation-added",
        "azurerm_api_management_api_operation",
        "the API's operations",
        op="add",
        path=("health",),
        value={"operation_id": "health", "method": "GET", "url_template": "/healthz"},
        module="module.stack.module.apim",
    ),
    Mutation(
        "no-rate-limit",
        "azurerm_api_management_api_policy.search",
        "lacks <rate-limit-by-key",
        path=("xml_content",),
        value=_xml_without("<rate-limit-by-key"),
    ),
    Mutation(
        "key-forwarded",
        "azurerm_api_management_api_policy.search",
        "lacks Ocp-Apim-Subscription-Key",
        path=("xml_content",),
        value=_xml_without('name="Ocp-Apim-Subscription-Key" exists-action="delete"'),
    ),
    Mutation(
        "errors-not-in-contract-shape",
        "azurerm_api_management_policy.global",
        "lacks <on-error>",
        path=("xml_content",),
        value=_xml_without("<on-error>"),
    ),
    Mutation(
        "subscription-tracing",
        "azurerm_api_management_subscription.lab",
        "no tracing",
        path=("allow_tracing",),
        value=True,
    ),
    Mutation(
        "self-service-subscriptions",
        "azurerm_api_management_product.catalog",
        "need approval",
        path=("approval_required",),
        value=False,
    ),
    # Diagnostics (D47)
    Mutation(
        "apim-without-diagnostics", "apim.azurerm_monitor_diagnostic_setting.apim", "no diagnostic setting", op="remove"
    ),
    Mutation(
        "diagnostics-elsewhere",
        "containerapps.azurerm_monitor_diagnostic_setting.environment",
        "go to log-slz-platform",
        path=("log_analytics_workspace_id",),
        value="/subscriptions/x/resourceGroups/rg-other/providers/Microsoft.OperationalInsights/workspaces/law",
    ),
]


class Stale(Exception):
    pass


def _matches(rc: dict, target: str) -> bool:
    return rc["address"] == target or rc["address"].endswith("." + target)


def _step(node, part):
    """One path step: a key, a list index, or {key: value} = the list element with that key's value."""
    if isinstance(part, dict):
        ((key, value),) = part.items()
        found = [item for item in node if isinstance(item, dict) and item.get(key) == value]
        if len(found) != 1:
            raise Stale(f"{len(found)} elements with {key}={value!r}")
        return found[0]
    try:
        return node[part]
    except (KeyError, IndexError, TypeError) as error:
        raise Stale(f"no {part!r}") from error


def _set(after: dict, path: tuple, value) -> None:
    node = after
    for part in path[:-1]:
        node = _step(node, part)
    last = path[-1]
    if isinstance(value, tuple) and value and value[0] == "__xml_without__":
        current = node[last]
        if value[1] not in current:
            raise Stale(f"the policy has no {value[1]!r}")
        value = current.replace(value[1], "")
    if isinstance(node, dict) and last not in node:
        raise Stale(f"no {last!r}")
    node[last] = value


def apply(plan: dict, mutation: Mutation) -> dict:
    """A mutated copy of the plan; Stale when the target isn't there exactly once."""
    mutated = copy.deepcopy(plan)
    changes = mutated["resource_changes"]
    if mutation.op == "add":
        name = mutation.path[0]
        changes.append(
            {
                "address": f"{mutation.module}.{mutation.target}.{name}",
                "module_address": mutation.module,
                "mode": "managed",
                "type": mutation.target,
                "name": name,
                "change": {"actions": ["create"], "before": None, "after": copy.deepcopy(mutation.value)},
            }
        )
        return mutated
    found = [rc for rc in changes if _matches(rc, mutation.target) and rc["change"]["after"] is not None]
    if len(found) != 1:
        raise Stale(f"{len(found)} resources match {mutation.target}")
    if mutation.op == "remove":
        changes.remove(found[0])
        return mutated
    for path, value in ((mutation.path, mutation.value), *mutation.also):
        _set(found[0]["change"]["after"], path, value)
    return mutated


def conftest_denials(plan: dict) -> list[str]:
    """Conftest's failure messages for a plan (the gate's own command, JSON output)."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
        json.dump(plan, handle)
    try:
        result = subprocess.run(
            ["conftest", "test", "--no-color", "--output", "json", "--policy", str(POLICY), handle.name],
            check=False,
            capture_output=True,
            text=True,
        )
    finally:
        Path(handle.name).unlink()
    if result.returncode not in (0, 1):
        raise SystemExit(f"conftest failed to run: {result.stderr.strip()}")
    return [f["msg"] for entry in json.loads(result.stdout) for f in entry.get("failures") or []]


def check(plan: dict, denials, mutations=MUTATIONS) -> list[tuple[str, bool, str]]:
    """(name, ok, detail) per mutation; `denials(plan)` gives the deny messages of an evaluator."""
    baseline = denials(plan)
    if baseline:
        return [("BASELINE", False, "the unmutated plan is denied: " + " / ".join(baseline))]
    results = []
    for mutation in mutations:
        try:
            mutated = apply(plan, mutation)
        except Stale as error:
            results.append((mutation.name, False, f"STALE {error}"))
            continue
        messages = denials(mutated)
        hit = next((m for m in messages if mutation.expect in m), None)
        if hit:
            results.append((mutation.name, True, f"denied: {hit}"))
        else:
            results.append((mutation.name, False, f"SURVIVED (denials: {messages or 'none'})"))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("plan", type=Path, help="terraform show -json output")
    parser.add_argument("--only", help="run one mutation by name")
    args = parser.parse_args()
    chosen = [m for m in MUTATIONS if args.only in (None, m.name)]
    if not chosen:
        print(f"FAIL no mutation named {args.only!r}")
        return 1
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    results = check(plan, conftest_denials, chosen)
    for name, ok, detail in results:
        # Evidence carries no '@' (D7): a denied image reference prints as <repo>(at)sha256:…
        print(f"{'OK  ' if ok else 'FAIL'} {name}: {detail.replace('@', '(at)')}")
    denied = sum(ok for _, ok, _ in results)
    print(f"{denied}/{len(chosen)} mutations denied")
    return 0 if denied == len(chosen) else 1


if __name__ == "__main__":
    sys.exit(main())
