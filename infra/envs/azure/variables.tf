variable "subscription_id" {
  type = string
}

variable "operator_object_id" {
  type        = string
  description = "az ad signed-in-user show --query id -o tsv"
}

variable "operator_ip_ranges" {
  type        = list(string)
  description = "Your public address as a /32 (curl -s https://api.ipify.org)."
}

variable "publisher_email" {
  type = string
}

variable "api_digest" {
  type        = string
  description = "The API image's digest after docker push to the registry."
}
