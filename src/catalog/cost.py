"""The cost estimate (D49): Azure retail prices for the stack's meters, times the usage of two scenarios.

cost/model.json names each meter (its meter id, region, product, SKU, meter name, unit and price tier) and the
stack's sizing (equal to the Terraform: a unit test compares) and the scenarios' usage assumptions.
cost/prices.json is the snapshot `scripts/cost_estimate.py snapshot` took from the Retail Prices API: one price per
meter, checked against the model. Nothing here talks to Azure; nothing is deployed (D1).

Rules: list prices in USD, no free grants subtracted (Container Apps' monthly grant and Log Analytics' first 5 GB
belong to the subscription and the billing account, which other stacks share), billed units as Azure bills them
(a registry by the started day, a private DNS zone by the month).
"""

import json
import math
from dataclasses import dataclass
from pathlib import Path

from catalog import ROOT

MODEL = ROOT / "cost" / "model.json"
PRICES = ROOT / "cost" / "prices.json"
SECONDS_PER_HOUR = 3600
# What the quantity of each unit of measure counts (the Retail Prices API's unitOfMeasure)
UNITS = {
    "1 Hour": "hours",
    "1 Second": "vCPU-seconds",
    "1 GiB Second": "GiB-seconds",
    "1M": "million requests",
    "1/Day": "days",
    "10K": "10,000 operations",
    "1 GB/Month": "GB-months",
    "1 GB": "GB",
    "1": "zone-months",
}
# Priced and shown, never added to a total, with the reason (D49)
EXCLUDED = {
    "aca-environment-management": (
        "Container Apps' billing page (read 2026-12-08) charges plan management only for Dedicated workload profiles "
        "or an environment with private endpoints or planned maintenance; this environment has none of them. The "
        "meter is new (2026-11-01): if it turns out to apply, add this line."
    ),
}


class CostError(Exception):
    pass


@dataclass(frozen=True)
class Line:
    what: str
    meter: str
    quantity: float
    unit: str
    price: float

    @property
    def cost(self) -> float:
        return self.quantity * self.price


def load_model(path: Path | None = None) -> dict:
    model = json.loads((path or MODEL).read_text(encoding="utf-8"))
    for key, meter in model["meters"].items():
        if meter["unit"] not in UNITS:
            raise CostError(f"{key}: unit {meter['unit']!r} is not one this model knows")
    return model


def load_prices(path: Path | None = None) -> dict:
    return json.loads((path or PRICES).read_text(encoding="utf-8"))


def select(spec: dict, items: list[dict]) -> dict:
    """The one Retail Prices API item for a meter: its id, region, product, SKU, name, a Consumption price, the tier.
    Anything else (none, or more than one) is an error: a price is never guessed."""
    found = [
        item
        for item in items
        if item.get("meterId") == spec["meter_id"]
        and item.get("armRegionName") == spec["region"]
        and item.get("productName") == spec["product"]
        and item.get("skuName") == spec["sku"]
        and item.get("meterName") == spec["meter"]
        and item.get("type") == "Consumption"
        and float(item.get("tierMinimumUnits", -1)) == float(spec["tier"])
    ]
    if len(found) != 1:
        raise CostError(f"{spec['meter']} ({spec['region'] or 'no region'}): {len(found)} prices match, expected 1")
    [item] = found
    if item.get("unitOfMeasure") != spec["unit"]:
        raise CostError(
            f"{spec['meter']}: priced per {item.get('unitOfMeasure')!r}, the model expects {spec['unit']!r}"
        )
    price = item.get("retailPrice")
    if not isinstance(price, int | float) or price < 0:
        raise CostError(f"{spec['meter']}: no usable price ({price!r})")
    return item


def price_of(model: dict, prices: dict, key: str) -> float:
    """The snapshot's price for a model meter, checked against the model's description of it."""
    spec = model["meters"][key]
    entry = prices["prices"].get(key)
    if entry is None:
        raise CostError(f"{key}: not in the price snapshot (run: scripts/cost_estimate.py snapshot)")
    for field, value in (("meter_id", spec["meter_id"]), ("unit", spec["unit"]), ("tier", spec["tier"])):
        if entry.get(field) != value:
            raise CostError(f"{key}: the snapshot's {field} is {entry.get(field)!r}, the model's {value!r}")
    return float(entry["price"])


def usage(model: dict, scenario: dict) -> list[tuple[str, str, float]]:
    """(what, meter, quantity) for one scenario, in each meter's own unit."""
    sizing, hours = model["sizing"], float(scenario["hours"])
    active = float(scenario["active_fraction"])
    if not 0 <= active <= 1:
        raise CostError(f"active_fraction {active} is not between 0 and 1")
    seconds = hours * SECONDS_PER_HOUR
    lines = [("API Management Standard v2", "apim-standard-v2-unit", sizing["apim_units"] * hours)]
    for app in ("api", "qdrant"):
        size = sizing[app]
        replica_seconds = size["min_replicas"] * seconds
        name = f"ca-catalog-{app}"
        lines += [
            (f"{name} vCPU, active", "aca-vcpu-active", size["cpu"] * replica_seconds * active),
            (f"{name} vCPU, idle", "aca-vcpu-idle", size["cpu"] * replica_seconds * (1 - active)),
            (f"{name} memory, active", "aca-memory-active", size["memory_gib"] * replica_seconds * active),
            (f"{name} memory, idle", "aca-memory-idle", size["memory_gib"] * replica_seconds * (1 - active)),
        ]
    job_seconds = scenario["index_runs"] * scenario["index_minutes"] * 60
    job = sizing["index_job"]
    lines += [
        ("caj-catalog-index vCPU (jobs are always active)", "aca-vcpu-active", job["cpu"] * job_seconds),
        ("caj-catalog-index memory", "aca-memory-active", job["memory_gib"] * job_seconds),
        ("requests from APIM to the API", "aca-requests", scenario["requests"] / 1_000_000),
        ("Container Apps environment management", "aca-environment-management", hours),
        # a registry is billed by the day: a started day counts whole
        ("ACR Premium", "acr-premium", sizing["registries"] * math.ceil(hours / 24)),
        ("Key Vault operations", "key-vault-operations", scenario["key_vault_operations"] / 10_000),
        (
            "the embeddings file in blob storage",
            "blob-hot-lrs",
            scenario["embeddings_gb"] * hours / model["hours_per_month"],
        ),
        ("private endpoints (registry, vault, storage)", "private-endpoint", sizing["private_endpoints"] * hours),
        ("data through the private endpoints, in", "private-endpoint-ingress", scenario["private_endpoint_gb"]),
        ("data through the private endpoints, out", "private-endpoint-egress", scenario["private_endpoint_gb"]),
        # a hosted zone is billed by the month: an evening pays one (the conservative reading)
        (
            "private DNS zones",
            "private-dns-zone",
            sizing["private_dns_zones"] * max(1, hours // model["hours_per_month"]),
        ),
        ("logs into log-slz-platform", "log-analytics-ingestion", scenario["log_gb"]),
    ]
    return lines


def estimate(model: dict, prices: dict, name: str) -> tuple[list[Line], list[tuple[Line, str]]]:
    """The scenario's priced lines, and the lines priced but left out of its total with their reason."""
    counted, excluded = [], []
    for what, key, quantity in usage(model, model["scenarios"][name]):
        line = Line(what, key, quantity, model["meters"][key]["unit"], price_of(model, prices, key))
        if key in EXCLUDED:
            excluded.append((line, EXCLUDED[key]))
        else:
            counted.append(line)
    return counted, excluded


def total(lines: list[Line]) -> float:
    return sum(line.cost for line in lines)


def by_service(model: dict, lines: list[Line]) -> dict[str, float]:
    """Cost per product (the Retail Prices API's productName), largest first."""
    groups: dict[str, float] = {}
    for line in lines:
        service = model["meters"][line.meter]["product"]
        groups[service] = groups.get(service, 0.0) + line.cost
    return dict(sorted(groups.items(), key=lambda kv: -kv[1]))


def _quantity(value: float) -> str:
    return f"{value:,.0f}" if value >= 100 else f"{value:,.4g}"


def render(model: dict, prices: dict) -> str:
    """The evidence file (docs/evidence/m7-cost.md): every line, both totals, what dominates, what is left out."""
    out = [
        "# Cost estimate (D49): list prices for the M6 stack, never deployed (D1)",
        "",
        f"Prices: Azure Retail Prices API, {model['currency']}, retrieved {prices['retrieved']} "
        f"({len(prices['prices'])} meters, `cost/prices.json`). Usage: `cost/model.json`.",
        "No free grants subtracted; reservations and savings plans not applied.",
    ]
    summary = {}
    for name, scenario in model["scenarios"].items():
        counted, excluded = estimate(model, prices, name)
        amount = total(counted)
        summary[name] = (scenario["title"], amount, counted)
        out += ["", f"## {name}: {scenario['title']}", ""]
        out += ["| What | Meter | Quantity | Unit | Unit price | Cost |", "|---|---|--:|---|--:|--:|"]
        for line in counted:
            out.append(
                f"| {line.what} | {line.meter} | {_quantity(line.quantity)} | {UNITS[line.unit]} | "
                f"{line.price:g} | {line.cost:,.2f} |"
            )
        out += [f"| **total** | | | | | **{amount:,.2f}** |", ""]
        assumptions = {k: v for k, v in scenario.items() if k != "title"}
        out.append("Assumptions: " + ", ".join(f"{k} {v}" for k, v in assumptions.items()) + ".")
        for line, reason in excluded:
            out.append(f"Left out: {line.what} ({line.meter}), {line.cost:,.2f} if it applied. {reason}")
    _, month_total, month_lines = summary["month"]
    shares = by_service(model, month_lines)
    top, top_cost = next(iter(shares.items()))
    out += ["", "## Summary", ""]
    for name, (_, amount, _) in summary.items():
        out.append(f"- {name}: {amount:,.2f} {model['currency']}")
    out.append("- month by service: " + ", ".join(f"{service} {cost:,.2f}" for service, cost in shares.items()))
    out.append(f"- largest: {top}, {100 * top_cost / month_total:.0f} % of the month")
    out += [
        "- not priced: the environment's managed load balancer and outbound address, internet egress, Defender, "
        "Sentinel analytics on the extra logs",
        "",
        f"ESTIMATE DONE: {len(model['scenarios'])} scenarios",
    ]
    return "\n".join(out) + "\n"
