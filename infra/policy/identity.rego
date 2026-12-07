# Who may do what (D43): every role from a short list, at the narrowest scope that works, nothing at a resource
# group or subscription. Workloads read Key Vault secrets one by one.
package main

import rego.v1

allowed_scopes := {
	"AcrPull": "/providers/Microsoft.ContainerRegistry/registries/",
	"AcrPush": "/providers/Microsoft.ContainerRegistry/registries/",
	"Key Vault Secrets User": "/secrets/",
	"Key Vault Secrets Officer": "/providers/Microsoft.KeyVault/vaults/",
	"Storage Blob Data Reader": "/blobServices/default/containers/",
	"Storage Blob Data Contributor": "/blobServices/default/containers/",
}

deny contains msg if {
	some rc in resources("azurerm_role_assignment")
	not allowed_scopes[after(rc).role_definition_name]
	msg := sprintf("%s: role %s is not on the stack's list (D43)", [rc.address, after(rc).role_definition_name])
}

deny contains msg if {
	some rc in resources("azurerm_role_assignment")
	part := allowed_scopes[after(rc).role_definition_name]
	not contains(after(rc).scope, part)
	msg := sprintf("%s: %s belongs at a scope containing %s, not %s (D43)", [rc.address, after(rc).role_definition_name, part, after(rc).scope])
}

# A workload never reads a whole vault: a secret's scope ends with its name
deny contains msg if {
	some rc in resources("azurerm_role_assignment")
	after(rc).role_definition_name == "Key Vault Secrets User"
	not regex.match(`/providers/Microsoft\.KeyVault/vaults/[a-z0-9-]+/secrets/[a-z0-9-]+$`, after(rc).scope)
	msg := sprintf("%s: Key Vault Secrets User at one secret's scope (D43)", [rc.address])
}

# Workload identities get read roles only; writing is the operator's
deny contains msg if {
	some rc in resources("azurerm_role_assignment")
	after(rc).principal_type == "ServicePrincipal"
	after(rc).role_definition_name in {"AcrPush", "Key Vault Secrets Officer", "Storage Blob Data Contributor"}
	msg := sprintf("%s: a workload identity never writes (%s, D43)", [rc.address, after(rc).role_definition_name])
}

deny contains msg if {
	count(resources("azurerm_user_assigned_identity")) != 3
	msg := sprintf("one identity per workload: api, qdrant, index (found %d, D43)", [count(resources("azurerm_user_assigned_identity"))])
}
