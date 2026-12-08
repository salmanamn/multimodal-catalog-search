"""The reference architecture and the case study (D48): every relative link resolves, every decision cited exists,
the diagram names what the Terraform names, and the cost figures quoted are the estimate's."""

import re

import pytest
import versions

from catalog import cost

ROOT = versions.ROOT
DOCS = [ROOT / "README.md", ROOT / "docs" / "case-study.md"]
LINK = re.compile(r"\]\(([^)\s]+)\)")
DECISION = re.compile(r"\bD(\d+)\b")
# Azure names in the diagram: the stack's resources, its subnets and Project 1's workspace
AZURE_NAME = re.compile(
    r"\b(?:ca|caj|apim|kv|vnet|snet)-[a-z]+(?:-[a-z]+)*\b|\b(?:acr|st)catalog\b|\blog-slz-platform\b"
)


def mermaid(text: str) -> str:
    [block] = re.findall(r"```mermaid\n(.*?)```", text, re.S)
    return block


@pytest.mark.parametrize("path", DOCS, ids=lambda p: p.name)
def test_every_relative_link_resolves(path):
    text = path.read_text(encoding="utf-8")
    links = [target for target in LINK.findall(text) if not target.startswith(("http://", "https://", "#"))]
    assert links
    missing = [t for t in links if not (path.parent / t.split("#")[0]).exists()]
    assert missing == []


@pytest.mark.parametrize("path", DOCS, ids=lambda p: p.name)
def test_every_decision_cited_exists(path):
    count = len(re.findall(r"^## D\d+ ", (ROOT / "docs" / "decisions.md").read_text(encoding="utf-8"), re.M))
    cited = {int(n) for n in DECISION.findall(path.read_text(encoding="utf-8"))}
    assert cited and max(cited) <= count


def test_the_diagram_names_what_the_terraform_names():
    terraform = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "infra").rglob("*.tf"))
    names = set(AZURE_NAME.findall(mermaid((ROOT / "README.md").read_text(encoding="utf-8"))))
    assert {"ca-catalog-api", "ca-catalog-qdrant", "caj-catalog-index", "snet-apim", "acrcatalog"} <= names
    assert sorted(n for n in names if n not in terraform) == []


def test_the_diagram_shows_every_app_and_data_service():
    block = mermaid((ROOT / "README.md").read_text(encoding="utf-8"))
    for name in (
        "apim-catalog",
        "ca-catalog-api",
        "ca-catalog-qdrant",
        "caj-catalog-index",
        "acrcatalog",
        "kv-catalog",
        "stcatalog",
        "log-slz-platform",
    ):
        assert name in block


def test_the_cost_quoted_is_the_estimate_s():
    model, prices = cost.load_model(), cost.load_prices()
    totals = {name: cost.total(cost.estimate(model, prices, name)[0]) for name in model["scenarios"]}
    counted = cost.estimate(model, prices, "month")[0]
    share = 100 * next(iter(cost.by_service(model, counted).values())) / totals["month"]
    for path in DOCS:
        text = path.read_text(encoding="utf-8")
        for amount in totals.values():
            assert f"{amount:,.2f} USD" in text, f"{path.name}: {amount:,.2f} USD not quoted"
        assert f"API Management Standard v2 is {share:.0f} % of" in text
