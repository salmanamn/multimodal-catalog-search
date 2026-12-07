# The stack on Azure, as it would be deployed (D39). Validated and scanned in CI; never planned or applied (D1).
data "azurerm_client_config" "current" {}

locals {
  versions = file("${path.module}/../../../versions.env")
}

module "stack" {
  source                     = "../../modules/stack"
  env                        = "azure"
  subscription_id            = var.subscription_id
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  operator_object_id         = var.operator_object_id
  operator_ip_ranges         = var.operator_ip_ranges
  publisher_email            = var.publisher_email
  api_digest                 = var.api_digest
  qdrant_digest              = regex("(?m)^QDRANT_DIGEST=(sha256:[0-9a-f]{64})$", local.versions)[0]
  log_analytics_workspace_id = "/subscriptions/${var.subscription_id}/resourceGroups/rg-slz-platform/providers/Microsoft.OperationalInsights/workspaces/log-slz-platform"
}

output "summary" {
  value = module.stack.summary
}
