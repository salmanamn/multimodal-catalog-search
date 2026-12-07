variable "name" {
  type        = string
  description = "Globally unique, 5-50 letters and digits (acrcatalog<suffix>)."

  validation {
    condition     = can(regex("^[a-z0-9]{5,50}$", var.name))
    error_message = "5 to 50 lowercase letters and digits."
  }
}

variable "location" {
  type = string
}

variable "resource_group_name" {
  type = string
}

variable "operator_ip_ranges" {
  type        = list(string)
  description = "The operator's public addresses (CIDR), allowed on the public endpoint for docker push."
}

variable "pe_subnet_id" {
  type = string
}

variable "dns_zone_id" {
  type = string
}

variable "log_analytics_workspace_id" {
  type = string
}

variable "tags" {
  type    = map(string)
  default = {}
}
