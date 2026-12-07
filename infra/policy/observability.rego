# Diagnostics into Project 1's workspace (D47).
package main

import rego.v1

with_diagnostics := {
	"azurerm_container_app_environment",
	"azurerm_api_management",
	"azurerm_container_registry",
	"azurerm_key_vault",
	"azurerm_storage_account",
}

deny contains msg if {
	some type in with_diagnostics
	some rc in resources(type)
	not in_module_with(rc, "azurerm_monitor_diagnostic_setting")
	msg := sprintf("%s: no diagnostic setting in its module (D47)", [rc.address])
}

deny contains msg if {
	some rc in resources("azurerm_monitor_diagnostic_setting")
	not is_platform_workspace(after(rc).log_analytics_workspace_id)
	msg := sprintf("%s: diagnostics go to log-slz-platform (D47)", [rc.address])
}
