"""Tests must fail (D22): break one protected behaviour at a time in a copy of the repo and require the unit tests to
turn red. A mutation the tests survive means a missing or weakened test; an anchor that no longer matches exactly
once is STALE (the code moved: update the anchor, never delete the mutation to make the job pass).

uv run python scripts/tests_must_fail.py [--only NAME] [--evidence FILE]

The copy leaves out .git, .venv, data/ and caches; its src/ is put first on PYTHONPATH, so the mutated package is
the one imported (the project is installed in editable mode from the original).
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = shutil.ignore_patterns(".git", ".venv", "data", "__pycache__", ".pytest_cache", ".ruff_cache")


@dataclass(frozen=True)
class Mutation:
    name: str
    path: str
    old: str
    new: str


MUTATIONS = [
    Mutation(
        "upload-size-cap", "src/catalog/api/images.py", "MAX_BYTES = 2 * 1024 * 1024", "MAX_BYTES = 20 * 1024 * 1024"
    ),
    Mutation(
        "upload-any-format",
        "src/catalog/api/images.py",
        "if kind not in FORMATS:",
        "if kind not in FORMATS and len(data) < 8:",
    ),
    Mutation("upload-side-cap", "src/catalog/api/images.py", "MAX_SIDE = 4096", "MAX_SIDE = 40960"),
    Mutation("result-limit", "src/catalog/api/contracts.py", "MAX_LIMIT = 50", "MAX_LIMIT = 500"),
    Mutation("unknown-fields-accepted", "src/catalog/api/contracts.py", 'extra="forbid"', 'extra="ignore"'),
    Mutation("error-echoes-input", "src/catalog/api/app.py", 'parts.append("<unknown>")', "parts.append(str(part))"),
    Mutation(
        "colour-case", "src/catalog/api/search.py", "values = [v.lower() for v in values]", "values = list(values)"
    ),
    Mutation(
        "similar-includes-itself",
        "src/catalog/api/search.py",
        "must_not.append(qm.HasIdCondition(has_id=[index.point_id(exclude_item)]))",
        "pass",
    ),
    Mutation(
        "any-path-becomes-a-url",
        "src/catalog/api/search.py",
        "if isinstance(path, str) and IMAGE_PATH.match(path) else None",
        "if isinstance(path, str) else None",
    ),
    Mutation("short-qdrant-key", "src/catalog/api/settings.py", "if len(key) < 32:", "if len(key) < 1:"),
    Mutation("ready-when-empty", "src/catalog/api/app.py", "if points < 1:", "if points < 0:"),
    Mutation("point-id-prefix", "src/catalog/index.py", 'f"item:{item_id}"', 'f"id:{item_id}"'),
    Mutation(
        "model-unverified",
        "src/catalog/encoders.py",
        "    if problems:\n        raise RuntimeError(",
        "    if False:\n        raise RuntimeError(",
    ),
    Mutation(
        "model-size-unchecked", "src/catalog/manifest.py", "if path.stat().st_size != expected.size:", "if False:"
    ),
    Mutation("download-unbounded", "src/catalog/manifest.py", "if have + len(chunk) > size:", "if False:"),
    Mutation(
        "picture-unchecked",
        "scripts/embed_catalog.py",
        "if hashlib.sha256(data).hexdigest() != expected:",
        "if False:",
    ),
    Mutation(
        "unsafe-abo-paths",
        "scripts/abo.py",
        r'IMAGE_PATH = re.compile(r"^[0-9a-f]{2}/[0-9a-f]{6,64}\.(?:jpg|png)$")',
        r'IMAGE_PATH = re.compile(r"^.+\.(?:jpg|png)$")',
    ),
    # M4 (D31): the metrics, the eval sets, the pre-registered rules, the gates and hybrid scoring
    Mutation("recall-not-capped-at-k", "src/catalog/metrics.py", "/ min(len(relevant), k)", "/ len(relevant)"),
    Mutation("mrr-off-by-one", "src/catalog/metrics.py", "return 1.0 / rank", "return 1.0 / (rank + 1)"),
    Mutation(
        "ndcg-ideal-from-retrieved",
        "src/catalog/metrics.py",
        "ideal = dcg(sorted(judged.values(), reverse=True)[:k])",
        "ideal = dcg(sorted((judged.get(i, 0) for i in ranked[:k]), reverse=True))",
    ),
    Mutation("ndcg-linear-gain", "src/catalog/metrics.py", "(2**grade - 1)", "grade"),
    Mutation(
        "holdout-overlaps-tuning",
        "src/catalog/evalsets.py",
        "holdout += ids[per_type : 2 * per_type]",
        "holdout += ids[:per_type]",
    ),
    Mutation(
        "split-ignores-seed",
        "src/catalog/evalsets.py",
        'random.Random(f"eval:{seed}:{product_type}")',
        'random.Random(f"eval:{product_type}")',
    ),
    Mutation("augment-returns-original", "src/catalog/evalsets.py", "return buffer.getvalue()", "return data"),
    Mutation(
        "variants-keep-brand-and-colour",
        "src/catalog/evalsets.py",
        "words(item.item_name) - words(item.brand) - words(item.color)",
        "words(item.item_name)",
    ),
    Mutation(
        "model-margin-ignored",
        "src/catalog/evaluation.py",
        "better = ndcg[challenger] >= ndcg[incumbent] + MODEL_MARGIN",
        "better = ndcg[challenger] > ndcg[incumbent]",
    ),
    Mutation(
        "recall-guard-ignored",
        "src/catalog/evaluation.py",
        "model = challenger if better and no_worse else incumbent",
        "model = challenger if better else incumbent",
    ),
    Mutation("best-not-simplest", "src/catalog/evaluation.py", "scores[c] >= top - SIMPLER_WITHIN", "scores[c] >= top"),
    Mutation("too-few-judged-queries", "src/catalog/evaluation.py", "MIN_QUERIES = 25", "MIN_QUERIES = 2"),
    Mutation(
        "gate-above-the-baseline",
        "src/catalog/evaluation.py",
        "round(measured(results, name) - GATE_MARGIN, 4)",
        "round(measured(results, name) + GATE_MARGIN, 4)",
    ),
    Mutation("holdout-decides", "scripts/eval_search.py", 'if args.decide and args.split != "tuning":', "if False:"),
    Mutation(
        "prefetch-unfiltered",
        "src/catalog/api/search.py",
        "limit=max(limit, PREFETCH), filter=flt)",
        "limit=max(limit, PREFETCH))",
    ),
    Mutation(
        "hybrid-without-bm25",
        "src/catalog/profile.py",
        '"hybrid-bm25": ("image", "title", "bm25"),',
        '"hybrid-bm25": ("image", "title"),',
    ),
    Mutation("latency-gate-ignored", "scripts/api_smoke.py", "checks.append((p95 <= budget,", "checks.append((True,"),
    # M5 (D32 to D38): the image, compose's hardening and topology, the ingest hand-off, the gateway's policies, the
    # checks that report on all of it
    Mutation("image-runs-as-root", "Dockerfile", "USER 10001:10001", "USER root"),
    Mutation("image-keeps-pip", "Dockerfile", "python -m pip uninstall --yes --quiet pip", "true"),
    Mutation(
        "model-unchecked-in-build",
        "Dockerfile",
        'RUN ["python", "scripts/fetch_model.py", "--offline"]',
        'RUN ["true"]',
    ),
    Mutation(
        "writable-root-filesystem",
        "docker-compose.yml",
        "x-hardened: &hardened\n  read_only: true",
        "x-hardened: &hardened\n  read_only: false",
    ),
    Mutation(
        "api-holds-the-write-key",
        "docker-compose.yml",
        "QDRANT_URL: http://qdrant:6333\n      QDRANT_API_KEY: ${QDRANT_READ_ONLY_API_KEY:?",
        "QDRANT_URL: http://qdrant:6333\n      QDRANT_API_KEY: ${QDRANT_API_KEY:?",
    ),
    Mutation("embedder-has-a-network", "docker-compose.yml", "    network_mode: none\n", ""),
    Mutation(
        "backend-routes-out", "docker-compose.yml", "  backend:\n    internal: true", "  backend:\n    internal: false"
    ),
    Mutation("embeddings-digest-unchecked", "src/catalog/vectors.py", "if actual != expected:", "if False:"),
    Mutation(
        "embed-reuses-a-changed-file",
        "scripts/embed_catalog.py",
        "return recorded == vectors.sha256_of(path)",
        "return True",
    ),
    Mutation(
        "seed-replaces-a-real-index",
        "scripts/seed_fake.py",
        'if current is not None and not current.startswith(f"catalog-{FAKE_MODEL}-"):',
        "if False:",
    ),
    Mutation(
        "gateway-key-ignores-case",
        "gateway/templates/gateway.conf.template",
        '"~^${GATEWAY_KEY_PRIMARY}$" "lab";',
        '"${GATEWAY_KEY_PRIMARY}" "lab";',
    ),
    Mutation(
        "gateway-forwards-the-key",
        "gateway/templates/gateway.conf.template",
        'proxy_set_header Ocp-Apim-Subscription-Key "";',
        "# (key forwarded)",
    ),
    Mutation(
        "gateway-without-rate-limit",
        "gateway/templates/gateway.conf.template",
        "limit_req zone=per_subscription burst=40 nodelay;",
        "# (no limit)",
    ),
    Mutation(
        "gateway-routes-everything",
        "gateway/templates/gateway.conf.template",
        'if ($operation = "") {',
        'if ($operation = "none") {',
    ),
    Mutation(
        "gateway-short-keys", "gateway/05-check-keys.sh", 'if [ "${#2}" -lt 32 ]; then', 'if [ "${#2}" -lt 1 ]; then'
    ),
    Mutation(
        "gateway-equal-keys",
        "gateway/05-check-keys.sh",
        'if [ "$GATEWAY_KEY_PRIMARY" = "$GATEWAY_KEY_SECONDARY" ]; then',
        "if false; then",
    ),
    Mutation("check-accepts-root", "scripts/container_check.py", 'return name not in ("", "0", "root")', "return True"),
    Mutation(
        "scan-gate-ignores-fixes",
        "scripts/scan_images.py",
        '(f for f in found if f["fixed"] and f["severity"] in GATED)',
        "(f for f in found if False)",
    ),
    Mutation(
        "trivy-unchecked",
        "scripts/install-trivy.sh",
        'echo "$TRIVY_SHA256  $work/$tarball" | sha256sum --check --quiet',
        "true",
    ),
    # M6 (D42 to D47): the index job's fetcher, the stack's contract with the image, APIM's policy, the IaC gate
    Mutation(
        "fetch-any-identity-endpoint",
        "scripts/fetch_embeddings.py",
        'IDENTITY_URL = re.compile(r"^http://(localhost|127\\.0\\.0\\.1)(:\\d{1,5})?/[^?#]*$")',
        'IDENTITY_URL = re.compile(r"^https?://")',
    ),
    Mutation(
        "fetch-any-storage",
        "scripts/fetch_embeddings.py",
        "CONTAINER_URL = re.compile(",
        'CONTAINER_URL = re.compile(r"^https://") or re.compile(',
    ),
    Mutation(
        "fetch-keeps-a-mismatch",
        "scripts/fetch_embeddings.py",
        "        if actual != expected:\n            raise FetchError(",
        "        if False:\n            raise FetchError(",
    ),
    Mutation(
        "fetch-declared-size-unchecked",
        "scripts/fetch_embeddings.py",
        "if declared is not None and int(declared) > limit:",
        "if False:",
    ),
    Mutation(
        "fetch-stream-unbounded",
        "scripts/fetch_embeddings.py",
        "                if size > limit:",
        "                if False:",
    ),
    Mutation(
        "tf-qdrant-url-without-port",
        "infra/modules/containerapps/main.tf",
        'qdrant_url = "http://${var.names.qdrant}:80"',
        'qdrant_url = "http://${var.names.qdrant}"',
    ),
    Mutation(
        "tf-api-reads-with-the-write-key",
        "infra/modules/containerapps/main.tf",
        'name        = "QDRANT_API_KEY"\n        secret_name = "qdrant-read-only-api-key"',
        'name        = "QDRANT_API_KEY"\n        secret_name = "qdrant-api-key"',
    ),
    Mutation(
        "tf-startup-too-short",
        "infra/modules/containerapps/main.tf",
        "failure_count_threshold = 30",
        "failure_count_threshold = 3",
    ),
    Mutation(
        "apim-rate-limit-loosened",
        "infra/modules/apim/policies/api.xml",
        'calls="40" renewal-period="2"',
        'calls="400" renewal-period="2"',
    ),
    Mutation(
        "apim-key-forwarded",
        "infra/modules/apim/policies/api.xml",
        '<set-header name="Ocp-Apim-Subscription-Key" exists-action="delete" />',
        "",
    ),
    Mutation("apim-body-limit-loosened", "infra/modules/apim/policies/api.xml", "&gt; 2162688)", "&gt; 21626880)"),
    Mutation(
        "apim-error-message-drift",
        "infra/modules/apim/policies/global.xml",
        "return &quot;Access denied: invalid subscription key.&quot;;",
        "return &quot;Access denied.&quot;;",
    ),
    Mutation(
        "policy-public-environment-allowed",
        "infra/policy/containerapps.rego",
        "\tnot after(rc).internal_load_balancer_enabled == true\n",
        "\tfalse\n",
    ),
    Mutation(
        "policy-vault-wide-secret-role",
        "infra/policy/identity.rego",
        "\tnot regex.match(`/providers/Microsoft\\.KeyVault/vaults/[a-z0-9-]+/secrets/[a-z0-9-]+$`, after(rc).scope)\n",
        "\tfalse\n",
    ),
    Mutation(
        "tf-operator-range-slash-31",
        "infra/modules/stack/variables.tf",
        "/(2[4-9]|30|32)$",
        "/(2[4-9]|3[0-2])$",
    ),
    Mutation(
        "iac-must-fail-accepts-survivors",
        "scripts/iac_must_fail.py",
        "hit = next((m for m in messages if mutation.expect in m), None)",
        'hit = messages[0] if messages else "any"',
    ),
    # M7 (D48 to D50): the cost estimate and the docs
    Mutation("cost-free-log-tier", "cost/model.json", '"unit": "1 GB", "tier": 5}', '"unit": "1 GB", "tier": 0}'),
    Mutation("cost-registry-by-the-hour", "src/catalog/cost.py", "math.ceil(hours / 24)", "hours / 24"),
    Mutation(
        "cost-excluded-line-counted", "src/catalog/cost.py", "        if key in EXCLUDED:\n", "        if False:\n"
    ),
    Mutation(
        "cost-any-region",
        "src/catalog/cost.py",
        '        and item.get("armRegionName") == spec["region"]\n',
        "",
    ),
    Mutation("snapshot-follows-any-page", "scripts/cost_estimate.py", 'if not url.startswith(API + "?"):', "if False:"),
    Mutation("readme-dead-link", "README.md", "(docs/case-study.md)", "(docs/case-studies.md)"),
    Mutation(
        "readme-diagram-unknown-name", "README.md", 'qdrant["ca-catalog-qdrant<br/>', 'qdrant["ca-catalog-vectors<br/>'
    ),
]


def pytest(copy: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(copy / "src"), os.environ.get("PYTHONPATH", "")])}
    # test_evidence.py checks files the laptop writes (this script's own report among them), not behaviour
    command = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "tests/unit"]
    command += ["--ignore", "tests/unit/test_evidence.py"]
    return subprocess.run(command, cwd=copy, env=env, capture_output=True, text=True, check=False)


def run(mutations: list[Mutation]) -> list[tuple[str, str]]:
    results = []
    with tempfile.TemporaryDirectory(prefix="tests-must-fail-") as tmp:
        copy = Path(tmp) / "repo"
        shutil.copytree(ROOT, copy, ignore=SKIP)
        baseline = pytest(copy)
        if baseline.returncode != 0:
            tail = baseline.stdout.strip().splitlines()[-3:]
            return [("BASELINE", "unit tests fail without any mutation: " + " / ".join(tail))]
        for mutation in mutations:
            target = copy / mutation.path
            original = target.read_text(encoding="utf-8")
            if original.count(mutation.old) != 1:
                results.append(
                    (mutation.name, f"STALE anchor found {original.count(mutation.old)} times in {mutation.path}")
                )
                continue
            target.write_text(original.replace(mutation.old, mutation.new), encoding="utf-8")
            try:
                outcome = pytest(copy)
            finally:
                target.write_text(original, encoding="utf-8")
            if outcome.returncode == 0:
                results.append((mutation.name, f"SURVIVED: the unit tests still pass with {mutation.path} changed"))
            else:
                failed = next((line for line in outcome.stdout.splitlines() if line.startswith("FAILED")), "")
                results.append(
                    (mutation.name, "killed by " + (failed.removeprefix("FAILED ").split(" - ")[0] or "an error"))
                )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", help="run one mutation by name")
    parser.add_argument("--evidence", type=Path, help="write the summary to this file too")
    args = parser.parse_args()
    chosen = [m for m in MUTATIONS if args.only in (None, m.name)]
    if not chosen:
        print(f"FAIL no mutation named {args.only!r}")
        return 1
    started = time.perf_counter()
    results = run(chosen)
    killed = sum(outcome.startswith("killed") for _, outcome in results)
    lines = ["# Tests must fail (scripts/tests_must_fail.py)"]
    lines += [f"{'OK  ' if outcome.startswith('killed') else 'FAIL'} {name}: {outcome}" for name, outcome in results]
    lines.append(f"took {time.perf_counter() - started:.0f} s")
    lines.append(f"MUTATIONS KILLED: {killed}/{len(chosen)}")
    text = "\n".join(lines) + "\n"
    print(text, end="")
    if args.evidence:
        args.evidence.write_text(text, encoding="utf-8")
        print(f"wrote {args.evidence}")
    return 0 if killed == len(chosen) else 1


if __name__ == "__main__":
    sys.exit(main())
