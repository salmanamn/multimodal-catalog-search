output "summary" {
  value = {
    resource_group = local.names.resource_group
    registry       = "${local.names.registry}.azurecr.io"
    vault          = local.names.vault
    storage        = local.names.storage
    apim           = local.names.apim
    images         = local.images
  }
}
