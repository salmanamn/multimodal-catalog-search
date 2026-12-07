variable "name" {
  type        = string
  description = "The VNet's name (vnet-catalog-<env>)."
}

variable "location" {
  type = string
}

variable "resource_group_name" {
  type = string
}

variable "address_space" {
  type        = string
  description = "One /24: three /27 subnets are cut from it (snet-aca, snet-apim, snet-pe)."

  validation {
    condition     = can(cidrhost(var.address_space, 0)) && endswith(var.address_space, "/24")
    error_message = "A /24 in CIDR notation."
  }
}

variable "private_dns_zones" {
  type        = map(string)
  description = "Key (registry, vault, blob) -> privatelink zone name."
  default = {
    registry = "privatelink.azurecr.io"
    vault    = "privatelink.vaultcore.azure.net"
    blob     = "privatelink.blob.core.windows.net"
  }
}

variable "tags" {
  type    = map(string)
  default = {}
}
