"""Retail Prices API items for the cost model's meters (D49), as the API returned them on 2026-12-08 (copied field by
field), plus the decoys a meter id also matches: another product, another region, another tier, a DevTest price.
The tests price the model from these; the committed cost/prices.json is the laptop's own snapshot."""

# fmt: off
REAL = [
    # (key, region, product, sku, meter, unit, tier, price, meter id)
    ("apim-standard-v2-unit", "uaenorth", "API Management", "Standard v2", "Standard v2 Unit", "1 Hour", 0, 0.9589, "62c11c73-f7d7-51b9-876c-8a4adf833b66"),
    ("aca-vcpu-active", "uaenorth", "Azure Container Apps", "Standard", "Standard vCPU Active Usage", "1 Second", 0, 2.4e-05, "d2191e5e-2ff2-59e9-817a-6e93627e00a7"),
    ("aca-vcpu-idle", "uaenorth", "Azure Container Apps", "Standard", "Standard vCPU Idle Usage", "1 Second", 0, 3e-06, "015d451d-f862-5f6c-bf22-17bf3e281202"),
    ("aca-memory-active", "uaenorth", "Azure Container Apps", "Standard", "Standard Memory Active Usage", "1 GiB Second", 0, 3e-06, "0a11436e-974f-5df8-a548-f480edae045d"),
    ("aca-memory-idle", "uaenorth", "Azure Container Apps", "Standard", "Standard Memory Idle Usage", "1 GiB Second", 0, 3e-06, "6271680b-671c-5715-8063-629537f93015"),
    ("aca-requests", "uaenorth", "Azure Container Apps", "Standard", "Standard Requests", "1M", 0, 0.4, "bc8153f0-5887-5d8d-bf3d-239af9fe81d4"),
    ("aca-environment-management", "uaenorth", "Azure Container Apps", "Environment", "Environment Management Hour", "1 Hour", 0, 0.1, "6f0186da-b43a-5c32-a245-184a4e61bb94"),
    ("acr-premium", "uaenorth", "Container Registry", "Premium", "Premium Registry Unit", "1/Day", 0, 1.6666, "2f8e1105-47d0-4105-a934-b2175c766a71"),
    ("key-vault-operations", "uaenorth", "Key Vault", "Standard", "Operations", "10K", 0, 0.0396, "f552e9fa-cee9-5503-aa18-607d070be0ae"),
    ("blob-hot-lrs", "uaenorth", "General Block Blob v2", "Hot LRS", "Hot LRS Data Stored", "1 GB/Month", 0, 0.020275, "3d4e98c6-c66b-4d72-8f88-b3b95833a03c"),
    ("private-endpoint", "Global", "Virtual Network Private Link", "Standard", "Standard Private Endpoint", "1 Hour", 0, 0.01, "e6ab7238-e433-4fe0-a2b2-2b2564df2cdb"),
    ("private-endpoint-ingress", "Global", "Virtual Network Private Link", "Standard", "Standard Data Processed - Ingress", "1 GB", 0, 0.01, "10caa28b-6479-4852-9eb7-610870cb6417"),
    ("private-endpoint-egress", "Global", "Virtual Network Private Link", "Standard", "Standard Data Processed - Egress", "1 GB", 0, 0.01, "e7f162f6-7cb8-4cea-ad4f-12cdb5dda25b"),
    ("private-dns-zone", "", "Azure DNS", "Private", "Private Zone", "1", 0, 0.5, "0b608a26-f611-4232-8192-ce81b6b57194"),
    ("log-analytics-ingestion", "uaenorth", "Log Analytics", "Analytics Logs", "Analytics Logs Data Ingestion", "1 GB", 5, 3.29, "eac1a457-992c-4542-b40b-4b3d18a364c6"),
]
# fmt: on


def item(region, product, sku, meter, unit, tier, price, meter_id, kind="Consumption") -> dict:
    return {
        "armRegionName": region,
        "productName": product,
        "skuName": sku,
        "meterName": meter,
        "unitOfMeasure": unit,
        "tierMinimumUnits": float(tier),
        "retailPrice": price,
        "meterId": meter_id,
        "type": kind,
        "effectiveStartDate": "2024-03-01T00:00:00Z",
    }


def items_for(meter_id: str) -> list[dict]:
    """What the API answers for one meter id: the real item and every decoy the API lists under the same id."""
    out = []
    for _, region, product, sku, meter, unit, tier, price, mid in REAL:
        if mid != meter_id:
            continue
        out.append(item(region, product, sku, meter, unit, tier, price, mid))
        out.append(item(region, product, sku, meter, unit, tier, price * 0.7, mid, kind="DevTestConsumption"))
        out.append(item("Zone 1" if region == "" else "uaecentral", product, sku, meter, unit, tier, price, mid))
    if meter_id == "3d4e98c6-c66b-4d72-8f88-b3b95833a03c":  # the same meter id under the classic blob account
        out.append(item("uaenorth", "Blob Storage", "Hot LRS", "Hot LRS Data Stored", "1 GB/Month", 0, 0.02, meter_id))
        out.append(
            item(
                "uaenorth",
                "General Block Blob v2",
                "Hot LRS",
                "Hot LRS Data Stored",
                "1 GB/Month",
                51200,
                0.019464,
                meter_id,
            )
        )
    if meter_id == "eac1a457-992c-4542-b40b-4b3d18a364c6":  # the first 5 GB a month are free per billing account
        out.append(
            item(
                "uaenorth", "Log Analytics", "Analytics Logs", "Analytics Logs Data Ingestion", "1 GB", 0, 0.0, meter_id
            )
        )
    if meter_id == "0b608a26-f611-4232-8192-ce81b6b57194":  # zones beyond 25 are cheaper
        out.append(item("", "Azure DNS", "Private", "Private Zone", "1", 25, 0.1, meter_id))
    return out


def snapshot() -> dict:
    """A cost/prices.json as `cost_estimate.py snapshot` writes it, from the real items."""
    prices = {}
    for key, region, product, sku, meter, unit, tier, price, mid in REAL:
        prices[key] = {
            "meter_id": mid,
            "region": region,
            "product": product,
            "sku": sku,
            "meter": meter,
            "unit": unit,
            "tier": tier,
            "price": price,
            "effective_start": "2024-03-01T00:00:00Z",
        }
    return {
        "retrieved": "2026-12-08",
        "currency": "USD",
        "source": "https://prices.azure.com/api/retail/prices",
        "prices": prices,
    }
