terraform {
  required_version = ">= 1.9.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.81"
    }
  }

  # No backend and no state key: this root is validated and scanned, never planned or applied (D1). A deployment
  # would add Project 1's state account as its backend (with a backend.hcl), its federated credentials and a deploy
  # workflow, as Projects 3 to 7 did.
}

# Real Azure, as it would be configured. No emulator settings here: in particular NEVER skip_import_check_on_create_...
provider "azurerm" {
  subscription_id = var.subscription_id

  resource_provider_registrations = "none"
  resource_providers_to_register = [
    "Microsoft.ApiManagement",
    "Microsoft.App",
    "Microsoft.Authorization",
    "Microsoft.ContainerRegistry",
    "Microsoft.Insights",
    "Microsoft.KeyVault",
    "Microsoft.ManagedIdentity",
    "Microsoft.Network",
    "Microsoft.OperationalInsights",
    "Microsoft.Storage",
  ]

  features {
    resource_group {
      prevent_deletion_if_contains_resources = true
    }

    key_vault {
      purge_soft_delete_on_destroy = false # purge protection is on (D43)
    }

    api_management {
      purge_soft_delete_on_destroy = true # a soft-deleted service keeps its name for 48 h otherwise
    }

    storage {
      data_plane_available = false # the account's public endpoint denies the runner: containers go through ARM (D44)
    }
  }
}
