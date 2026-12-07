output "vnet_id" {
  value = azurerm_virtual_network.this.id
}

output "aca_subnet_id" {
  value = azurerm_subnet.aca.id
}

output "apim_subnet_id" {
  value = azurerm_subnet.apim.id
}

output "pe_subnet_id" {
  value = azurerm_subnet.pe.id
}

# Known at plan time (cut from the input): the API's ingress allows this range only (D42)
output "apim_subnet_prefix" {
  value = cidrsubnet(var.address_space, 3, 1)
}

output "dns_zone_ids" {
  value = { for key, zone in azurerm_private_dns_zone.this : key => zone.id }
}
