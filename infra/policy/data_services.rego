# The registry, the vault and the embeddings account (D41, D43, D44): no keys or admin users, a private endpoint each,
# public endpoints that deny all but the operator's addresses.
package main

import rego.v1

with_private_endpoint := {"azurerm_container_registry", "azurerm_key_vault", "azurerm_storage_account"}

deny contains msg if {
	some type in with_private_endpoint
	some rc in resources(type)
	not in_module_with(rc, "azurerm_private_endpoint")
	msg := sprintf("%s: no private endpoint in its module (D41)", [rc.address])
}

# Operator addresses: /24 or narrower (never everything)
open_range(r) if {
	parts := split(r, "/")
	count(parts) == 2
	to_number(parts[1]) < 24
}

deny contains msg if {
	some rc in resources("azurerm_container_registry")
	a := after(rc)
	some problem in [
		[field(a, "sku") != "Premium", "Premium (private endpoints)"],
		[field(a, "admin_enabled") != false, "no admin user"],
		[field(a, "anonymous_pull_enabled") != false, "no anonymous pull"],
		[field(block(a, "network_rule_set"), "default_action") != "Deny", "public endpoint denies by default"],
	]
	problem[0]
	msg := sprintf("%s: %s (D41)", [rc.address, problem[1]])
}

deny contains msg if {
	some rc in resources("azurerm_container_registry")
	some rule in block(after(rc), "network_rule_set").ip_rule
	open_range(rule.ip_range)
	msg := sprintf("%s: %s is wider than an operator's /24 (D41)", [rc.address, rule.ip_range])
}

deny contains msg if {
	some rc in resources("azurerm_key_vault")
	a := after(rc)
	some problem in [
		[field(a, "rbac_authorization_enabled") != true, "Azure RBAC, no access policies"],
		[field(a, "purge_protection_enabled") != true, "purge protection"],
		[field(block(a, "network_acls"), "default_action") != "Deny", "public endpoint denies by default"],
		[field(block(a, "network_acls"), "bypass") != "None", "no trusted-services bypass"],
	]
	problem[0]
	msg := sprintf("%s: %s (D43)", [rc.address, problem[1]])
}

deny contains msg if {
	some rc in resources("azurerm_key_vault")
	some r in block(after(rc), "network_acls").ip_rules
	open_range(r)
	msg := sprintf("%s: %s is wider than an operator's /24 (D43)", [rc.address, r])
}

# Terraform never writes a secret's value (it would be in the state, D43)
deny contains msg if {
	some rc in resources("azurerm_key_vault_secret")
	msg := sprintf("%s: secret values are written by the operator, never by Terraform (D43)", [rc.address])
}

deny contains msg if {
	some rc in resources("azurerm_storage_account")
	a := after(rc)
	some problem in [
		[field(a, "shared_access_key_enabled") != false, "no shared key"],
		[field(a, "allow_nested_items_to_be_public") != false, "no anonymous blobs"],
		[field(a, "min_tls_version") != "TLS1_2", "TLS 1.2"],
		[field(block(a, "network_rules"), "default_action") != "Deny", "public endpoint denies by default"],
		[field(block(a, "network_rules"), "bypass") != ["None"], "no trusted-services bypass"],
	]
	problem[0]
	msg := sprintf("%s: %s (D44)", [rc.address, problem[1]])
}

deny contains msg if {
	some rc in resources("azurerm_storage_container")
	not after(rc).container_access_type == "private"
	msg := sprintf("%s: private container (D44)", [rc.address])
}
