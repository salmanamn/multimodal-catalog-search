# The whole stack (D39): both envs call only this module. envs/local plans it against floci-az for the gate;
# envs/azure is validated and scanned, never planned or applied (D1).
terraform {
  required_providers {
    azurerm = { source = "hashicorp/azurerm" }
  }
}

locals {
  # Globally unique names, known at plan time: six hex characters from the subscription and the env
  suffix = substr(sha1("${var.subscription_id}/${var.env}"), 0, 6)
  names = {
    resource_group = "rg-catalog-${var.env}"
    vnet           = "vnet-catalog-${var.env}"
    registry       = "acrcatalog${local.suffix}"
    vault          = "kv-catalog-${local.suffix}"
    storage        = "stcatalog${local.suffix}"
    apim           = "apim-catalog-${local.suffix}"
    environment    = "cae-catalog-${var.env}"
  }
  # Ids built from names (known at plan time, D43): role scopes the gate can check, and nothing read from Azure
  rg_id    = "/subscriptions/${var.subscription_id}/resourceGroups/${local.names.resource_group}"
  registry = "${local.rg_id}/providers/Microsoft.ContainerRegistry/registries/${local.names.registry}"
  vault    = "${local.rg_id}/providers/Microsoft.KeyVault/vaults/${local.names.vault}"
  storage  = "${local.rg_id}/providers/Microsoft.Storage/storageAccounts/${local.names.storage}"
  images = {
    api    = "${local.names.registry}.azurecr.io/catalog-api@${var.api_digest}"
    qdrant = "${local.names.registry}.azurecr.io/qdrant/qdrant@${var.qdrant_digest}"
  }
  tags = merge(var.tags, { project = "multimodal-catalog-search", env = var.env })
}

resource "azurerm_resource_group" "this" {
  name     = local.names.resource_group
  location = var.location
  tags     = local.tags
}

module "network" {
  source              = "../network"
  name                = local.names.vnet
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  address_space       = var.address_space
  tags                = local.tags
}

# One identity per workload (D43): what each may read is granted to it alone (rbac.tf)
resource "azurerm_user_assigned_identity" "this" {
  for_each            = toset(["api", "qdrant", "index"])
  name                = "id-catalog-${each.key}"
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  tags                = local.tags
}

module "registry" {
  source                     = "../registry"
  name                       = local.names.registry
  location                   = var.location
  resource_group_name        = azurerm_resource_group.this.name
  operator_ip_ranges         = var.operator_ip_ranges
  pe_subnet_id               = module.network.pe_subnet_id
  dns_zone_id                = module.network.dns_zone_ids["registry"]
  log_analytics_workspace_id = var.log_analytics_workspace_id
  tags                       = local.tags
}

module "keyvault" {
  source                     = "../keyvault"
  name                       = local.names.vault
  location                   = var.location
  resource_group_name        = azurerm_resource_group.this.name
  tenant_id                  = var.tenant_id
  operator_ip_ranges         = var.operator_ip_ranges
  pe_subnet_id               = module.network.pe_subnet_id
  dns_zone_id                = module.network.dns_zone_ids["vault"]
  log_analytics_workspace_id = var.log_analytics_workspace_id
  tags                       = local.tags
}

module "storage" {
  source                     = "../storage"
  name                       = local.names.storage
  location                   = var.location
  resource_group_name        = azurerm_resource_group.this.name
  operator_ip_ranges         = var.operator_ip_ranges
  pe_subnet_id               = module.network.pe_subnet_id
  dns_zone_id                = module.network.dns_zone_ids["blob"]
  log_analytics_workspace_id = var.log_analytics_workspace_id
  tags                       = local.tags
}

module "containerapps" {
  source = "../containerapps"
  names = {
    environment = local.names.environment
    api         = "ca-catalog-api"
    qdrant      = "ca-catalog-qdrant"
    index_job   = "caj-catalog-index"
  }
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  subnet_id           = module.network.aca_subnet_id
  vnet_id             = module.network.vnet_id
  apim_subnet_prefix  = module.network.apim_subnet_prefix
  registry_name       = local.names.registry
  images              = local.images
  identities = {
    for key, identity in azurerm_user_assigned_identity.this : key => { id = identity.id, client_id = identity.client_id }
  }
  vault_name                 = local.names.vault
  embeddings_url             = "https://${local.names.storage}.blob.core.windows.net/embeddings"
  log_analytics_workspace_id = var.log_analytics_workspace_id
  tags                       = local.tags

  # The apps start only once they can pull and read their secrets (a role assignment takes minutes to work; on a
  # real apply the operator writes the two secrets first, D43)
  depends_on = [azurerm_role_assignment.workload, module.registry, module.keyvault]
}

module "apim" {
  source                     = "../apim"
  name                       = local.names.apim
  location                   = var.location
  resource_group_name        = azurerm_resource_group.this.name
  publisher_email            = var.publisher_email
  subnet_id                  = module.network.apim_subnet_id
  backend_url                = module.containerapps.api_url
  log_analytics_workspace_id = var.log_analytics_workspace_id
  tags                       = local.tags
}
