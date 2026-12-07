# Decisions index

Generated from the headings of [decisions.md](decisions.md) by `scripts/decisions_index.py`; don't edit it by
hand. `tests/unit/test_decisions.py` fails when this file and the headings disagree, or when a number is
missing or used twice.

50 decisions (D1–D50): 0 updated by a later one, 0 with a status of
their own (open questions, workarounds); the rest accepted as written.

| # | Decision | Status |
|---|---|---|
| [D1](decisions.md#d1--scope-catalog-search-on-the-laptop-azure-as-code-only) | Scope: catalog search on the laptop, Azure as code only | accepted |
| [D2](decisions.md#d2--dataset-amazon-berkeley-objects-cc-by-40-images-never-committed) | Dataset: Amazon Berkeley Objects, CC BY 4.0, images never committed | accepted |
| [D3](decisions.md#d3--the-slice-20-product-types--250-listings-deterministic) | The slice: 20 product types × 250 listings, deterministic | accepted |
| [D4](decisions.md#d4--downloads-the-metadata-once-then-only-the-slices-images-checksummed) | Downloads: the metadata once, then only the slice's images, checksummed | accepted |
| [D5](decisions.md#d5--python-313-with-uv-ruff-and-pytest-downloads-with-the-standard-library) | Python 3.13 with uv, ruff and pytest; downloads with the standard library | accepted |
| [D6](decisions.md#d6--qdrant-on-the-laptop-pinned-non-root-loopback-only-key-required-no-telemetry) | Qdrant on the laptop: pinned, non-root, loopback only, key required, no telemetry | accepted |
| [D7](decisions.md#d7--evidence-is-written-by-the-scripts) | Evidence is written by the scripts | accepted |
| [D8](decisions.md#d8--a-decisions-index-from-day-one) | A decisions index from day one | accepted |
| [D9](decisions.md#d9--ci-and-branch-protection-from-the-first-milestone) | CI and branch protection from the first milestone | accepted |
| [D10](decisions.md#d10--index-model-siglip2-vit-b16-at-256-px-behind-an-encoder-interface) | Index model: SigLIP2 ViT-B/16 at 256 px, behind an encoder interface | accepted |
| [D11](decisions.md#d11--model-files-pinned-by-commit-and-by-hash-loaded-offline) | Model files pinned by commit and by hash, loaded offline | accepted |
| [D12](decisions.md#d12--torch-on-the-cpu-in-a-dependency-group-ci-never-installs-python-stays-313) | torch on the CPU, in a dependency group CI never installs; Python stays 3.13 | accepted |
| [D13](decisions.md#d13--the-collection-named-vectors-ids-from-item-ids-a-versioned-name-behind-an-alias) | The collection: named vectors, ids from item ids, a versioned name behind an alias | accepted |
| [D14](decisions.md#d14--embedding-and-indexing-are-separate-steps-joined-by-a-file) | Embedding and indexing are separate steps joined by a file | accepted |
| [D15](decisions.md#d15--the-fake-encoder-in-ci-a-drift-check-for-the-real-one-on-the-laptop) | The fake encoder in CI, a drift check for the real one on the laptop | accepted |
| [D16](decisions.md#d16--abo-downloads-checked-against-the-servers-size-m1-follow-up) | ABO downloads checked against the server's size (M1 follow-up) | accepted |
| [D17](decisions.md#d17--the-search-api-fastapi-the-encoder-in-the-same-process) | The search API: FastAPI, the encoder in the same process | accepted |
| [D18](decisions.md#d18--contracts-and-errors) | Contracts and errors | accepted |
| [D19](decisions.md#d19--uploaded-pictures-are-checked-before-the-model-sees-them) | Uploaded pictures are checked before the model sees them | accepted |
| [D20](decisions.md#d20--queries-one-vector-per-request-keyword-filters-similar-items-by-stored-vector) | Queries: one vector per request, keyword filters, similar items by stored vector | accepted |
| [D21](decisions.md#d21--configuration-from-the-environment-qdrant-only-through-the-alias) | Configuration from the environment, Qdrant only through the alias | accepted |
| [D22](decisions.md#d22--tests-must-fail-a-fourth-required-check) | Tests must fail: a fourth required check | accepted |
| [D23](decisions.md#d23--latency-is-measured-on-the-laptop-and-reported-not-gated-yet) | Latency is measured on the laptop and reported, not gated (yet) | accepted |
| [D24](decisions.md#d24--eval-sets-from-the-slice-a-holdout-never-tuned-against-and-a-persons-judged-queries) | Eval sets from the slice, a holdout never tuned against, and a person's judged queries | accepted |
| [D25](decisions.md#d25--model-ab-siglip2-against-openclip-vit-b32-laion-2b-each-in-its-own-collection) | Model A/B: SigLIP2 against OpenCLIP ViT-B/32 LAION-2B, each in its own collection | accepted |
| [D26](decisions.md#d26--hybrid-scoring-rrf-over-the-two-vectors-and-qdrant-120s-bm25-on-the-item-names) | Hybrid scoring: RRF over the two vectors and Qdrant 1.20's BM25 on the item names | accepted |
| [D27](decisions.md#d27--pre-registered-rules-choose-the-model-and-the-scoring-the-profile-records-the-choice) | Pre-registered rules choose the model and the scoring; the profile records the choice | accepted |
| [D28](decisions.md#d28--gates-the-first-tuning-run-minus-002-the-holdout-is-reported-never-gated) | Gates: the first tuning run minus 0.02; the holdout is reported, never gated | accepted |
| [D29](decisions.md#d29--hnsw-and-quantization-measured-on-throwaway-copies-the-served-collection-keeps-the-defaults) | HNSW and quantization: measured on throwaway copies, the served collection keeps the defaults | accepted |
| [D30](decisions.md#d30--latency-gates-on-the-laptop-cpu) | Latency gates on the laptop CPU | accepted |
| [D31](decisions.md#d31--the-evals-code-is-tested-and-broken-on-purpose-the-eval-itself-runs-on-the-laptop) | The eval's code is tested and broken on purpose; the eval itself runs on the laptop | accepted |
| [D32](decisions.md#d32--one-image-for-the-api-and-the-ingest-job-the-model-baked-in-every-base-pinned-by-digest) | One image for the API and the ingest job, the model baked in, every base pinned by digest | accepted |
| [D33](decisions.md#d33--containers-run-hardened-and-a-script-checks-the-running-ones) | Containers run hardened, and a script checks the running ones | accepted |
| [D34](decisions.md#d34--images-are-scanned-the-gate-is-a-fixable-high-or-critical-finding) | Images are scanned; the gate is a fixable HIGH or CRITICAL finding | accepted |
| [D35](decisions.md#d35--the-ingest-job-embed-and-index-as-two-steps-in-two-containers-handing-over-a-file-with-its-digest) | The ingest job: embed and index as two steps in two containers, handing over a file with its digest | accepted |
| [D36](decisions.md#d36--two-qdrant-keys-the-api-reads-with-a-read-only-key) | Two Qdrant keys: the API reads with a read-only key | accepted |
| [D37](decisions.md#d37--the-gateway-stand-in-nginx-with-api-managements-policies-and-a-contract-both-must-pass) | The gateway stand-in: nginx with API Management's policies, and a contract both must pass | accepted |
| [D38](decisions.md#d38--topology-the-gateway-is-the-only-way-in-a-fifth-required-check-runs-the-lab) | Topology: the gateway is the only way in; a fifth required check runs the lab | accepted |
| [D39](decisions.md#d39--terraform-one-stack-module-planned-against-floci-az-never-applied) | Terraform: one stack module, planned against floci-az, never applied | accepted |
| [D40](decisions.md#d40--network-a-spoke-of-its-own-three-27-subnets-no-peering) | Network: a spoke of its own, three /27 subnets, no peering | accepted |
| [D41](decisions.md#d41--the-registry-and-the-data-services-private-endpoints-the-operators-address-only-images-by-digest) | The registry and the data services: private endpoints, the operator's address only, images by digest | accepted |
| [D42](decisions.md#d42--container-apps-an-internal-environment-the-api-reachable-from-apims-subnet-only) | Container Apps: an internal environment, the API reachable from APIM's subnet only | accepted |
| [D43](decisions.md#d43--one-identity-per-workload-roles-at-the-narrowest-scope-secrets-only-as-key-vault-references) | One identity per workload, roles at the narrowest scope, secrets only as Key Vault references | accepted |
| [D44](decisions.md#d44--the-ingest-job-on-azure-the-index-step-only-reading-a-sealed-file-from-blob-storage) | The ingest job on Azure: the index step only, reading a sealed file from blob storage | accepted |
| [D45](decisions.md#d45--qdrant-on-container-apps-one-replica-the-replicas-own-disk-rebuilt-by-the-index-job) | Qdrant on Container Apps: one replica, the replica's own disk, rebuilt by the index job | accepted |
| [D46](decisions.md#d46--api-management-standard-v2-the-gateway-contract-as-policy-files-held-to-the-stand-in-by-a-test) | API Management Standard v2: the gateway contract as policy files, held to the stand-in by a test | accepted |
| [D47](decisions.md#d47--the-iac-gate-checkov-conftest-on-the-plan-every-rule-broken-on-purpose-two-more-required-checks) | The IaC gate: Checkov, Conftest on the plan, every rule broken on purpose; two more required checks | accepted |
| [D48](decisions.md#d48--the-readme-is-the-reference-architecture-its-links-and-names-checked-by-tests) | The README is the reference architecture, its links and names checked by tests | accepted |
| [D49](decisions.md#d49--the-cost-estimate-azures-retail-prices-for-the-planned-stack-two-scenarios-nothing-deployed) | The cost estimate: Azure's retail prices for the planned stack, two scenarios, nothing deployed | accepted |
| [D50](decisions.md#d50--close-what-is-proven-what-is-not-and-the-open-notes) | Close: what is proven, what is not, and the open notes | accepted |
