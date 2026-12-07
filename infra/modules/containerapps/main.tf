# The Container Apps side (D42): one internal environment (workload profiles, Consumption) in the spoke, the search
# API and Qdrant as apps, the index job. Images by digest from the registry, pulled with each workload's identity;
# Qdrant's keys as Key Vault references read with the same identity; no password anywhere.
terraform {
  required_providers {
    azurerm = { source = "hashicorp/azurerm" }
  }
}

locals {
  registry = "${var.registry_name}.azurecr.io"
  # Versionless secret ids built from the vault's name: known at plan time, so the gate can check every reference
  # (D43), and a new secret version is picked up by the next revision without a Terraform change.
  vault_secrets = "https://${var.vault_name}.vault.azure.net/secrets"
  # Inside the environment an app is reached by its name on port 80 (its ingress), never on its target port. The
  # port must be written: qdrant-client adds 6333 to a URL without one (D42).
  qdrant_url = "http://${var.names.qdrant}:80"
}

resource "azurerm_container_app_environment" "this" {
  name                           = var.names.environment
  location                       = var.location
  resource_group_name            = var.resource_group_name
  infrastructure_subnet_id       = var.subnet_id
  internal_load_balancer_enabled = true # no public address: APIM reaches the API over the VNet (D42)
  mutual_tls_enabled             = true # traffic between the apps is encrypted (the API to Qdrant, the job to Qdrant)
  # Logs through Azure Monitor and the diagnostic setting below. `log-analytics` would make azurerm read the
  # workspace's shared key (listKeys on log-slz-platform, Project 2's SLZ-003 territory).
  logs_destination = "azure-monitor"

  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }

  tags = var.tags
}

resource "azurerm_monitor_diagnostic_setting" "environment" {
  name                       = "diag-to-law"
  target_resource_id         = azurerm_container_app_environment.this.id
  log_analytics_workspace_id = var.log_analytics_workspace_id

  enabled_log {
    category_group = "allLogs"
  }
}

# An internal environment's names resolve only through a private zone named after its default domain, pointing every
# app at the environment's internal load balancer. Linked to the spoke, so APIM's outbound integration finds the API.
resource "azurerm_private_dns_zone" "environment" {
  name                = azurerm_container_app_environment.this.default_domain
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_private_dns_a_record" "apps" {
  name                = "*"
  zone_name           = azurerm_private_dns_zone.environment.name
  resource_group_name = var.resource_group_name
  ttl                 = 300
  records             = [azurerm_container_app_environment.this.static_ip_address]
}

resource "azurerm_private_dns_zone_virtual_network_link" "environment" {
  name                  = "link-environment"
  resource_group_name   = var.resource_group_name
  private_dns_zone_name = azurerm_private_dns_zone.environment.name
  virtual_network_id    = var.vnet_id
  registration_enabled  = false
  tags                  = var.tags
}

# Qdrant (D45): one replica, never more (a second replica would be a second, empty database), storage on the
# replica's own disk. A restart empties it: the index job loads it again, and the API's /readyz stays red until then.
# Reachable only from inside the environment.
resource "azurerm_container_app" "qdrant" {
  name                         = var.names.qdrant
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.this.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  max_inactive_revisions       = 1

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identities.qdrant.id]
  }

  registry {
    server   = local.registry
    identity = var.identities.qdrant.id
  }

  secret {
    name                = "qdrant-api-key"
    identity            = var.identities.qdrant.id
    key_vault_secret_id = "${local.vault_secrets}/qdrant-api-key"
  }

  secret {
    name                = "qdrant-read-only-api-key"
    identity            = var.identities.qdrant.id
    key_vault_secret_id = "${local.vault_secrets}/qdrant-read-only-api-key"
  }

  ingress {
    external_enabled           = false # the environment only: the API and the index job
    target_port                = 6333
    transport                  = "http"
    allow_insecure_connections = true # plain HTTP inside the environment, encrypted by its mTLS

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 1
    max_replicas = 1

    container {
      name   = "qdrant"
      image  = var.images.qdrant
      cpu    = 0.5
      memory = "1Gi"

      env {
        name        = "QDRANT__SERVICE__API_KEY"
        secret_name = "qdrant-api-key"
      }
      env {
        name        = "QDRANT__SERVICE__READ_ONLY_API_KEY"
        secret_name = "qdrant-read-only-api-key"
      }
      env {
        name  = "QDRANT__TELEMETRY_DISABLED"
        value = "true"
      }

      volume_mounts {
        name = "storage"
        path = "/qdrant/storage"
      }

      readiness_probe {
        transport = "HTTP"
        port      = 6333
        path      = "/readyz"
      }

      liveness_probe {
        transport = "HTTP"
        port      = 6333
        path      = "/livez"
      }
    }

    volume {
      name         = "storage"
      storage_type = "EmptyDir"
    }
  }

  tags = var.tags
}

# The search API (D42): the M5 image, the model baked in. Reachable from the VNet, but its ingress accepts APIM's
# subnet only; Qdrant's read-only key (D36).
resource "azurerm_container_app" "api" {
  name                         = var.names.api
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.this.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  max_inactive_revisions       = 1

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identities.api.id]
  }

  registry {
    server   = local.registry
    identity = var.identities.api.id
  }

  secret {
    name                = "qdrant-read-only-api-key"
    identity            = var.identities.api.id
    key_vault_secret_id = "${local.vault_secrets}/qdrant-read-only-api-key"
  }

  ingress {
    external_enabled           = true # the VNet (the environment is internal), restricted below to APIM
    target_port                = 8000
    transport                  = "http"
    allow_insecure_connections = false

    ip_security_restriction {
      name             = "apim-only"
      description      = "API Management's integration subnet (D42)"
      action           = "Allow"
      ip_address_range = var.apim_subnet_prefix
    }

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 1 # loading the model takes minutes: never scale to zero
    max_replicas = 3

    http_scale_rule {
      name                = "concurrent-requests"
      concurrent_requests = "10"
    }

    container {
      name   = "api"
      image  = var.images.api
      cpu    = 2.0
      memory = "4Gi"

      env {
        name  = "QDRANT_URL"
        value = local.qdrant_url
      }
      env {
        name        = "QDRANT_API_KEY"
        secret_name = "qdrant-read-only-api-key"
      }
      env {
        name  = "ENCODER_THREADS"
        value = "2"
      }

      # The model is checked and loaded before /healthz answers: up to 60 + 30 x 10 s (M5 measured more than 120 s)
      startup_probe {
        transport               = "HTTP"
        port                    = 8000
        path                    = "/healthz"
        initial_delay           = 60
        interval_seconds        = 10
        timeout                 = 5
        failure_count_threshold = 30
      }

      readiness_probe {
        transport               = "HTTP"
        port                    = 8000
        path                    = "/readyz"
        interval_seconds        = 10
        timeout                 = 5
        failure_count_threshold = 3
        success_count_threshold = 1
      }

      liveness_probe {
        transport               = "HTTP"
        port                    = 8000
        path                    = "/healthz"
        interval_seconds        = 30
        timeout                 = 5
        failure_count_threshold = 3
      }
    }
  }

  tags = var.tags
}

# The index job (D44): started by hand after an upload or a Qdrant restart. The init container (the same image)
# fetches <model>.npz and its .sha256 from the embeddings container with the job's identity into a volume the two
# containers share; then index_catalog.py checks the digest and loads Qdrant with the read-write key (D35).
resource "azurerm_container_app_job" "index" {
  name                         = var.names.index_job
  location                     = var.location
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.this.id
  workload_profile_name        = "Consumption"
  replica_timeout_in_seconds   = 1800
  replica_retry_limit          = 1

  manual_trigger_config {
    parallelism              = 1
    replica_completion_count = 1
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identities.index.id]
  }

  registry {
    server   = local.registry
    identity = var.identities.index.id
  }

  secret {
    name                = "qdrant-api-key"
    identity            = var.identities.index.id
    key_vault_secret_id = "${local.vault_secrets}/qdrant-api-key"
  }

  template {
    init_container {
      name    = "fetch-embeddings"
      image   = var.images.api
      cpu     = 0.25
      memory  = "0.5Gi"
      command = ["python", "scripts/fetch_embeddings.py"]

      env {
        name  = "EMBEDDINGS_URL"
        value = var.embeddings_url
      }
      env {
        name  = "AZURE_CLIENT_ID"
        value = var.identities.index.client_id
      }

      volume_mounts {
        name = "embeddings"
        path = "/app/data/embeddings"
      }
    }

    container {
      name    = "index"
      image   = var.images.api
      cpu     = 0.75
      memory  = "1.5Gi"
      command = ["python", "scripts/index_catalog.py"]

      env {
        name  = "QDRANT_URL"
        value = local.qdrant_url
      }
      env {
        name        = "QDRANT_API_KEY"
        secret_name = "qdrant-api-key"
      }

      volume_mounts {
        name = "embeddings"
        path = "/app/data/embeddings"
      }
    }

    volume {
      name         = "embeddings"
      storage_type = "EmptyDir"
    }
  }

  tags = var.tags
}
