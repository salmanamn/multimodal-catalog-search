# API Management (D46): Standard v2 integrated with the spoke, one API with the three operations of the gateway
# contract, a subscription key, the policy files that carry the contract.
package main

import rego.v1

operations := {"POST /search/text", "POST /search/image", "GET /items/{item_id}/similar"}

deny contains msg if {
	some rc in resources("azurerm_api_management")
	not startswith(after(rc).sku_name, "StandardV2_")
	msg := sprintf("%s: Standard v2 (D46)", [rc.address])
}

deny contains msg if {
	some rc in resources("azurerm_api_management")
	not after(rc).virtual_network_type == "External"
	msg := sprintf("%s: outbound VNet integration (virtual_network_type External, D46)", [rc.address])
}

deny contains msg if {
	some rc in resources("azurerm_api_management_api")
	a := after(rc)
	some problem in [
		[field(a, "subscription_required") != true, "a subscription key"],
		[field(a, "protocols") != ["https"], "HTTPS only"],
		[field(a, "path") != "v1", "the path v1"],
	]
	problem[0]
	msg := sprintf("%s: %s (D46)", [rc.address, problem[1]])
}

deny contains msg if {
	got := {sprintf("%s %s", [after(rc).method, after(rc).url_template]) | some rc in resources("azurerm_api_management_api_operation")}
	got != operations
	# concat, not sprintf: regopy (the unit tests) quotes a computed string that sprintf inserts
	msg := concat("", ["the API's operations are ", concat(", ", sort(operations)), ", not ", concat(", ", sort(got)), " (D37, D46)"])
}

# The policies are the module's files: each must carry its part of the contract (test_apim_parity.py checks the rest).
# Each part is a regular expression without quote characters (regopy, which the unit tests use, mishandles them).
policy_parts := {
	"azurerm_api_management_policy": ["<on-error>", "SubscriptionKeyInvalid", "X-Request-Id"],
	"azurerm_api_management_api_policy": ["<rate-limit-by-key", `Ocp-Apim-Subscription-Key. exists-action=.delete`, "2162688"],
	"azurerm_api_management_api_operation_policy": ["MatchedParameters"],
}

deny contains msg if {
	some type, parts in policy_parts
	count(resources(type)) != 1
	msg := sprintf("exactly one %s (D46)", [type])
}

deny contains msg if {
	some type, parts in policy_parts
	some rc in resources(type)
	some part in parts
	not regex.match(part, after(rc).xml_content)
	msg := sprintf("%s: the policy lacks %s (D46)", [rc.address, part])
}

deny contains msg if {
	some rc in resources("azurerm_api_management_subscription")
	not after(rc).allow_tracing == false
	msg := sprintf("%s: no tracing (it would show requests and keys, D46)", [rc.address])
}

deny contains msg if {
	some rc in resources("azurerm_api_management_product")
	not after(rc).approval_required == true
	msg := sprintf("%s: subscriptions need approval (D46)", [rc.address])
}
