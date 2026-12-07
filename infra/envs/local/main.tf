# The whole stack planned against floci-az for the gate (D47): never applied. Ids that live outside the stack (the
# workspace, the operator) are made-up values of the right shape; Qdrant's digest is versions.env's.
locals {
  subscription = "00000000-0000-0000-0000-000000000001"
  versions     = file("${path.module}/../../../versions.env")
}

module "stack" {
  source             = "../../modules/stack"
  env                = "local"
  subscription_id    = local.subscription
  tenant_id          = "00000000-0000-0000-0000-000000000002"
  operator_object_id = "00000000-0000-0000-0000-00000000000a"
  operator_ip_ranges = ["203.0.113.10/32"] # TEST-NET-3 (RFC 5737)
  publisher_email    = "catalog-lab@example.com"
  # The API image's digest exists only after a push to a registry: a stand-in of the right shape for the plan
  api_digest                 = "sha256:${sha256("catalog-api: plan-only stand-in, never pulled")}"
  qdrant_digest              = regex("(?m)^QDRANT_DIGEST=(sha256:[0-9a-f]{64})$", local.versions)[0]
  log_analytics_workspace_id = "/subscriptions/${local.subscription}/resourceGroups/rg-slz-platform/providers/Microsoft.OperationalInsights/workspaces/log-slz-platform"
}

output "summary" {
  value = module.stack.summary
}
