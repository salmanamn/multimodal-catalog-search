# Input: `terraform show -json <plan>` of the stack (D47). Every `deny` is one violation; Conftest fails on any.
# Rules read change.after (planned values). Values known only after apply (ids, the environment's domain) can't be
# checked here, which is why the stack builds role scopes, secret ids and image references from names (D43).
# No net.cidr_* builtins: the unit tests evaluate these files with regopy, which lacks them.
package main

import rego.v1

# Every resource of a type that will exist after apply (create, update or unchanged).
resources(type) := [rc |
	some rc in input.resource_changes
	rc.type == type
	rc.change.after != null
]

after(rc) := rc.change.after

# Project 1's central workspace: every diagnostic setting sends there.
platform_workspace := "/resourceGroups/rg-slz-platform/providers/Microsoft.OperationalInsights/workspaces/log-slz-platform"

is_platform_workspace(id) if {
	is_string(id)
	endswith(id, platform_workspace)
}

# Resources whose module (or a module below it) holds a resource of `type`.
in_module_with(rc, type) if {
	some other in resources(type)
	startswith(other.address, sprintf("%s.", [rc.module_address]))
}

# A block that azurerm plans as a list of one object; empty object when absent.
block(obj, name) := obj[name][0] if {
	is_array(obj[name])
	count(obj[name]) > 0
} else := {}

# The workloads: Container Apps and Container Apps jobs.
workloads := array.concat(resources("azurerm_container_app"), resources("azurerm_container_app_job"))

# Every container of a workload, init containers included.
containers(rc) := [c |
	some kind in ["container", "init_container"]
	some c in object.get(block(after(rc), "template"), kind, [])
]

# A digest-pinned image in an Azure container registry, never the all-zero placeholder.
pinned_image(image) if {
	regex.match(`^[a-z0-9]{5,50}\.azurecr\.io/[a-z0-9][a-z0-9/._-]*@sha256:[0-9a-f]{64}$`, image)
	not endswith(image, "@sha256:0000000000000000000000000000000000000000000000000000000000000000")
}

# An attribute's planned value, null when it is absent (a missing block must not make a check vanish)
field(obj, name) := object.get(obj, name, null)

nonempty(value) if {
	is_string(value)
	value != ""
}
