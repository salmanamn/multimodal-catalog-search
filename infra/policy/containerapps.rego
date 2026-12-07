# The Container Apps side (D42, D45): an internal environment, digest-pinned images from the registry, identities and
# Key Vault references instead of passwords, the API reachable from APIM's subnet only, Qdrant a single replica.
package main

import rego.v1

deny contains msg if {
	some rc in resources("azurerm_container_app_environment")
	not after(rc).internal_load_balancer_enabled == true
	msg := sprintf("%s: the environment must be internal (D42)", [rc.address])
}

deny contains msg if {
	some rc in resources("azurerm_container_app_environment")
	not after(rc).logs_destination == "azure-monitor"
	msg := sprintf("%s: logs go through azure-monitor and a diagnostic setting, not the workspace's shared key (D42)", [rc.address])
}

deny contains msg if {
	some rc in resources("azurerm_container_app_environment")
	not after(rc).mutual_tls_enabled == true
	msg := sprintf("%s: mTLS between the apps (D42)", [rc.address])
}

# Azure Files mounts need the storage account's key (SMB); the stack uses none (D44)
deny contains msg if {
	some rc in resources("azurerm_container_app_environment_storage")
	msg := sprintf("%s: no Azure Files storage in the environment (D44)", [rc.address])
}

deny contains msg if {
	some rc in workloads
	some c in containers(rc)
	not pinned_image(c.image)
	msg := sprintf("%s: container %s must use an image from the registry by digest, not %s (D41)", [rc.address, c.name, c.image])
}

# Every image comes from the registry the workload pulls from with its identity.
deny contains msg if {
	some rc in workloads
	some c in containers(rc)
	pinned_image(c.image)
	servers := {r.server | some r in object.get(after(rc), "registry", [])}
	not split(c.image, "/")[0] in servers
	msg := sprintf("%s: container %s pulls from a registry the workload has no identity for (D43)", [rc.address, c.name])
}

deny contains msg if {
	some rc in workloads
	not block(after(rc), "identity").type == "UserAssigned"
	msg := sprintf("%s: a user-assigned identity only (D43)", [rc.address])
}

deny contains msg if {
	some rc in workloads
	some r in object.get(after(rc), "registry", [])
	some field in ["username", "password_secret_name"]
	nonempty(object.get(r, field, ""))
	msg := sprintf("%s: the registry is reached with the identity, never a %s (D43)", [rc.address, field])
}

deny contains msg if {
	some rc in workloads
	some s in object.get(after(rc), "secret", [])
	not startswith(object.get(s, "key_vault_secret_id", ""), "https://kv-catalog-")
	msg := sprintf("%s: secret %s must be a reference to the stack's vault (D43)", [rc.address, s.name])
}

deny contains msg if {
	some rc in workloads
	some s in object.get(after(rc), "secret", [])
	nonempty(object.get(s, "value", ""))
	msg := sprintf("%s: secret %s has a value in the configuration; reference the vault (D43)", [rc.address, s.name])
}

# A key or password in a plain environment variable
deny contains msg if {
	some rc in workloads
	some c in containers(rc)
	some e in object.get(c, "env", [])
	regex.match(`(KEY|SECRET|PASSWORD|TOKEN)`, upper(e.name))
	nonempty(object.get(e, "value", ""))
	msg := sprintf("%s: %s is set in plain text; use a secret reference (D43)", [rc.address, e.name])
}

# An app reachable from the VNet accepts APIM's subnet only, over HTTPS.
apim_prefixes := {p |
	some rc in resources("azurerm_subnet")
	after(rc).name == "snet-apim"
	some p in after(rc).address_prefixes
}

deny contains msg if {
	some rc in resources("azurerm_container_app")
	ingress := block(after(rc), "ingress")
	ingress.external_enabled == true
	ranges := {r.ip_address_range | some r in object.get(ingress, "ip_security_restriction", []); r.action == "Allow"}
	not ranges == apim_prefixes
	# concat, not sprintf: regopy (the unit tests) quotes a computed string that sprintf inserts
	msg := concat("", [rc.address, ": a VNet-facing app allows APIM's subnet ", concat(", ", sort(apim_prefixes)), " only, not ", concat(", ", sort(ranges)), " (D42)"])
}

deny contains msg if {
	some rc in resources("azurerm_container_app")
	ingress := block(after(rc), "ingress")
	ingress.external_enabled == true
	not ingress.allow_insecure_connections == false
	msg := sprintf("%s: a VNet-facing app takes HTTPS only (D42)", [rc.address])
}

# Qdrant: the environment only, one replica (D45)
qdrant_apps := [rc |
	some rc in resources("azurerm_container_app")
	block(after(rc), "ingress").target_port == 6333
]

deny contains msg if {
	count(qdrant_apps) != 1
	msg := sprintf("exactly one Qdrant app (target port 6333), found %d (D45)", [count(qdrant_apps)])
}

deny contains msg if {
	some rc in qdrant_apps
	not block(after(rc), "ingress").external_enabled == false
	msg := sprintf("%s: Qdrant is reachable from inside the environment only (D45)", [rc.address])
}

deny contains msg if {
	some rc in qdrant_apps
	template := block(after(rc), "template")
	not [template.min_replicas, template.max_replicas] == [1, 1]
	msg := sprintf("%s: Qdrant runs exactly one replica (D45)", [rc.address])
}

# The API never scales to zero: loading the model takes minutes (D42)
deny contains msg if {
	some rc in resources("azurerm_container_app")
	block(after(rc), "ingress").target_port == 8000
	not block(after(rc), "template").min_replicas >= 1
	msg := sprintf("%s: the API keeps at least one replica (D42)", [rc.address])
}
