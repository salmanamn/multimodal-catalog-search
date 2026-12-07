# The spoke (D40): one VNet of its own (no peering: nothing in Project 1's hub is needed), three /27 subnets and the
# private DNS zones the endpoints register in. The Container Apps environment's own zone lives in its module (its
# name is the environment's default domain, known only after apply).
terraform {
  required_providers {
    azurerm = { source = "hashicorp/azurerm" }
  }
}

resource "azurerm_virtual_network" "this" {
  name                = var.name
  location            = var.location
  resource_group_name = var.resource_group_name
  address_space       = [var.address_space]
  tags                = var.tags
}

# The Container Apps environment (workload profiles, internal): /27 is the documented minimum, delegated to it.
resource "azurerm_subnet" "aca" {
  name                            = "snet-aca"
  resource_group_name             = var.resource_group_name
  virtual_network_name            = azurerm_virtual_network.this.name
  address_prefixes                = [cidrsubnet(var.address_space, 3, 0)]
  default_outbound_access_enabled = false

  delegation {
    name = "container-apps"
    service_delegation {
      name    = "Microsoft.App/environments"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}

# API Management Standard v2's outbound integration: a /27 of its own, delegated to Microsoft.Web/serverFarms, with
# an NSG (required) that lets it reach Key Vault (a dependency of the service).
resource "azurerm_subnet" "apim" {
  name                            = "snet-apim"
  resource_group_name             = var.resource_group_name
  virtual_network_name            = azurerm_virtual_network.this.name
  address_prefixes                = [cidrsubnet(var.address_space, 3, 1)]
  default_outbound_access_enabled = false

  delegation {
    name = "apim-integration"
    service_delegation {
      name    = "Microsoft.Web/serverFarms"
      actions = ["Microsoft.Network/virtualNetworks/subnets/action"]
    }
  }
}

# Private endpoints only. NSG rules apply to them (network policies on).
resource "azurerm_subnet" "pe" {
  name                              = "snet-pe"
  resource_group_name               = var.resource_group_name
  virtual_network_name              = azurerm_virtual_network.this.name
  address_prefixes                  = [cidrsubnet(var.address_space, 3, 2)]
  default_outbound_access_enabled   = false
  private_endpoint_network_policies = "Enabled"
}

resource "azurerm_network_security_group" "apim" {
  name                = "nsg-${var.name}-apim"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags

  security_rule {
    name                       = "allow-key-vault-outbound"
    priority                   = 100
    direction                  = "Outbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_range     = "443"
    source_address_prefix      = "VirtualNetwork"
    destination_address_prefix = "AzureKeyVault"
  }
}

# The environment's subnet keeps the default rules: who may call the API is enforced by its ingress restriction
# (APIM's subnet only, D42). Tighter NSG rules for a workload-profiles environment need a real environment to test.
resource "azurerm_network_security_group" "aca" {
  name                = "nsg-${var.name}-aca"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

# The endpoints answer the environment's subnet only (image pulls, secrets, the embeddings file).
resource "azurerm_network_security_group" "pe" {
  name                = "nsg-${var.name}-pe"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags

  security_rule {
    name                       = "allow-container-apps"
    priority                   = 100
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_range     = "443"
    source_address_prefix      = azurerm_subnet.aca.address_prefixes[0]
    destination_address_prefix = "*"
  }

  security_rule {
    name                       = "deny-all-inbound"
    priority                   = 4000
    direction                  = "Inbound"
    access                     = "Deny"
    protocol                   = "*"
    source_port_range          = "*"
    destination_port_range     = "*"
    source_address_prefix      = "*"
    destination_address_prefix = "*"
  }
}

resource "azurerm_subnet_network_security_group_association" "this" {
  for_each = {
    aca  = { subnet = azurerm_subnet.aca.id, nsg = azurerm_network_security_group.aca.id }
    apim = { subnet = azurerm_subnet.apim.id, nsg = azurerm_network_security_group.apim.id }
    pe   = { subnet = azurerm_subnet.pe.id, nsg = azurerm_network_security_group.pe.id }
  }
  subnet_id                 = each.value.subnet
  network_security_group_id = each.value.nsg
}

resource "azurerm_private_dns_zone" "this" {
  for_each            = var.private_dns_zones
  name                = each.value
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "this" {
  for_each              = var.private_dns_zones
  name                  = "link-${each.key}"
  resource_group_name   = var.resource_group_name
  private_dns_zone_name = azurerm_private_dns_zone.this[each.key].name
  virtual_network_id    = azurerm_virtual_network.this.id
  registration_enabled  = false
  tags                  = var.tags
}
