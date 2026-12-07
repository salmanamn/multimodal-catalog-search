# Who may do what (D43). Workloads: pull from the registry, read the secrets they use (each at the secret's own scope,
# not the vault's), and the index job reads the embeddings container. The operator: push images, write the two
# secrets, upload the embeddings file. Scopes are built from names, so the gate checks each one at plan time.
locals {
  secrets = "${local.vault}/secrets"
  workload_roles = {
    "api-acrpull"           = { identity = "api", role = "AcrPull", scope = local.registry }
    "api-read-only-key"     = { identity = "api", role = "Key Vault Secrets User", scope = "${local.secrets}/qdrant-read-only-api-key" }
    "qdrant-acrpull"        = { identity = "qdrant", role = "AcrPull", scope = local.registry }
    "qdrant-key"            = { identity = "qdrant", role = "Key Vault Secrets User", scope = "${local.secrets}/qdrant-api-key" }
    "qdrant-read-only-key"  = { identity = "qdrant", role = "Key Vault Secrets User", scope = "${local.secrets}/qdrant-read-only-api-key" }
    "index-acrpull"         = { identity = "index", role = "AcrPull", scope = local.registry }
    "index-key"             = { identity = "index", role = "Key Vault Secrets User", scope = "${local.secrets}/qdrant-api-key" }
    "index-embeddings-read" = { identity = "index", role = "Storage Blob Data Reader", scope = "${local.storage}/blobServices/default/containers/embeddings" }
  }
  operator_roles = {
    "operator-acrpush"         = { role = "AcrPush", scope = local.registry }
    "operator-secrets"         = { role = "Key Vault Secrets Officer", scope = local.vault }
    "operator-embeddings-file" = { role = "Storage Blob Data Contributor", scope = "${local.storage}/blobServices/default/containers/embeddings" }
  }
}

resource "azurerm_role_assignment" "workload" {
  for_each             = local.workload_roles
  scope                = each.value.scope
  role_definition_name = each.value.role
  principal_id         = azurerm_user_assigned_identity.this[each.value.identity].principal_id
  principal_type       = "ServicePrincipal"

  # The scopes are strings, not references: wait for what they name
  depends_on = [module.registry, module.keyvault, module.storage]
}

resource "azurerm_role_assignment" "operator" {
  for_each             = local.operator_roles
  scope                = each.value.scope
  role_definition_name = each.value.role
  principal_id         = var.operator_object_id
  principal_type       = "User"

  depends_on = [module.registry, module.keyvault, module.storage]
}
