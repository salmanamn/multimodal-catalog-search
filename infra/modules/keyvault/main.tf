# The vault (D43): Azure RBAC only (no access policies), purge protection, a private endpoint for the environment's
# secret references, and a public endpoint that denies everything but the operator's addresses, from which the
# operator writes Qdrant's two keys. Terraform creates the vault, never the secret values: nothing secret is in
# the state. Each identity reads only the secrets it needs (roles at the secret's scope, stack/rbac.tf).
terraform {
  required_providers {
    azurerm = { source = "hashicorp/azurerm" }
  }
}

resource "azurerm_key_vault" "this" {
  #checkov:skip=CKV_AZURE_189:Public endpoint with default Deny and the operator's addresses only: the operator writes the two keys (D43)
  #checkov:skip=CKV2_AZURE_32:A private endpoint is created by the module below; Checkov doesn't follow the nested module
  name                          = var.name
  location                      = var.location
  resource_group_name           = var.resource_group_name
  tenant_id                     = var.tenant_id
  sku_name                      = "standard"
  rbac_authorization_enabled    = true
  purge_protection_enabled      = true
  soft_delete_retention_days    = 7
  public_network_access_enabled = true # default Deny below (D43)

  network_acls {
    default_action = "Deny"
    bypass         = "None"
    ip_rules       = var.operator_ip_ranges
  }

  tags = var.tags
}

module "endpoint" {
  source              = "../private_endpoint"
  name                = "pe-${var.name}-vault"
  location            = var.location
  resource_group_name = var.resource_group_name
  subnet_id           = var.pe_subnet_id
  resource_id         = azurerm_key_vault.this.id
  subresource         = "vault"
  dns_zone_id         = var.dns_zone_id
  tags                = var.tags
}

resource "azurerm_monitor_diagnostic_setting" "vault" {
  name                       = "diag-to-law"
  target_resource_id         = azurerm_key_vault.this.id
  log_analytics_workspace_id = var.log_analytics_workspace_id

  enabled_log {
    category_group = "allLogs"
  }
}
