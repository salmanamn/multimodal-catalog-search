variable "names" {
  type = object({
    environment = string
    api         = string
    qdrant      = string
    index_job   = string
  })
  description = "cae-catalog-<env>, ca-catalog-api, ca-catalog-qdrant, caj-catalog-index."
}

variable "location" {
  type = string
}

variable "resource_group_name" {
  type = string
}

variable "subnet_id" {
  type        = string
  description = "snet-aca (delegated to Microsoft.App/environments)."
}

variable "vnet_id" {
  type        = string
  description = "The spoke, linked to the environment's private DNS zone."
}

variable "apim_subnet_prefix" {
  type        = string
  description = "API Management's integration subnet: the only range the API's ingress accepts."
}

variable "registry_name" {
  type = string
}

variable "images" {
  type = object({
    api    = string
    qdrant = string
  })
  description = "Full references in the registry, by digest (<registry>.azurecr.io/<repo>@sha256:<hex>)."

  validation {
    condition     = alltrue([for image in values(var.images) : can(regex("^[a-z0-9]+\\.azurecr\\.io/[a-z0-9/._-]+@sha256:[0-9a-f]{64}$", image))])
    error_message = "Every image is <registry>.azurecr.io/<repository>@sha256:<64 hex>."
  }
}

variable "identities" {
  type = object({
    api    = object({ id = string, client_id = string })
    qdrant = object({ id = string, client_id = string })
    index  = object({ id = string, client_id = string })
  })
  description = "One user-assigned identity per workload (D43)."
}

variable "vault_name" {
  type        = string
  description = "The vault holding qdrant-api-key and qdrant-read-only-api-key."
}

variable "embeddings_url" {
  type        = string
  description = "https://<account>.blob.core.windows.net/embeddings"
}

variable "log_analytics_workspace_id" {
  type = string
}

variable "tags" {
  type    = map(string)
  default = {}
}
