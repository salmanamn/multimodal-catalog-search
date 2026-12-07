# API Management (D46): Standard v2 with outbound VNet integration, the gateway in front of the internal API. One API
# with exactly the three operations of the gateway contract (D37), one product, one subscription (its primary and
# secondary keys are the two keys the contract uses). The policies are files next to this one, read as they are:
# tests/unit/test_apim_parity.py holds them to the nginx stand-in.
terraform {
  required_providers {
    azurerm = { source = "hashicorp/azurerm" }
  }
}

resource "azurerm_api_management" "this" {
  #checkov:skip=CKV_AZURE_174:The gateway is the public front door by design; the API behind it is internal (D46)
  name                          = var.name
  location                      = var.location
  resource_group_name           = var.resource_group_name
  publisher_name                = var.publisher_name
  publisher_email               = var.publisher_email
  sku_name                      = "StandardV2_1"
  public_network_access_enabled = true # the gateway: clients call it from the internet (D46)
  min_api_version               = "2022-08-01"

  # Standard v2's outbound integration: requests to the backend leave from snet-apim into the spoke (D40, D46)
  virtual_network_type = "External"
  virtual_network_configuration {
    subnet_id = var.subnet_id
  }

  tags = var.tags
}

resource "azurerm_api_management_policy" "global" {
  api_management_id = azurerm_api_management.this.id
  xml_content       = file("${path.module}/policies/global.xml")
}

resource "azurerm_api_management_api" "search" {
  name                  = "catalog-search"
  resource_group_name   = var.resource_group_name
  api_management_name   = azurerm_api_management.this.name
  revision              = "1"
  display_name          = "Catalog search"
  path                  = "v1"
  protocols             = ["https"]
  service_url           = var.backend_url
  subscription_required = true

  subscription_key_parameter_names {
    header = "Ocp-Apim-Subscription-Key"
    query  = "subscription-key" # accepted by APIM, refused by the API policy (a key in a URL ends up in logs)
  }
}

resource "azurerm_api_management_api_policy" "search" {
  api_name            = azurerm_api_management_api.search.name
  api_management_name = azurerm_api_management.this.name
  resource_group_name = var.resource_group_name
  xml_content         = file("${path.module}/policies/api.xml")
}

# The three operations of the gateway contract; nothing else is routed (the API's health, OpenAPI and docs routes
# stay inside the environment).
resource "azurerm_api_management_api_operation" "search_text" {
  operation_id        = "search-text"
  api_name            = azurerm_api_management_api.search.name
  api_management_name = azurerm_api_management.this.name
  resource_group_name = var.resource_group_name
  display_name        = "Search by text"
  method              = "POST"
  url_template        = "/search/text"
}

resource "azurerm_api_management_api_operation" "search_image" {
  operation_id        = "search-image"
  api_name            = azurerm_api_management_api.search.name
  api_management_name = azurerm_api_management.this.name
  resource_group_name = var.resource_group_name
  display_name        = "Search by picture"
  method              = "POST"
  url_template        = "/search/image"
}

resource "azurerm_api_management_api_operation" "similar" {
  operation_id        = "similar"
  api_name            = azurerm_api_management_api.search.name
  api_management_name = azurerm_api_management.this.name
  resource_group_name = var.resource_group_name
  display_name        = "Similar items"
  method              = "GET"
  url_template        = "/items/{item_id}/similar"

  template_parameter {
    name     = "item_id"
    type     = "string"
    required = true
  }
}

resource "azurerm_api_management_api_operation_policy" "similar" {
  api_name            = azurerm_api_management_api.search.name
  api_management_name = azurerm_api_management.this.name
  resource_group_name = var.resource_group_name
  operation_id        = azurerm_api_management_api_operation.similar.operation_id
  xml_content         = file("${path.module}/policies/similar.xml")
}

resource "azurerm_api_management_product" "catalog" {
  product_id            = "catalog"
  api_management_name   = azurerm_api_management.this.name
  resource_group_name   = var.resource_group_name
  display_name          = "Catalog search"
  subscription_required = true
  approval_required     = true
  subscriptions_limit   = 1
  published             = true
}

resource "azurerm_api_management_product_api" "catalog" {
  product_id          = azurerm_api_management_product.catalog.product_id
  api_name            = azurerm_api_management_api.search.name
  api_management_name = azurerm_api_management.this.name
  resource_group_name = var.resource_group_name
}

# One subscription: its two keys play the stand-in's GATEWAY_KEY_PRIMARY / _SECONDARY. APIM makes the keys (they
# are in the state as sensitive values); no tracing.
resource "azurerm_api_management_subscription" "lab" {
  api_management_name = azurerm_api_management.this.name
  resource_group_name = var.resource_group_name
  product_id          = azurerm_api_management_product.catalog.id
  display_name        = "lab"
  state               = "active"
  allow_tracing       = false
}

resource "azurerm_monitor_diagnostic_setting" "apim" {
  name                       = "diag-to-law"
  target_resource_id         = azurerm_api_management.this.id
  log_analytics_workspace_id = var.log_analytics_workspace_id

  enabled_log {
    category_group = "allLogs"
  }
}
