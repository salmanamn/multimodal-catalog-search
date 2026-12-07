variable "env" {
  type        = string
  description = "local (floci-az) or azure."

  validation {
    condition     = contains(["local", "azure"], var.env)
    error_message = "local or azure."
  }
}

variable "location" {
  type    = string
  default = "uaenorth"
}

variable "subscription_id" {
  type = string
}

variable "tenant_id" {
  type = string
}

variable "operator_object_id" {
  type        = string
  description = "Your Entra object id: AcrPush, Key Vault Secrets Officer, Storage Blob Data Contributor (D43)."
}

variable "operator_ip_ranges" {
  type        = list(string)
  description = "Your public addresses (CIDR): the only ones the registry, vault and storage public endpoints allow."

  # IPv4 only (the three firewalls take no IPv6), /24 to /30 or one address as /32: a storage firewall refuses /31
  # and takes a single address only without its /32, which the storage module strips (D41)
  validation {
    condition = length(var.operator_ip_ranges) > 0 && length(var.operator_ip_ranges) <= 4 && alltrue([
      for range in var.operator_ip_ranges : can(regex("^([0-9]{1,3}\\.){3}[0-9]{1,3}/(2[4-9]|30|32)$", range)) && can(cidrhost(range, 0))
    ])
    error_message = "One to four IPv4 ranges: /24 to /30, or a single address as /32 (a storage firewall refuses /31)."
  }
}

variable "publisher_email" {
  type        = string
  description = "API Management's publisher address (required by the service)."
}

variable "address_space" {
  type    = string
  default = "10.62.0.0/24"
}

variable "api_digest" {
  type        = string
  description = "The API image's digest in the registry (after docker push), sha256:<64 hex>."

  validation {
    condition     = can(regex("^sha256:[0-9a-f]{64}$", var.api_digest))
    error_message = "sha256:<64 hex>."
  }
}

variable "qdrant_digest" {
  type        = string
  description = "versions.env QDRANT_DIGEST: the digest az acr import keeps."

  validation {
    condition     = can(regex("^sha256:[0-9a-f]{64}$", var.qdrant_digest))
    error_message = "sha256:<64 hex>."
  }
}

variable "log_analytics_workspace_id" {
  type        = string
  description = "Project 1's log-slz-platform, by id built from names (no data source)."
}

variable "tags" {
  type    = map(string)
  default = {}
}
