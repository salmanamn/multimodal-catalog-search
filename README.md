# multimodal-catalog-search

Project 6 of the Cloud AI Architect portfolio: text-to-image, image-to-image and similar-item search over a
product catalog, with CLIP-family embeddings in [Qdrant](https://qdrant.tech/) and a search API shaped for Azure
Container Apps behind API Management.

**Status: M4 of M7.** Everything runs on the laptop; the Azure side is Terraform proven against
[floci-az](https://floci.io/floci-az/) and never applied (no Azure spend, [D1](docs/decisions.md)).
Decisions: [docs/decisions.md](docs/decisions.md) ([index](docs/decisions-index.md)).

| M | What | State |
|---|---|---|
| M1 | Repo, dataset slice (5,000 ABO listings, checksummed), Qdrant pinned with an API key, CI, protected `main` | done |
| M2 | Embeddings: SigLIP2 pinned by commit and hash, image + title vectors, versioned collection behind an alias | done |
| M3 | Search API (FastAPI): text, picture upload, similar items, keyword filters; checked uploads; tests-must-fail | done |
| M4 | Retrieval quality: eval + holdout, judged queries, model A/B, BM25 hybrid, gates, HNSW/quantization measured | done |
| M5 | Hardened containers, ingest job, gateway stand-in | |
| M6 | Terraform: Container Apps, ACR, Key Vault, API Management; gated and planned against floci-az | |
| M7 | Reference architecture, cost estimate | |

## Run it (M1–M4)

```bash
cp .env.example .env && sed -i "s/^QDRANT_API_KEY=.*/QDRANT_API_KEY=$(openssl rand -hex 32)/" .env
docker compose up -d && uv sync && uv run --env-file .env python scripts/smoke_qdrant.py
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

`uv sync` installs the `embed` group too (torch for the CPU, open_clip; a few hundred MB); CI skips it and uses a
fake encoder. The model (1.5 GB) is downloaded once into `data/models/` and checked file by file against
[models/siglip2-b16-256.manifest](models/siglip2-b16-256.manifest).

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
document is at `/openapi.json`. Authentication belongs to API Management in front of it (M5 stand-in, M6).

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
