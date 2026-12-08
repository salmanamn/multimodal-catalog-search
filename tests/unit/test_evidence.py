"""Evidence files (D7): written by the scripts, present for each milestone, and clean — no terminal escape codes
(VS Code's OSC 633, colour), no `@` (addresses, user names), a final newline."""

import pytest
import versions

EVIDENCE = versions.ROOT / "docs" / "evidence"
REQUIRED = [
    "m1-slice.txt",
    "m1-images.txt",
    "m1-qdrant.txt",
    "m2-model.txt",
    "m2-embed.txt",
    "m2-index.txt",
    "m3-api.txt",
    "m3-mutations.txt",
    "m4-model-openclip.txt",
    "m4-embed-openclip.txt",
    "m4-index-openclip.txt",
    "m4-index-siglip2.txt",
    "m4-eval.md",
    "m4-holdout.md",
    "m4-ann.md",
    "m4-gate.txt",
    "m4-api.txt",
    "m4-mutations.txt",
    "m5-image.txt",
    "m5-ingest-embed.txt",
    "m5-embeddings-match.txt",
    "m5-ingest-index.txt",
    "m5-containers.txt",
    "m5-gateway.txt",
    "m5-trivy.txt",
    "m5-mutations.txt",
    "m6-iac-static.txt",
    "m6-iac-gate.txt",
    "m6-mutations.txt",
    "m7-cost.md",
    "m7-mutations.txt",
]
M2_MODEL = "siglip2-b16-256"  # M2's evidence is history: it names the model of that milestone, whatever M4 chose


@pytest.mark.parametrize("name", REQUIRED)
def test_milestone_evidence_exists(name):
    assert (EVIDENCE / name).is_file()


def test_evidence_is_clean():
    files = sorted(EVIDENCE.glob("*.txt"))
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert "\x1b" not in text and "\x07" not in text, f"{path.name}: terminal escape codes"
        assert "@" not in text, f"{path.name}: contains '@'"
        assert text.endswith("\n"), f"{path.name}: no final newline"


def test_evidence_reports_success():
    slice_text = (EVIDENCE / "m1-slice.txt").read_text()
    params = versions.load()
    assert f"slice rows: {int(params['SLICE_TYPES']) * int(params['SLICE_PER_TYPE'])}\n" in slice_text
    licence = next(line for line in slice_text.splitlines() if line.startswith("licence: "))
    assert "Attribution 4.0 International" in licence
    assert "failed: 0\n" in (EVIDENCE / "m1-images.txt").read_text()
    assert "SMOKE PASSED" in (EVIDENCE / "m1-qdrant.txt").read_text()


def test_m2_evidence_reports_success():
    params = versions.load()
    rows = int(params["SLICE_TYPES"]) * int(params["SLICE_PER_TYPE"])
    model = (EVIDENCE / "m2-model.txt").read_text()
    assert "MODEL VERIFIED: 5/5 files\n" in model
    assert f"model: {M2_MODEL} = " in model
    embed = (EVIDENCE / "m2-embed.txt").read_text()
    assert f"EMBEDDED: {rows} rows\n" in embed
    index = (EVIDENCE / "m2-index.txt").read_text()
    assert f"collection: catalog-{M2_MODEL}-v{params['INDEX_VERSION']} (exists)" in index
    # written by the second run: re-indexing replaced every point and added none (D13)
    assert f"points before: {rows}, upserted: {rows}, after: {rows}\n" in index
    assert "\nINDEX PASSED: " in index


def test_m3_evidence_reports_success():
    api = (EVIDENCE / "m3-api.txt").read_text()
    assert "\nAPI SMOKE PASSED: " in api
    assert "\nlatency text (n=20): p50 " in api
    assert "MUTATIONS KILLED: 17/17\n" in (EVIDENCE / "m3-mutations.txt").read_text()  # M3's 17


def test_m4_challenger_and_bm25_index_evidence():
    params = versions.load()
    rows = int(params["SLICE_TYPES"]) * int(params["SLICE_PER_TYPE"])
    assert "MODEL VERIFIED: 2/2 files\n" in (EVIDENCE / "m4-model-openclip.txt").read_text()
    assert f"EMBEDDED: {rows} rows\n" in (EVIDENCE / "m4-embed-openclip.txt").read_text()
    challenger = (EVIDENCE / "m4-index-openclip.txt").read_text()
    assert "collection: catalog-openclip-b32-laion2b-v1 " in challenger and "alias: catalog not touched\n" in challenger
    for name in ("m4-index-openclip.txt", "m4-index-siglip2.txt"):
        text = (EVIDENCE / name).read_text()
        assert "OK   text index with BM25 scoring on item_name\n" in text and "\nINDEX PASSED: 10/10\n" in text


def test_m4_evidence_reports_success():
    from catalog import profile

    chosen = profile.load()
    tuning = (EVIDENCE / "m4-eval.md").read_text()
    assert f"DECIDED: {chosen.model}, text {chosen.text}, picture {chosen.image}, similar {chosen.similar}\n" in tuning
    assert chosen.decided.startswith("M4 eval, tuning split")
    assert "\nEVAL DONE\n" in (EVIDENCE / "m4-holdout.md").read_text()
    assert "\nANN DONE\n" in (EVIDENCE / "m4-ann.md").read_text()
    assert "\nGATE PASSED: " in (EVIDENCE / "m4-gate.txt").read_text()
    api = (EVIDENCE / "m4-api.txt").read_text()
    assert "\nAPI SMOKE PASSED: " in api and "OK   latency gate text: p95 " in api
    assert "MUTATIONS KILLED: 34/34\n" in (EVIDENCE / "m4-mutations.txt").read_text()  # M4's 34


def test_m5_image_and_ingest_evidence():
    params = versions.load()
    rows = int(params["SLICE_TYPES"]) * int(params["SLICE_PER_TYPE"])
    image = (EVIDENCE / "m5-image.txt").read_text()
    assert "\nuser: 10001:10001\n" in image and "\noffline: HF_HUB_OFFLINE=1, TRANSFORMERS_OFFLINE=1\n" in image
    assert f"\nIMAGE BUILT: {params['API_IMAGE_NAME']}:" in image
    # the ingest job, run as two containers: the embedder (no network) wrote the file, the indexer read it
    assert f"\nEMBEDDED: {rows} rows\n" in (EVIDENCE / "m5-ingest-embed.txt").read_text()
    assert "\nEMBEDDINGS MATCH: 6/6\n" in (EVIDENCE / "m5-embeddings-match.txt").read_text()
    indexed = (EVIDENCE / "m5-ingest-index.txt").read_text()
    assert f"\nfile: {params['INDEX_MODEL']}.npz sha256 " in indexed
    assert f"points before: {rows}, upserted: {rows}, after: {rows}\n" in indexed
    assert "\nINDEX PASSED: 10/10\n" in indexed


def test_m5_containers_gateway_and_scan_evidence():
    containers = (EVIDENCE / "m5-containers.txt").read_text()
    assert "\nCONTAINERS PASSED: " in containers and "FAIL" not in containers
    gateway = (EVIDENCE / "m5-gateway.txt").read_text()
    assert "OK   GET /status-0123456789abcdef (the gateway): 200\n" in gateway
    assert "\nAPI SMOKE PASSED: 18/18\n" in gateway and "OK   latency gate picture: p95 " in gateway
    assert "\nSCAN PASSED: 2/2 images\n" in (EVIDENCE / "m5-trivy.txt").read_text()
    assert "MUTATIONS KILLED: 53/53\n" in (EVIDENCE / "m5-mutations.txt").read_text()  # M5's 53


def test_m6_iac_evidence():
    """The stack validated and scanned (both envs), planned against floci-az, gated, every IaC mutation denied (D47);
    never applied (D1)."""
    import iac_must_fail
    import tests_must_fail

    denied = f"{len(iac_must_fail.MUTATIONS)}/{len(iac_must_fail.MUTATIONS)} mutations denied\n"
    static = (EVIDENCE / "m6-iac-static.txt").read_text()
    assert "\nOK   terraform fmt\n" in static
    for env in ("infra/envs/local", "infra/envs/azure"):
        assert f"\nOK   terraform validate {env}\n" in static
        assert f"\nOK   checkov {env} (Passed checks: 37, Failed checks: 0, Skipped checks: 18)\n" in static
    assert " 0 failures" in static and denied in static and "FAIL" not in static
    gate = (EVIDENCE / "m6-iac-gate.txt").read_text()
    assert "\nPlan: 61 to add, 0 to change, 0 to destroy.\n" in gate
    assert "\nOK   the stand-in plan has the same 61 addresses\n" in gate
    assert " 0 failures" in gate and denied in gate and "FAIL" not in gate
    assert len(tests_must_fail.MUTATIONS) >= 69
    assert "MUTATIONS KILLED: 69/69\n" in (EVIDENCE / "m6-mutations.txt").read_text()  # M6's 69


def test_m7_cost_and_mutation_evidence():
    """The estimate is exactly what the committed snapshot and model give (D49); every mutation killed (D50)."""
    import tests_must_fail

    from catalog import cost

    model, prices = cost.load_model(), cost.load_prices()
    assert set(prices["prices"]) == set(model["meters"])
    assert (EVIDENCE / "m7-cost.md").read_text() == cost.render(model, prices)
    total = len(tests_must_fail.MUTATIONS)
    assert total == 76
    assert f"MUTATIONS KILLED: {total}/{total}\n" in (EVIDENCE / "m7-mutations.txt").read_text()
