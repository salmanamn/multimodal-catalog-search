# The spoke (D40): every subnet has an NSG, the two delegated subnets are delegated to their services, the endpoint
# subnet answers the environment only, and nothing is peered.
package main

import rego.v1

delegations := {"snet-aca": "Microsoft.App/environments", "snet-apim": "Microsoft.Web/serverFarms"}

deny contains msg if {
	some rc in resources("azurerm_subnet")
	want := delegations[after(rc).name]
	got := {d.service_delegation[0].name | some d in object.get(after(rc), "delegation", [])}
	not got == {want}
	msg := sprintf("%s: delegated to %s only (D40)", [rc.address, want])
}

deny contains msg if {
	count(resources("azurerm_subnet_network_security_group_association")) != count(resources("azurerm_subnet"))
	msg := "every subnet has a network security group (D40)"
}

deny contains msg if {
	some rc in resources("azurerm_virtual_network_peering")
	msg := sprintf("%s: the spoke is not peered (D40)", [rc.address])
}

deny contains msg if {
	some rc in resources("azurerm_network_security_group")
	endswith(after(rc).name, "-pe")
	rules := {r.name | some r in after(rc).security_rule; r.direction == "Inbound"; r.access == "Deny"; r.source_address_prefix == "*"}
	count(rules) == 0
	msg := sprintf("%s: the endpoint subnet denies all other inbound traffic (D40)", [rc.address])
}
