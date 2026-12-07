"""The cost estimate (D49): price the M6 stack from the Azure Retail Prices API, never from a deployment (D1).

uv run python scripts/cost_estimate.py snapshot                 cost/prices.json from the Retail Prices API
uv run python scripts/cost_estimate.py estimate [--evidence F]  the two scenarios from the snapshot

`snapshot` asks the public, unauthenticated API (https://prices.azure.com) for each meter in cost/model.json by its
meter id, keeps the one item that matches the model (region, product, SKU, meter name, Consumption, the tier) and
refuses anything else. `estimate` only reads files: the unit tests and CI recompute it from the committed snapshot.
"""

import argparse
import datetime
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from catalog import cost

API = "https://prices.azure.com/api/retail/prices"
API_VERSION = "2023-01-01-preview"
MAX_PAGES = 20
open_url = urllib.request.urlopen  # tests replace it


def query_url(meter_id: str, currency: str) -> str:
    query = {"api-version": API_VERSION, "currencyCode": currency, "$filter": f"meterId eq '{meter_id}'"}
    return f"{API}?{urllib.parse.urlencode(query, quote_via=urllib.parse.quote)}"


def fetch_items(url: str) -> list[dict]:
    """Every item of a query, following NextPageLink (only on the API's own host)."""
    items, pages = [], 0
    while url:
        if not url.startswith(API + "?"):
            raise cost.CostError(f"refusing a page outside {API}")
        pages += 1
        if pages > MAX_PAGES:
            raise cost.CostError(f"more than {MAX_PAGES} pages for one meter")
        with open_url(url, timeout=60) as response:
            page = json.load(response)
        items += page.get("Items", [])
        url = page.get("NextPageLink")
    return items


def snapshot(model: dict, today: datetime.date) -> dict:
    prices = {}
    for key, spec in model["meters"].items():
        item = cost.select(spec, fetch_items(query_url(spec["meter_id"], model["currency"])))
        prices[key] = {
            "meter_id": spec["meter_id"],
            "region": spec["region"],
            "product": spec["product"],
            "sku": spec["sku"],
            "meter": spec["meter"],
            "unit": spec["unit"],
            "tier": spec["tier"],
            "price": item["retailPrice"],
            "effective_start": item.get("effectiveStartDate", ""),
        }
        print(f"OK   {key}: {item['retailPrice']:g} per {spec['unit']}")
    return {"retrieved": today.isoformat(), "currency": model["currency"], "source": API, "prices": prices}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["snapshot", "estimate"])
    parser.add_argument("--evidence", type=Path, help="estimate: write the report to this file too")
    args = parser.parse_args()
    model = cost.load_model()
    try:
        if args.action == "snapshot":
            prices = snapshot(model, datetime.datetime.now(datetime.UTC).date())
            cost.PRICES.write_text(json.dumps(prices, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            print(f"PRICED: {len(prices['prices'])}/{len(model['meters'])} meters")
            print(f"wrote {cost.PRICES.relative_to(cost.ROOT)}")
            return 0
        text = cost.render(model, cost.load_prices())
    except (cost.CostError, OSError, ValueError) as error:
        print(f"FAIL {error}")
        return 1
    print(text, end="")
    if args.evidence:
        args.evidence.write_text(text, encoding="utf-8")
        print(f"wrote {args.evidence}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
