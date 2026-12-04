# multimodal-catalog-search

Project 6 of the Cloud AI Architect portfolio: text-to-image, image-to-image and similar-item search over a
product catalog, with CLIP-family embeddings in [Qdrant](https://qdrant.tech/) and a search API shaped for Azure
Container Apps behind API Management.

**Status: M1 of M7.** Everything runs on the laptop; the Azure side is Terraform proven against
[floci-az](https://floci.io/floci-az/) and never applied (no Azure spend, [D1](docs/decisions.md)).
Decisions: [docs/decisions.md](docs/decisions.md) ([index](docs/decisions-index.md)).

| M | What | State |
|---|---|---|
| M1 | Repo, dataset slice (5,000 ABO listings, checksummed), Qdrant pinned with an API key, CI, protected `main` | done |
| M2 | Embeddings: pinned model, batch indexing into Qdrant | |
| M3 | Search API: text, image upload, similar items, filters | |
| M4 | Retrieval quality: eval and holdout sets, recall gates, model and index settings | |
| M5 | Hardened containers, ingest job, gateway stand-in | |
| M6 | Terraform: Container Apps, ACR, Key Vault, API Management; gated and planned against floci-az | |
| M7 | Reference architecture, cost estimate | |

## Run it (M1)

```bash
cp .env.example .env && sed -i "s/^QDRANT_API_KEY=.*/QDRANT_API_KEY=$(openssl rand -hex 32)/" .env
docker compose up -d && uv sync && uv run --env-file .env python scripts/smoke_qdrant.py
./scripts/fetch-abo.sh && uv run python scripts/build_slice.py --check && uv run python scripts/fetch_images.py
uv run pytest && uv run --env-file .env pytest -m integration
```

## Data

A slice of the [Amazon Berkeley Objects](https://amazon-berkeley-objects.s3.amazonaws.com/index.html) dataset,
CC BY 4.0; attribution and what is (and isn't) in this repo: [DATA_LICENSE.md](DATA_LICENSE.md).
