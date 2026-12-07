# The registry (D41): Premium, the tier with private endpoints. The environment pulls over the private endpoint with
# each workload's identity (AcrPull, nothing else); the public endpoint denies everything but the operator's
# addresses, from which the laptop pushes the API image and `az acr import` copies Qdrant, both by digest. No admin
# user, no anonymous pull, untagged manifests deleted after 7 days. Project 7's registry, D39 and D50 included.
terraform {
  required_providers {
    azurerm = { source = "hashicorp/azurerm" }
  }
}

resource "azurerm_container_registry" "this" {
  #checkov:skip=CKV_AZURE_139:Public endpoint with default Deny and the operator's addresses only: the laptop pushes the API image (D41)
  #checkov:skip=CKV_AZURE_164:Docker Content Trust is retired on ACR; images are referenced by digest everywhere (D42)
  #checkov:skip=CKV_AZURE_165:No geo-replication for a single-region reference architecture
  #checkov:skip=CKV_AZURE_166:No quarantine: only the operator pushes, by digest, images the laptop built and scanned (D34, D41)
  #checkov:skip=CKV_AZURE_233:Zone redundancy left out of the lab sizing (M7 prices it)
  #checkov:skip=CKV_AZURE_237:Dedicated data endpoints are enabled below; Checkov reads a different attribute name
  name                          = var.name
  location                      = var.location
  resource_group_name           = var.resource_group_name
  sku                           = "Premium"
  admin_enabled                 = false
  anonymous_pull_enabled        = false
  data_endpoint_enabled         = true
  public_network_access_enabled = true # default Deny below: the operator's addresses only (D41)
  network_rule_bypass_option    = "None"
  export_policy_enabled         = true # ACR allows turning it off only with the public endpoint off
  zone_redundancy_enabled       = false
  retention_policy_in_days      = 7

  # network_rule_set and its ip_rule are "attributes as blocks" in azurerm (ConfigModeAttr): no `dynamic` block
  # inside them, so the rules are a list expression.
  network_rule_set {
    default_action = "Deny"
    ip_rule        = [for cidr in var.operator_ip_ranges : { action = "Allow", ip_range = cidr }]
  }

  tags = var.tags
}

module "endpoint" {
  source              = "../private_endpoint"
  name                = "pe-${var.name}-registry"
  location            = var.location
  resource_group_name = var.resource_group_name
  subnet_id           = var.pe_subnet_id
  resource_id         = azurerm_container_registry.this.id
  subresource         = "registry"
  dns_zone_id         = var.dns_zone_id
  tags                = var.tags
}

resource "azurerm_monitor_diagnostic_setting" "registry" {
  name                       = "diag-to-law"
  target_resource_id         = azurerm_container_registry.this.id
  log_analytics_workspace_id = var.log_analytics_workspace_id
  # No log_analytics_destination_type: a registry's logs only go to resource-specific tables, and azurerm planned
  # `Dedicated` again on every plan when it was set (Project 7 D50)

  enabled_log {
    category_group = "allLogs"
  }
}
