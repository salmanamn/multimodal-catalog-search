# Decisions index

Generated from the headings of [decisions.md](decisions.md) by `scripts/decisions_index.py`; don't edit it by
hand. `tests/unit/test_decisions.py` fails when this file and the headings disagree, or when a number is
missing or used twice.

23 decisions (D1–D23): 0 updated by a later one, 0 with a status of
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
