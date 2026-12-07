"""API Management's policy says what the nginx stand-in says (D37, D46). The stand-in is tested for real against the
gateway contract (tests/gateway); APIM can't be (no spend, D1), so its policy files, its Terraform operations and the
stand-in's template are held to each other here: operations, key header, limits, messages, headers."""

import json
import re
import xml.etree.ElementTree as ET

import pytest
import tfconfig
import versions

ROOT = versions.ROOT
TEMPLATE = (ROOT / "gateway" / "templates" / "gateway.conf.template").read_text(encoding="utf-8")
POLICIES = ROOT / "infra" / "modules" / "apim" / "policies"


def policy(name: str) -> ET.Element:
    return ET.parse(POLICIES / name).getroot()


def nginx_messages() -> dict[int, set[str]]:
    """Status -> the messages of the stand-in's own JSON errors."""
    found: dict[int, set[str]] = {}
    for status, body in re.findall(r"return ([45]\d\d) '(\{.*?\})';", TEMPLATE):
        data = json.loads(body)
        assert data["statusCode"] == int(status)
        found.setdefault(int(status), set()).add(data["message"])
    return found


def apim_messages() -> dict[int, set[str]]:
    """Status -> the messages APIM's policies return: literal bodies and the global on-error table."""
    found: dict[int, set[str]] = {}
    for path in POLICIES.glob("*.xml"):
        for body in ET.parse(path).getroot().iter("set-body"):
            text = (body.text or "").strip()
            if text.startswith("{"):
                data = json.loads(text)
                found.setdefault(data["statusCode"], set()).add(data["message"])
    variables = {v.get("name"): v.get("value") for v in policy("global.xml").iter("set-variable")}
    statuses = dict(re.findall(r'(case "\w+"|default): return (\d+);', variables["errorStatus"]))
    messages = dict(re.findall(r'(case "\w+"|default): return "([^"]+)";', variables["errorMessage"]))
    assert statuses.keys() == messages.keys()
    for reason, status in statuses.items():
        found.setdefault(int(status), set()).add(messages[reason])
    return found


def operations_terraform() -> set[str]:
    resources = tfconfig.load("modules/apim")["resource"]
    api = resources["azurerm_api_management_api"]["search"]
    ops = resources["azurerm_api_management_api_operation"].values()
    return {f"{op['method']} /{api['path']}{op['url_template']}" for op in ops}


def test_the_same_three_operations():
    plain = set(re.findall(r'^\s+"(POST|GET) (/v1/[^"$]+)" "', TEMPLATE, re.M))
    nginx = {f"{m} {p}" for m, p in plain}
    pattern = re.search(r'"~\^GET (/v1/items/)(\[A-Za-z0-9\]\{1,20\})(/similar)\$"', TEMPLATE)
    assert pattern, "the stand-in's similar route"
    nginx.add(f"GET {pattern[1]}{{item_id}}{pattern[3]}")
    assert (
        operations_terraform()
        == nginx
        == {
            "POST /v1/search/text",
            "POST /v1/search/image",
            "GET /v1/items/{item_id}/similar",
        }
    )


def test_the_item_id_pattern_is_the_same():
    stand_in = re.search(r"/v1/items/(\[A-Za-z0-9\]\{1,20\})/similar", TEMPLATE)[1]
    condition = next(policy("similar.xml").iter("when")).get("condition")
    assert f'"^{stand_in}$"' in condition and 'MatchedParameters["item_id"]' in condition


def test_the_same_key_header_never_forwarded():
    api = tfconfig.resource("modules/apim", "azurerm_api_management_api", "search")
    assert api["subscription_required"] is True
    assert api["subscription_key_parameter_names"][0]["header"] == "Ocp-Apim-Subscription-Key"
    assert "$http_ocp_apim_subscription_key" in TEMPLATE
    assert 'proxy_set_header Ocp-Apim-Subscription-Key "";' in TEMPLATE
    deleted = [h for h in policy("api.xml").find("inbound").iter("set-header") if h.get("exists-action") == "delete"]
    assert [h.get("name") for h in deleted] == ["Ocp-Apim-Subscription-Key"]


def test_a_key_in_the_query_string_is_refused():
    api = tfconfig.resource("modules/apim", "azurerm_api_management_api", "search")
    query_name = api["subscription_key_parameter_names"][0]["query"]
    when = next(policy("api.xml").find("inbound").iter("when"))
    assert f'Query.ContainsKey("{query_name}")' in when.get("condition")
    assert when.find("return-response/set-status").get("code") == "400"


def test_the_same_rate_limit():
    rate = int(re.search(r"rate=(\d+)r/s", TEMPLATE)[1])
    burst = int(re.search(r"burst=(\d+)", TEMPLATE)[1])
    [limit] = list(policy("api.xml").iter("rate-limit-by-key"))
    calls, period = int(limit.get("calls")), int(limit.get("renewal-period"))
    # v2 tiers: a token bucket that holds `calls` and refills calls/period a second
    assert (calls // period, calls) == (rate, burst) == (20, 40)
    assert limit.get("counter-key") == "@(context.Subscription.Id)"


def test_the_same_body_limit():
    nginx_kb = int(re.search(r"client_max_body_size (\d+)k;", TEMPLATE)[1])
    condition = [w.get("condition") for w in policy("api.xml").iter("when") if "Content-Length" in w.get("condition")]
    assert len(condition) == 1
    assert f"> {nginx_kb * 1024})" in condition[0]
    assert nginx_kb * 1024 == 2162688  # the API's upload limit + 64 KB (D19)


def test_every_gateway_error_has_the_stand_ins_message():
    stand_in, apim = nginx_messages(), apim_messages()
    for status in (400, 404, 413, 429, 503, 504):
        assert apim[status] == stand_in[status], status
    assert (
        apim[401]
        == stand_in[401]
        == {
            "Access denied: missing subscription key.",
            "Access denied: invalid subscription key.",
        }
    )
    assert set(apim) - set(stand_in) == {500}  # APIM's own failures (an expression error) have a shape too


@pytest.mark.parametrize("name", ["global.xml", "api.xml", "similar.xml"])
def test_every_response_apim_makes_carries_the_contract_headers(name):
    for response in policy(name).iter("return-response"):
        headers = {h.get("name"): (h.findtext("value") or "").strip() for h in response.iter("set-header")}
        assert headers["Content-Type"] == "application/json"
        assert headers["X-Request-Id"] == '@(context.RequestId.ToString("N"))'  # 32 hex, like nginx's $request_id
        assert headers["X-Content-Type-Options"] == "nosniff"


def test_responses_from_the_api_get_the_same_headers():
    outbound = policy("api.xml").find("outbound")
    actions = {(h.get("name"), h.get("exists-action")) for h in outbound.iter("set-header")}
    assert actions == {
        ("Server", "delete"),
        ("X-Powered-By", "delete"),
        ("X-Request-Id", "override"),
        ("X-Content-Type-Options", "override"),
    }
    assert "add_header X-Request-Id $request_id always;" in TEMPLATE
    assert "add_header X-Content-Type-Options nosniff always;" in TEMPLATE


def test_the_request_id_goes_to_the_backend():
    inbound = policy("api.xml").find("inbound")
    assert any(h.get("name") == "X-Request-Id" for h in inbound.findall("set-header"))
    assert "proxy_set_header X-Request-Id $request_id;" in TEMPLATE


def test_the_rate_limit_answer_carries_retry_after():
    [limit] = list(policy("api.xml").iter("rate-limit-by-key"))
    when = next(w for w in policy("global.xml").iter("when") if "RateLimitExceeded" in w.get("condition"))
    headers = {h.get("name"): h.findtext("value") for h in when.iter("set-header")}
    assert limit.get("retry-after-variable-name") in headers["Retry-After"]
    assert "add_header Retry-After 1 always;" in TEMPLATE


def test_every_policy_inherits_the_scope_above():
    for name in ("api.xml", "similar.xml"):
        root = policy(name)
        for section in ("inbound", "backend", "outbound", "on-error"):
            assert root.find(section).find("base") is not None, (name, section)
    assert policy("global.xml").find("backend").find("forward-request") is not None
