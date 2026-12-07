# multimodal-catalog-search

Project 6 of the Cloud AI Architect portfolio: text-to-image, image-to-image and similar-item search over a
product catalog, with CLIP-family embeddings in [Qdrant](https://qdrant.tech/) and a search API shaped for Azure
Container Apps behind API Management.

**Status: done (M1–M7).** Everything runs on the laptop; the Azure side is Terraform proven against
[floci-az](https://floci.io/floci-az/) and never applied (no Azure spend, [D1](docs/decisions.md)). This README is
the reference architecture; the story in one page: [docs/case-study.md](docs/case-study.md). Decisions:
[docs/decisions.md](docs/decisions.md) ([index](docs/decisions-index.md)).

| M | What | State |
|---|---|---|
| M1 | Repo, dataset slice (5,000 ABO listings, checksummed), Qdrant pinned with an API key, CI, protected `main` | done |
| M2 | Embeddings: SigLIP2 pinned by commit and hash, image + title vectors, versioned collection behind an alias | done |
| M3 | Search API (FastAPI): text, picture upload, similar items, keyword filters; checked uploads; tests-must-fail | done |
| M4 | Retrieval quality: eval + holdout, judged queries, model A/B, BM25 hybrid, gates, HNSW/quantization measured | done |
| M5 | Hardened containers (model baked in, non-root, read-only), the ingest job in two steps, an APIM stand-in | done |
| M6 | Terraform: Container Apps, ACR, Key Vault, API Management; gated and planned against floci-az, never applied | done |
| M7 | Reference architecture (this README), cost estimate from Azure's retail prices, case study | done |

## Reference architecture

Search a catalog by words, by a picture, or "more like this item", behind one keyed gateway, with no secret in code,
config or Terraform state. On Azure (as planned, [D39–D47](docs/decisions.md)):

```mermaid
flowchart LR
  client["Client app<br/>subscription key"] -->|HTTPS| apim
  subgraph vnet["vnet-catalog (spoke, no peering)"]
    subgraph sa["snet-apim"]
      apim["apim-catalog<br/>API Management Standard v2<br/>key, 20 req/s, 2 MB, errors"]
    end
    subgraph sc["snet-aca: internal environment, mTLS"]
      api["ca-catalog-api<br/>FastAPI + SigLIP2 in-process<br/>1 to 3 replicas"]
      qdrant["ca-catalog-qdrant<br/>Qdrant, 1 replica"]
      job["caj-catalog-index<br/>manual job"]
    end
    subgraph sp["snet-pe: private endpoints"]
      acr["acrcatalog<br/>ACR Premium"]
      kv["kv-catalog<br/>Key Vault"]
      st["stcatalog<br/>embeddings file"]
    end
  end
  apim -->|"HTTPS, from snet-apim only"| api
  api -->|"read-only key"| qdrant
  job -->|"read-write key"| qdrant
  job -->|"its identity"| st
  api -.->|"pull, secret refs"| acr
  qdrant -.-> kv
  laptop["Operator laptop<br/>embed with no network,<br/>push image, upload file"] -->|"its address only"| acr
  laptop --> st
  vnet -.->|allLogs| law["log-slz-platform<br/>Project 1"]
```

A query's path: the client calls API Management with a subscription key; APIM checks the key, the rate (20 a
second per subscription, bursts of 40), the body size and the route, strips the key and forwards over the spoke to
the API, which only accepts APIM's subnet. The API embeds the query with the model baked into its image, searches
Qdrant through the alias `catalog` with a read-only key, and answers. Indexing is offline by design: the laptop
embeds the 5,000 pictures in a container with no network, seals the vectors with a sha256, uploads the file; the
index job fetches it with its own identity, checks the digest and loads Qdrant.

| Concern | How | Decisions | Proof |
|---|---|---|---|
| Retrieval quality | SigLIP2 kept over OpenCLIP by rules fixed before the numbers; text and picture search on the picture vector, similar items on both vectors fused (RRF); gates at tuning − 0.02, holdout reported | [D24–D31](docs/decisions.md) | [eval](docs/evidence/m4-eval.md), [holdout](docs/evidence/m4-holdout.md), [gate](docs/evidence/m4-gate.txt) |
| Search API | FastAPI, the encoder in-process, strict contracts, uploads checked by magic bytes, size and pixels, errors that never echo input | [D17–D23](docs/decisions.md) | [smoke and latency](docs/evidence/m5-gateway.txt) |
| Supply chain | model pinned by commit and file hashes; images by digest; OS updates at build; a Trivy gate on fixable HIGH/CRITICAL | [D11](docs/decisions.md), [D32](docs/decisions.md), [D34](docs/decisions.md), [D41](docs/decisions.md) | [model](docs/evidence/m2-model.txt), [scan](docs/evidence/m5-trivy.txt) |
| Runtime hardening | non-root, read-only root, no capabilities, no pip or uv at run time; the gateway is the only way in | [D33](docs/decisions.md), [D38](docs/decisions.md), [D42](docs/decisions.md) | [containers](docs/evidence/m5-containers.txt) |
| Gateway | API Management's policy as three files, held to the laptop's nginx stand-in by a parity test; the same contract suite runs against the stand-in | [D37](docs/decisions.md), [D46](docs/decisions.md) | [gateway](docs/evidence/m5-gateway.txt), [parity test](tests/unit/test_apim_parity.py) |
| Identity and secrets | one user-assigned identity per workload; Key Vault Secrets User per secret (the API reads one: Qdrant's read-only key); Terraform never writes a secret value | [D36](docs/decisions.md), [D43](docs/decisions.md) | [policies](infra/policy) |
| Network | a spoke of its own; internal environment; private endpoints for the registry, vault and storage, whose public endpoints deny all but the operator | [D40–D42](docs/decisions.md) | [the gate](docs/evidence/m6-iac-gate.txt) |
| Data and ingest | ABO under CC BY 4.0, checksummed; embedding offline and sealed; the index job checks the digest twice | [D2–D4](docs/decisions.md), [D35](docs/decisions.md), [D44](docs/decisions.md) | [ingest](docs/evidence/m5-ingest-index.txt) |
| Infrastructure as code | Terraform planned against floci-az; Checkov, Conftest on the plan, and every rule broken on purpose | [D39](docs/decisions.md), [D47](docs/decisions.md) | [static](docs/evidence/m6-iac-static.txt), [gate](docs/evidence/m6-iac-gate.txt) |
| Tests that must fail | 76 mutations of the code, the policies and the docs, each turning the unit tests red | [D22](docs/decisions.md), [D50](docs/decisions.md) | [mutations](docs/evidence/m7-mutations.txt) |
| Cost | list prices from Azure's Retail Prices API, two scenarios, no deployment | [D49](docs/decisions.md) | [estimate](docs/evidence/m7-cost.md) |

### Cost

From the Retail Prices API (UAE North, USD, list prices, no free grants; [D49](docs/decisions.md),
[the estimate](docs/evidence/m7-cost.md)):

| Scenario | Total |
|---|--:|
| One lab evening: up 4 hours, tested, destroyed | 9.15 USD |
| One month always on at the minimum replicas, light traffic | 859.15 USD |

API Management Standard v2 is 81 % of the month: the gateway is the price of a private backend (Basic v2 and
Consumption can't reach one). Next come the two always-on replicas (the API holds the 1.5 GB model, so it never
scales to zero) and ACR Premium (the tier with private endpoints). For a demo, Standard v2's cost is the reason to
deploy an evening at a time; for production it buys the SLA, VNet integration and the policies this design leans on.

### Limits (what is not proven)

- **Never deployed** ([D1](docs/decisions.md)). The Terraform is validated, scanned and planned against an
  emulator; Container Apps, Key Vault references, the identity endpoint and APIM's policy expressions have not met
  Azure. The gateway contract suite (`pytest -m gateway`) has run against the stand-in only.
- **Qdrant keeps its index on the replica's own disk** ([D45](docs/decisions.md)): a restart empties it until the
  index job runs. Production would use a managed Qdrant or a node with a disk.
- **"Similar" is graded partly on its own answer** ([D27](docs/decisions.md)): the eval defines similar items by
  their names, and `hybrid` searches the name vector too. If users mean "looks alike", re-judge.
- **Name-to-picture search sits just under its gate on the holdout** (recall@10 0.8175 against 0.8325, about two
  standard errors at n = 400): a 0.02 margin is narrow for that sample; not tuned against ([D28](docs/decisions.md)).
- The API image is 4.87 GB (the model is baked in) and carries 47 HIGH findings without a fix
  ([D34](docs/decisions.md)); embedding runs on a laptop CPU at about 4 pictures a second.

## Run it (M1–M4)

```bash
cp .env.example .env && for k in QDRANT_API_KEY QDRANT_READ_ONLY_API_KEY GATEWAY_KEY_PRIMARY GATEWAY_KEY_SECONDARY; do sed -i "s/^$k=.*/$k=$(openssl rand -hex 32)/" .env; done
docker compose up -d qdrant && uv sync && uv run --env-file .env python scripts/smoke_qdrant.py
./scripts/fetch-abo.sh && uv run python scripts/build_slice.py --check && uv run python scripts/fetch_images.py
uv run python scripts/fetch_model.py && uv run python scripts/embed_catalog.py
uv run --env-file .env python scripts/index_catalog.py
uv run pytest && uv run --env-file .env pytest -m integration && uv run pytest -m model
uv run python scripts/tests_must_fail.py
```

The eval (M4, laptop only; [eval/README.md](eval/README.md)): the challenger model indexed beside the served one,
the judged queries pooled and graded, then the rules choose the model and scoring and write the gates:

```bash
uv run python scripts/fetch_model.py --model openclip-b32-laion2b && uv run python scripts/embed_catalog.py --model openclip-b32-laion2b
uv run --env-file .env python scripts/index_catalog.py --model openclip-b32-laion2b --no-alias
uv run --env-file .env python scripts/eval_search.py pool && uv run python scripts/judge.py
uv run --env-file .env python scripts/eval_search.py compare --decide --evidence docs/evidence/m4-eval.md
uv run --env-file .env python scripts/eval_search.py gate --evidence docs/evidence/m4-gate.txt
```

The API (one terminal; the model loads in ≈ 30 s), then a smoke test from another:

```bash
uv run --env-file .env uvicorn --factory catalog.api.app:create_app_from_env --host 127.0.0.1 --port 8000
uv run python scripts/api_smoke.py
```

## Containers (M5)

The API and the ingest job are one image with the model baked in; the gateway stand-in (nginx, API Management's
policies) is the only way in ([D32–D38](docs/decisions.md)). The API isn't published: clients call the gateway on
127.0.0.1:8080 with a subscription key.

```bash
uv run python scripts/pin_images.py && uv run python scripts/build_image.py
docker compose --profile ingest run --rm -T ingest-embed && docker compose --profile ingest run --rm -T ingest-index
docker compose up -d --build --wait && uv run python scripts/container_check.py
uv run --env-file .env pytest -m gateway && uv run --env-file .env python scripts/api_smoke.py --gateway --gate
uv run python scripts/scan_images.py catalog-api:local catalog-gateway:local
curl -s -X POST 127.0.0.1:8080/v1/search/text -H "Ocp-Apim-Subscription-Key: $(grep ^GATEWAY_KEY_PRIMARY= .env | cut -d= -f2)" -H 'content-type: application/json' -d '{"query": "oak dining table", "limit": 3}'
```

| Container | Image | Network | Holds |
|---|---|---|---|
| `gateway` | nginx-unprivileged, `gateway/` | `edge` (127.0.0.1:8080) + `backend` | the two subscription keys |
| `api` | `catalog-api:local` | `backend` only (internal) | Qdrant's read-only key |
| `qdrant` | Qdrant 1.20.3, non-root | `backend` + `lab` (127.0.0.1:6333 for scripts) | the index |
| `ingest-embed` (job) | `catalog-api:local` | none | the pictures (read-only) → `embeddings` volume |
| `ingest-index` (job) | `catalog-api:local` | `backend` only | Qdrant's read-write key; the file, checked by sha256 |

Evidence: [image](docs/evidence/m5-image.txt), [containers](docs/evidence/m5-containers.txt),
[scan](docs/evidence/m5-trivy.txt), [ingest](docs/evidence/m5-ingest-index.txt),
[through the gateway](docs/evidence/m5-gateway.txt).

`uv sync` installs the `embed` group too (torch for the CPU, open_clip; a few hundred MB); CI skips it and uses a
fake encoder. The model (1.5 GB) is downloaded once into `data/models/` and checked file by file against
[models/siglip2-b16-256.manifest](models/siglip2-b16-256.manifest).

## Azure as code (M6)

The same containers as Container Apps behind API Management, in Terraform ([D39–D47](docs/decisions.md)): planned
against floci-az and gated, **never applied** (no Azure spend, [D1](docs/decisions.md)).

```bash
docker compose --profile iac up -d floci-az && ./scripts/iac.sh wait-floci && ./scripts/trust-floci-cert.sh
./scripts/iac.sh static && ./scripts/iac.sh gate
```

| Piece | What | Holds |
|---|---|---|
| `vnet-catalog-*` | a spoke of its own: `snet-aca`, `snet-apim`, `snet-pe` (/27 each), no peering | private DNS zones |
| `cae-catalog-*` | Container Apps environment, internal, mTLS, logs via Azure Monitor | `ca-catalog-api`, `ca-catalog-qdrant`, `caj-catalog-index` |
| `ca-catalog-api` | the M5 image by digest, 1–3 replicas, reachable from APIM's subnet only | Qdrant's read-only key (vault reference) |
| `ca-catalog-qdrant` | one replica, the replica's disk, environment-only; rebuilt by the index job | both keys |
| `caj-catalog-index` | manual job: fetch the sealed file from blob storage, then `index_catalog.py` | the read-write key |
| `apim-catalog-*` | API Management Standard v2, outbound VNet integration, [three policy files](infra/modules/apim/policies) | the subscription keys |
| ACR, Key Vault, storage | private endpoints; public endpoints deny all but the operator's address | images, the two keys, the file |

One user-assigned identity per workload, roles at the narrowest scope (a single secret, a single container);
diagnostics into Project 1's `log-slz-platform`. The gate: Checkov per env, Conftest rules on the plan, and 47
mutations of the plan that each rule must deny ([infra/policy](infra/policy), `scripts/iac_must_fail.py`); APIM's
policy is held to the nginx stand-in by [a parity test](tests/unit/test_apim_parity.py). Evidence:
[static checks](docs/evidence/m6-iac-static.txt), [the gate](docs/evidence/m6-iac-gate.txt).

## API

| Route | What |
|---|---|
| `POST /v1/search/text` | `{"query": "oak dining table", "limit": 10, "vector": "hybrid-bm25", "filters": {"product_type": ["TABLE"]}}` |
| `POST /v1/search/image` | multipart: `file` (JPEG, PNG or WebP, at most 2 MB and 4,096 px a side), optional `limit`, `vector`, filters |
| `GET /v1/items/{item_id}/similar` | the item's nearest neighbours, itself left out; `limit`, `vector`, filters as query parameters |
| `GET /healthz`, `GET /readyz` | process up; model loaded and the `catalog` alias answering |

`vector` is `image`, `title`, `hybrid` (both vectors, reciprocal rank fusion) or, for text, `hybrid-bm25` (plus
BM25 over the item names, Qdrant 1.20); left out, the default chosen by the eval applies
([src/catalog/profile.json](src/catalog/profile.json), [D26, D27](docs/decisions.md)).

Errors are `{"error": ..., "fields": [...]}` and never repeat what was sent ([D18](docs/decisions.md)). The OpenAPI
document is at `/openapi.json` (inside the lab only). Authentication belongs to API Management in front of it: the
gateway stand-in on the laptop, APIM's policy files in M6, both held to [tests/gateway](tests/gateway/test_gateway_contract.py)
([D37](docs/decisions.md)): a key in `Ocp-Apim-Subscription-Key`, the three routes above only, 20 requests a second
per subscription, gateway errors as `{"statusCode": ..., "message": ...}`.

## Data

A slice of the [Amazon Berkeley Objects](https://amazon-berkeley-objects.s3.amazonaws.com/index.html) dataset,
CC BY 4.0; attribution and what is (and isn't) in this repo: [DATA_LICENSE.md](DATA_LICENSE.md).

## Model

[`timm/ViT-B-16-SigLIP2-256`](https://huggingface.co/timm/ViT-B-16-SigLIP2-256) (SigLIP 2, Google; Apache-2.0),
through [open_clip](https://github.com/mlfoundations/open_clip), pinned to one commit ([D10, D11](docs/decisions.md)).
Weights are downloaded, never committed.

M4 compared it with [`laion/CLIP-ViT-B-32-laion2B-s34B-b79K`](https://huggingface.co/laion/CLIP-ViT-B-32-laion2B-s34B-b79K)
(OpenCLIP, MIT; [models/openclip-b32-laion2b.manifest](models/openclip-b32-laion2b.manifest)) under rules fixed
before the numbers ([D25, D27](docs/decisions.md)); the model served is the one in
[src/catalog/profile.json](src/catalog/profile.json). Results: [m4-eval.md](docs/evidence/m4-eval.md) (tuning),
[m4-holdout.md](docs/evidence/m4-holdout.md), [m4-ann.md](docs/evidence/m4-ann.md) (HNSW and quantization).
