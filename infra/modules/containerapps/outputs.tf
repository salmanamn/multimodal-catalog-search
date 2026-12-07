output "environment_id" {
  value = azurerm_container_app_environment.this.id
}

# APIM's backend: the API's name in the environment's domain (resolved by the private zone above)
output "api_url" {
  value = "https://${azurerm_container_app.api.ingress[0].fqdn}"
}
