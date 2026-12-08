# Cost estimate (D49): list prices for the M6 stack, never deployed (D1)

Prices: Azure Retail Prices API, USD, retrieved 2026-12-08 (15 meters, `cost/prices.json`). Usage: `cost/model.json`.
No free grants subtracted; reservations and savings plans not applied.

## evening: One lab evening: the stack up for 4 hours, tested, destroyed

| What | Meter | Quantity | Unit | Unit price | Cost |
|---|---|--:|---|--:|--:|
| API Management Standard v2 | apim-standard-v2-unit | 4 | hours | 0.9589 | 3.84 |
| ca-catalog-api vCPU, active | aca-vcpu-active | 14,400 | vCPU-seconds | 2.4e-05 | 0.35 |
| ca-catalog-api vCPU, idle | aca-vcpu-idle | 14,400 | vCPU-seconds | 3e-06 | 0.04 |
| ca-catalog-api memory, active | aca-memory-active | 28,800 | GiB-seconds | 3e-06 | 0.09 |
| ca-catalog-api memory, idle | aca-memory-idle | 28,800 | GiB-seconds | 3e-06 | 0.09 |
| ca-catalog-qdrant vCPU, active | aca-vcpu-active | 3,600 | vCPU-seconds | 2.4e-05 | 0.09 |
| ca-catalog-qdrant vCPU, idle | aca-vcpu-idle | 3,600 | vCPU-seconds | 3e-06 | 0.01 |
| ca-catalog-qdrant memory, active | aca-memory-active | 7,200 | GiB-seconds | 3e-06 | 0.02 |
| ca-catalog-qdrant memory, idle | aca-memory-idle | 7,200 | GiB-seconds | 3e-06 | 0.02 |
| caj-catalog-index vCPU (jobs are always active) | aca-vcpu-active | 1,200 | vCPU-seconds | 2.4e-05 | 0.03 |
| caj-catalog-index memory | aca-memory-active | 2,400 | GiB-seconds | 3e-06 | 0.01 |
| requests from APIM to the API | aca-requests | 0.02 | million requests | 0.4 | 0.01 |
| ACR Premium | acr-premium | 1 | days | 1.6666 | 1.67 |
| Key Vault operations | key-vault-operations | 0.1 | 10,000 operations | 0.0396 | 0.00 |
| the embeddings file in blob storage | blob-hot-lrs | 0.000274 | GB-months | 0.020275 | 0.00 |
| private endpoints (registry, vault, storage) | private-endpoint | 12 | hours | 0.01 | 0.12 |
| data through the private endpoints, in | private-endpoint-ingress | 6 | GB | 0.01 | 0.06 |
| data through the private endpoints, out | private-endpoint-egress | 6 | GB | 0.01 | 0.06 |
| private DNS zones | private-dns-zone | 4 | zone-months | 0.5 | 2.00 |
| logs into log-slz-platform | log-analytics-ingestion | 0.2 | GB | 3.29 | 0.66 |
| **total** | | | | | **9.15** |

Assumptions: hours 4, active_fraction 0.5, index_runs 2, index_minutes 10, requests 20000, key_vault_operations 1000, embeddings_gb 0.05, private_endpoint_gb 6, log_gb 0.2.
Left out: Container Apps environment management (aca-environment-management), 0.40 if it applied. Container Apps' billing page (read 2026-12-08) charges plan management only for Dedicated workload profiles or an environment with private endpoints or planned maintenance; this environment has none of them. The meter is new (2026-11-01): if it turns out to apply, add this line.

## month: One month always on, at the minimum replicas, light traffic

| What | Meter | Quantity | Unit | Unit price | Cost |
|---|---|--:|---|--:|--:|
| API Management Standard v2 | apim-standard-v2-unit | 730 | hours | 0.9589 | 700.00 |
| ca-catalog-api vCPU, active | aca-vcpu-active | 525,600 | vCPU-seconds | 2.4e-05 | 12.61 |
| ca-catalog-api vCPU, idle | aca-vcpu-idle | 4,730,400 | vCPU-seconds | 3e-06 | 14.19 |
| ca-catalog-api memory, active | aca-memory-active | 1,051,200 | GiB-seconds | 3e-06 | 3.15 |
| ca-catalog-api memory, idle | aca-memory-idle | 9,460,800 | GiB-seconds | 3e-06 | 28.38 |
| ca-catalog-qdrant vCPU, active | aca-vcpu-active | 131,400 | vCPU-seconds | 2.4e-05 | 3.15 |
| ca-catalog-qdrant vCPU, idle | aca-vcpu-idle | 1,182,600 | vCPU-seconds | 3e-06 | 3.55 |
| ca-catalog-qdrant memory, active | aca-memory-active | 262,800 | GiB-seconds | 3e-06 | 0.79 |
| ca-catalog-qdrant memory, idle | aca-memory-idle | 2,365,200 | GiB-seconds | 3e-06 | 7.10 |
| caj-catalog-index vCPU (jobs are always active) | aca-vcpu-active | 2,400 | vCPU-seconds | 2.4e-05 | 0.06 |
| caj-catalog-index memory | aca-memory-active | 4,800 | GiB-seconds | 3e-06 | 0.01 |
| requests from APIM to the API | aca-requests | 1 | million requests | 0.4 | 0.40 |
| ACR Premium | acr-premium | 31 | days | 1.6666 | 51.66 |
| Key Vault operations | key-vault-operations | 2 | 10,000 operations | 0.0396 | 0.08 |
| the embeddings file in blob storage | blob-hot-lrs | 0.05 | GB-months | 0.020275 | 0.00 |
| private endpoints (registry, vault, storage) | private-endpoint | 2,190 | hours | 0.01 | 21.90 |
| data through the private endpoints, in | private-endpoint-ingress | 12 | GB | 0.01 | 0.12 |
| data through the private endpoints, out | private-endpoint-egress | 12 | GB | 0.01 | 0.12 |
| private DNS zones | private-dns-zone | 4 | zone-months | 0.5 | 2.00 |
| logs into log-slz-platform | log-analytics-ingestion | 3 | GB | 3.29 | 9.87 |
| **total** | | | | | **859.15** |

Assumptions: hours 730, active_fraction 0.1, index_runs 4, index_minutes 10, requests 1000000, key_vault_operations 20000, embeddings_gb 0.05, private_endpoint_gb 12, log_gb 3.
Left out: Container Apps environment management (aca-environment-management), 73.00 if it applied. Container Apps' billing page (read 2026-12-08) charges plan management only for Dedicated workload profiles or an environment with private endpoints or planned maintenance; this environment has none of them. The meter is new (2026-11-01): if it turns out to apply, add this line.

## Summary

- evening: 9.15 USD
- month: 859.15 USD
- month by service: API Management 700.00, Azure Container Apps 73.40, Container Registry 51.66, Virtual Network Private Link 22.14, Log Analytics 9.87, Azure DNS 2.00, Key Vault 0.08, General Block Blob v2 0.00
- largest: API Management, 81 % of the month
- not priced: the environment's managed load balancer and outbound address, internet egress, Defender, Sentinel analytics on the extra logs

ESTIMATE DONE: 2 scenarios
