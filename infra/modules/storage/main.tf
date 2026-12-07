# The embeddings account (D44): one private container, `embeddings`, holding <model>.npz and its .sha256, which the
# operator uploads from the laptop (Entra ID: `az storage blob upload --auth-mode login`) and the index job reads
# with its identity over the private endpoint. No keys, no SAS, no anonymous blobs; the public endpoint denies all
# but the operator's addresses.
terraform {
  required_providers {
    azurerm = { source = "hashicorp/azurerm" }
  }
}

locals {
  # Storage firewall rules take a plain address for a single host: a /31 or /32 range is refused
  ip_rules = [for range in var.operator_ip_ranges : trimsuffix(range, "/32")]
}

resource "azurerm_storage_account" "this" {
  #checkov:skip=CKV_AZURE_206:LRS: the file is derived data, rebuilt from the slice on the laptop (D44)
  #checkov:skip=CKV2_AZURE_1:CMK not used; Microsoft-managed keys + infrastructure encryption
  #checkov:skip=CKV_AZURE_33:Classic queue logging is legacy, and the account has no queues
  #checkov:skip=CKV2_AZURE_41:No SAS is ever issued (shared key disabled); the SAS policy below is belt and braces
  #checkov:skip=CKV2_AZURE_33:The private endpoint is created by the module below; Checkov doesn't follow nested modules
  #checkov:skip=CKV_AZURE_36:No trusted-services exception: only the operator's addresses and the private endpoint (D44)
  #checkov:skip=CKV_AZURE_43:The name is computed (stcatalog<suffix>); the module's variable validation checks the rules
  #checkov:skip=CKV_AZURE_59:Public endpoint with default Deny and the operator's addresses only: the operator uploads the file (D44)
  name                     = var.name
  resource_group_name      = var.resource_group_name
  location                 = var.location
  account_kind             = "StorageV2"
  account_tier             = "Standard"
  account_replication_type = "LRS"

  https_traffic_only_enabled        = true
  min_tls_version                   = "TLS1_2"
  allow_nested_items_to_be_public   = false
  public_network_access_enabled     = true # default Deny below (D44)
  shared_access_key_enabled         = false
  default_to_oauth_authentication   = true
  local_user_enabled                = false
  cross_tenant_replication_enabled  = false
  infrastructure_encryption_enabled = true

  network_rules {
    default_action = "Deny"
    bypass         = ["None"]
    ip_rules       = local.ip_rules
  }

  blob_properties {
    versioning_enabled = true

    delete_retention_policy {
      days = 7
    }

    container_delete_retention_policy {
      days = 7
    }
  }

  sas_policy {
    expiration_period = "00.04:00:00"
    expiration_action = "Log"
  }

  tags = var.tags
}

resource "azurerm_storage_container" "embeddings" {
  #checkov:skip=CKV2_AZURE_21:Blob read logging is on through the diagnostic setting below
  name                  = "embeddings"
  storage_account_id    = azurerm_storage_account.this.id
  container_access_type = "private"
}

module "endpoint" {
  source              = "../private_endpoint"
  name                = "pe-${var.name}-blob"
  location            = var.location
  resource_group_name = var.resource_group_name
  subnet_id           = var.pe_subnet_id
  resource_id         = azurerm_storage_account.this.id
  subresource         = "blob"
  dns_zone_id         = var.dns_zone_id
  tags                = var.tags
}

resource "azurerm_monitor_diagnostic_setting" "blob" {
  name                       = "diag-to-law"
  target_resource_id         = "${azurerm_storage_account.this.id}/blobServices/default"
  log_analytics_workspace_id = var.log_analytics_workspace_id

  enabled_log {
    category = "StorageRead"
  }

  enabled_log {
    category = "StorageWrite"
  }

  enabled_log {
    category = "StorageDelete"
  }
}
