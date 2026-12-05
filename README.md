# multimodal-catalog-search

Project 6 of the Cloud AI Architect portfolio: text-to-image, image-to-image and similar-item search over a
product catalog, with CLIP-family embeddings in [Qdrant](https://qdrant.tech/) and a search API shaped for Azure
Container Apps behind API Management.

**Status: M3 of M7.** Everything runs on the laptop; the Azure side is Terraform proven against
[floci-az](https://floci.io/floci-az/) and never applied (no Azure spend, [D1](docs/decisions.md)).
Decisions: [docs/decisions.md](docs/decisions.md) ([index](docs/decisions-index.md)).

| M | What | State |
|---|---|---|
| M1 | Repo, dataset slice (5,000 ABO listings, checksummed), Qdrant pinned with an API key, CI, protected `main` | done |
| M2 | Embeddings: SigLIP2 pinned by commit and hash, image + title vectors, versioned collection behind an alias | done |
| M3 | Search API (FastAPI): text, picture upload, similar items, keyword filters; checked uploads; tests-must-fail | done |
| M4 | Retrieval quality: eval and holdout sets, recall gates, model and index settings | |
| M5 | Hardened containers, ingest job, gateway stand-in | |
| M6 | Terraform: Container Apps, ACR, Key Vault, API Management; gated and planned against floci-az | |
| M7 | Reference architecture, cost estimate | |

## Run it (M1–M3)

```bash
cp .env.example .env && sed -i "s/^QDRANT_API_KEY=.*/QDRANT_API_KEY=$(openssl rand -hex 32)/" .env
docker compose up -d && uv sync && uv run --env-file .env python scripts/smoke_qdrant.py
./scripts/fetch-abo.sh && uv run python scripts/build_slice.py --check && uv run python scripts/fetch_images.py
uv run python scripts/fetch_model.py && uv run python scripts/embed_catalog.py
uv run --env-file .env python scripts/index_catalog.py
uv run pytest && uv run --env-file .env pytest -m integration && uv run pytest -m model
uv run python scripts/tests_must_fail.py
```

The API (one terminal; the model loads in ≈ 30 s), then a smoke test from another:

```bash
uv run --env-file .env uvicorn --factory catalog.api.app:create_app_from_env --host 127.0.0.1 --port 8000
uv run python scripts/api_smoke.py
```

`uv sync` installs the `embed` group too (torch for the CPU, open_clip; a few hundred MB); CI skips it and uses a
fake encoder. The model (1.5 GB) is downloaded once into `data/models/` and checked file by file against
[models/siglip2-b16-256.manifest](models/siglip2-b16-256.manifest).

## API

| Route | What |
|---|---|
| `POST /v1/search/text` | `{"query": "oak dining table", "limit": 10, "vector": "image", "filters": {"product_type": ["TABLE"]}}` |
| `POST /v1/search/image` | multipart: `file` (JPEG, PNG or WebP, at most 2 MB and 4,096 px a side), optional `limit`, `vector`, filters |
| `GET /v1/items/{item_id}/similar` | the item's nearest neighbours, itself left out; `limit`, `vector`, filters as query parameters |
| `GET /healthz`, `GET /readyz` | process up; model loaded and the `catalog` alias answering |

Errors are `{"error": ..., "fields": [...]}` and never repeat what was sent ([D18](docs/decisions.md)). The OpenAPI
document is at `/openapi.json`. Authentication belongs to API Management in front of it (M5 stand-in, M6).

## Data

A slice of the [Amazon Berkeley Objects](https://amazon-berkeley-objects.s3.amazonaws.com/index.html) dataset,
CC BY 4.0; attribution and what is (and isn't) in this repo: [DATA_LICENSE.md](DATA_LICENSE.md).

## Model

[`timm/ViT-B-16-SigLIP2-256`](https://huggingface.co/timm/ViT-B-16-SigLIP2-256) (SigLIP 2, Google; Apache-2.0),
through [open_clip](https://github.com/mlfoundations/open_clip), pinned to one commit ([D10, D11](docs/decisions.md)).
Weights are downloaded, never committed.
