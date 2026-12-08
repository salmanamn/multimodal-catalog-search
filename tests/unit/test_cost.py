"""The cost estimate (D49): the right price is picked for each meter and nothing else is, the model's sizing is the
Terraform's, the arithmetic matches a hand calculation, and a price that isn't there stops the estimate."""

import io
import json

import cost_estimate
import plan_fixture
import price_items
import pytest
import tfconfig

from catalog import cost

APPS = "modules/containerapps"


@pytest.fixture
def model():
    return cost.load_model()


@pytest.fixture
def prices():
    return price_items.snapshot()


def spec(model, key):
    return model["meters"][key]


@pytest.mark.parametrize("row", price_items.REAL, ids=[r[0] for r in price_items.REAL])
def test_each_meter_picks_its_one_price_among_the_decoys(model, row):
    key, *_, price, meter_id = row
    assert spec(model, key)["meter_id"] == meter_id
    assert cost.select(spec(model, key), price_items.items_for(meter_id))["retailPrice"] == price


def test_the_model_and_the_fixture_name_the_same_meters(model):
    assert set(model["meters"]) == {row[0] for row in price_items.REAL}


def test_no_match_or_two_matches_is_an_error(model):
    s = spec(model, "apim-standard-v2-unit")
    with pytest.raises(cost.CostError, match="0 prices match"):
        cost.select(s, [])
    [real] = [
        i
        for i in price_items.items_for(s["meter_id"])
        if i["type"] == "Consumption" and i["armRegionName"] == "uaenorth"
    ]
    with pytest.raises(cost.CostError, match="2 prices match"):
        cost.select(s, [real, dict(real)])


def test_a_price_in_another_unit_or_without_a_price_is_refused(model):
    s = spec(model, "acr-premium")
    [real] = [
        i
        for i in price_items.items_for(s["meter_id"])
        if i["type"] == "Consumption" and i["armRegionName"] == "uaenorth"
    ]
    with pytest.raises(cost.CostError, match="priced per '1 Hour'"):
        cost.select(s, [{**real, "unitOfMeasure": "1 Hour"}])
    with pytest.raises(cost.CostError, match="no usable price"):
        cost.select(s, [{**real, "retailPrice": None}])


def test_the_paid_log_tier_is_used_not_the_free_one(model):
    s = spec(model, "log-analytics-ingestion")
    assert s["tier"] == 5
    assert cost.select(s, price_items.items_for(s["meter_id"]))["retailPrice"] == 3.29


def test_the_sizing_is_the_terraform_s():
    """The model prices what M6 plans: the apps' CPU, memory and minimum replicas, the job's containers together,
    one Standard v2 unit, one Premium registry, three private endpoints, four private DNS zones."""
    sizing = cost.load_model()["sizing"]
    for name in ("api", "qdrant"):
        template = tfconfig.resource(APPS, "azurerm_container_app", name)["template"][0]
        [container] = template["container"]
        assert float(container["cpu"]) == sizing[name]["cpu"]
        assert float(container["memory"].removesuffix("Gi")) == sizing[name]["memory_gib"]
        assert template["min_replicas"] == sizing[name]["min_replicas"]
    job = tfconfig.resource(APPS, "azurerm_container_app_job", "index")["template"][0]
    containers = job["container"] + job["init_container"]
    assert sum(float(c["cpu"]) for c in containers) == sizing["index_job"]["cpu"]
    assert sum(float(c["memory"].removesuffix("Gi")) for c in containers) == sizing["index_job"]["memory_gib"]
    changes = plan_fixture.plan()["resource_changes"]

    def of(type_):
        return [rc["change"]["after"] for rc in changes if rc["type"] == type_]

    [apim] = of("azurerm_api_management")
    assert apim["sku_name"] == f"StandardV2_{sizing['apim_units']}"
    assert [r["sku"] for r in of("azurerm_container_registry")] == ["Premium"] * sizing["registries"]
    assert len(of("azurerm_private_endpoint")) == sizing["private_endpoints"]
    assert len(of("azurerm_private_dns_zone")) == sizing["private_dns_zones"]


def test_the_month_by_hand(model, prices):
    """730 h, 10 % active: computed here line by line, independently of the module."""
    s = 730 * 3600
    expected = (
        0.9589 * 730  # APIM Standard v2
        + 2 * s * 0.1 * 0.000024
        + 2 * s * 0.9 * 0.000003
        + 4 * s * 0.000003  # the API
        + 0.5 * s * 0.1 * 0.000024
        + 0.5 * s * 0.9 * 0.000003
        + 1 * s * 0.000003  # Qdrant
        + 2400 * 0.000024
        + 4800 * 0.000003  # the index job: 4 runs of 10 minutes, 1 vCPU and 2 GiB
        + 1 * 0.4  # a million requests
        + 31 * 1.6666  # ACR Premium: 30.4 days started = 31
        + 2 * 0.0396  # Key Vault: 20,000 operations
        + 0.05 * 0.020275  # the file
        + 3 * 730 * 0.01
        + 2 * 12 * 0.01  # private endpoints and their data
        + 4 * 0.5  # private DNS zones
        + 3 * 3.29  # logs
    )
    counted, excluded = cost.estimate(model, prices, "month")
    assert cost.total(counted) == pytest.approx(expected) == pytest.approx(859.15081)
    assert [line.meter for line, _ in excluded] == ["aca-environment-management"]
    assert excluded[0][0].cost == pytest.approx(73.0)


def test_the_evening_by_hand(model, prices):
    """4 h, half of it active; the registry pays one day and the zones a month, however short the evening."""
    counted, _ = cost.estimate(model, prices, "evening")
    by_meter = {}
    for line in counted:
        by_meter[line.meter] = by_meter.get(line.meter, 0) + line.quantity
    assert by_meter["acr-premium"] == 1 and by_meter["private-dns-zone"] == 4
    assert cost.total(counted) == pytest.approx(9.150166, abs=1e-5)


def test_api_management_dominates_the_month(model, prices):
    counted, _ = cost.estimate(model, prices, "month")
    shares = cost.by_service(model, counted)
    assert list(shares)[:3] == ["API Management", "Azure Container Apps", "Container Registry"]
    assert shares["API Management"] / cost.total(counted) > 0.8


def test_an_excluded_line_is_never_in_a_total(model, prices):
    for name in model["scenarios"]:
        counted, excluded = cost.estimate(model, prices, name)
        assert {line.meter for line in counted}.isdisjoint(cost.EXCLUDED)
        assert {line.meter for line, _ in excluded} == set(cost.EXCLUDED)


def test_a_snapshot_that_disagrees_with_the_model_stops_the_estimate(model, prices):
    del prices["prices"]["acr-premium"]
    with pytest.raises(cost.CostError, match="not in the price snapshot"):
        cost.estimate(model, prices, "month")
    fresh = price_items.snapshot()
    fresh["prices"]["log-analytics-ingestion"]["tier"] = 0
    with pytest.raises(cost.CostError, match="the snapshot's tier is 0"):
        cost.estimate(model, fresh, "month")


def test_an_active_fraction_outside_zero_to_one_is_refused(model, prices):
    model["scenarios"]["month"]["active_fraction"] = 1.5
    with pytest.raises(cost.CostError, match="between 0 and 1"):
        cost.estimate(model, prices, "month")


def test_the_report(model, prices):
    text = cost.render(model, prices)
    assert "retrieved 2026-12-08 (15 meters" in text
    assert "| **total** | | | | | **859.15** |" in text and "| **total** | | | | | **9.15** |" in text
    assert "- largest: API Management, 81 % of the month\n" in text
    assert "Left out: Container Apps environment management (aca-environment-management), 73.00 if it applied." in text
    assert text.endswith("ESTIMATE DONE: 2 scenarios\n") and "@" not in text


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_the_snapshot_reads_every_page_and_keeps_one_price_per_meter(monkeypatch, model):
    asked = []

    def fake_open(url, timeout):
        asked.append(url)
        meter_id = url.split("meterId%20eq%20%27")[1].split("%27")[0]
        items = price_items.items_for(meter_id)
        if "&page=2" in url:
            return FakeResponse(json.dumps({"Items": items[1:], "NextPageLink": None}).encode())
        nxt = url + "&page=2"
        return FakeResponse(json.dumps({"Items": items[:1], "NextPageLink": nxt}).encode())

    monkeypatch.setattr(cost_estimate, "open_url", fake_open)
    import datetime

    snap = cost_estimate.snapshot(model, datetime.date(2026, 12, 8))
    assert len(asked) == 2 * len(model["meters"])
    assert all(url.startswith(cost_estimate.API + "?api-version=") for url in asked)
    assert snap["prices"] == price_items.snapshot()["prices"]
    assert cost.total(cost.estimate(model, snap, "month")[0]) == pytest.approx(859.15081)


def test_the_snapshot_never_follows_a_page_elsewhere(monkeypatch):
    def fake_open(url, timeout):
        return FakeResponse(json.dumps({"Items": [], "NextPageLink": "https://example.org/prices?x"}).encode())

    monkeypatch.setattr(cost_estimate, "open_url", fake_open)
    with pytest.raises(cost.CostError, match="refusing a page outside"):
        cost_estimate.fetch_items(cost_estimate.query_url("x", "USD"))


def test_the_query_asks_for_one_meter_id_in_usd():
    url = cost_estimate.query_url("62c11c73-f7d7-51b9-876c-8a4adf833b66", "USD")
    assert url.startswith("https://prices.azure.com/api/retail/prices?api-version=2023-01-01-preview&currencyCode=USD&")
    assert "%24filter=meterId%20eq%20%2762c11c73-f7d7-51b9-876c-8a4adf833b66%27" in url
