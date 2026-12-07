variable "name" {
  type        = string
  description = "Globally unique (apim-catalog-<suffix>)."
}

variable "location" {
  type = string
}

variable "resource_group_name" {
  type = string
}

variable "publisher_name" {
  type    = string
  default = "Catalog search lab"
}

variable "publisher_email" {
  type        = string
  description = "Required by APIM (notifications); a lab address."
}

variable "subnet_id" {
  type        = string
  description = "snet-apim (delegated to Microsoft.Web/serverFarms, with an NSG)."
}

variable "backend_url" {
  type        = string
  description = "The API's address in the environment: https://<app>.<default domain>."
}

variable "log_analytics_workspace_id" {
  type = string
}

variable "tags" {
  type    = map(string)
  default = {}
}
