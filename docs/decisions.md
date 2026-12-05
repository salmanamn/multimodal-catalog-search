# Decisions

## D1 — Scope: catalog search on the laptop, Azure as code only
- Project 6 of the Cloud AI Architect portfolio: text-to-image, image-to-image and similar-item search over a
  product catalog, with CLIP-family embeddings in Qdrant and a search API shaped for Azure Container Apps behind
  API Management. It fills the portfolio's vector and image search gap (Project 3 used Cosmos DB vector search for
  text, its D2 moved Qdrant here).
- **No Azure spend (Salman's rule, 2026-12-04):** no CI apply, no evening, nothing created in the subscription, no
  federated credentials or Project 1 bootstrap change. Everything runs in Docker on the laptop; the Container Apps
  and API Management Terraform (M6) is proven against floci-az only (fmt, validate, Checkov, the Conftest gate, a
  plan) and never applied. Free reads of `log-slz-platform` are allowed.
- No new Sentinel detection: nothing deploys, so there are no real logs to test one on (Project 2's rule).
- Milestones: M1 repo, dataset slice, Qdrant, CI → M2 embeddings → M3 search API → M4 retrieval quality → M5
  hardened containers and a gateway stand-in → M6 Terraform → M7 reference-architecture README and cost estimate.

## D2 — Dataset: Amazon Berkeley Objects, CC BY 4.0, images never committed
- ABO: 147,702 product listings with multilingual metadata (brand, colour, material, item name, product type, …) and
  398,212 catalog images; a real catalog rather than artworks (The Met, CC0) or scraped shop images of unclear
  origin (Kaggle Fashion Product Images, rejected).
- Licence: the dataset's page (`index.html`) and its licence file say **CC BY 4.0**; the AWS Open Data registry page
  still says CC BY-NC 4.0. `scripts/build_slice.py` reads `LICENSE-CC-BY-4.0.txt` and refuses to build a slice
  unless it names "Attribution 4.0 International"; the line it read is in `docs/evidence/m1-slice.txt`. This
  project is non-commercial, so it meets either reading.
- Attribution in `DATA_LICENSE.md` (Amazon.com for the data and images, the ABO paper for the dataset). The repo
  holds the slice's metadata and checksums only; images are downloaded unaltered into the gitignored `data/`.

## D3 — The slice: 20 product types × 250 listings, deterministic
- A listing is eligible with an English item name (en_US, else the first other `en_*` tag by name), a main image
  that the image index lists with a safe path (D4), and a product type. One listing per `item_id` (the first seen,
  archive order) and one per main image (the smallest `item_id`), so no picture appears twice.
- The 20 most common product types with at least 250 eligible listings (ties by name); 250 listings of each, drawn
  with `random.Random("<seed>:<type>")` from the type's listings sorted by `item_id`. String seeds are hashed with
  SHA-512, so the slice is the same on every machine; parameters `SLICE_TYPES`, `SLICE_PER_TYPE`, `SLICE_SEED` in
  `versions.env`.
- Committed: `dataset/slice.csv` (item id, image id, path, original image size, type, English colour, brand and name;
  text on one line). `build_slice.py --check` rebuilds it from the data and compares; unit tests check its shape.
- 5,000 images keep embedding on a laptop CPU within minutes (M2) and leave room for a held-out eval set (M4).

## D4 — Downloads: the metadata once, then only the slice's images, checksummed
- `scripts/fetch-abo.sh`: `archives/abo-listings.tar` (≈ 83 MB), `images/metadata/images.csv.gz` and the licence
  file, over anonymous HTTPS from the public bucket, resumable, retried, saved as served (gzip or plain; the readers
  take both). Checked against `dataset/sources.sha256` (written once with `--record`).
- `scripts/fetch_images.py`: `images/small/<path>` (largest side 256 px) for each slice row, 8 at a time, 5 tries on
  5xx and network errors (a 404 is final). Not the 3 GB archive of all small images.
- Every path must match `^[0-9a-f]{2}/[0-9a-f]{6,64}\.(jpg|png)$` before it becomes a URL or a file name (rows that
  don't are refused when the index is read), a file must be JPEG or PNG by its first bytes and match its suffix,
  at most 2 MB, written under a temporary name and renamed. `dataset/images.sha256` (sha256sum format, written once
  with `--record`) is verified on every later run; a mismatch is a failure, never an overwrite.
- CI downloads nothing: the unit tests check the committed files, not the images.

## D5 — Python 3.13 with uv, ruff and pytest; downloads with the standard library
- Same toolchain as Projects 3 and 7: Python 3.13 (`.python-version`), uv 0.13.8 in CI, ruff 0.17 (line length 120,
  rules E, F, I, B, UP, S, RUF), pytest 9.2; `uv.lock` committed and checked by `uv lock --check`.
- Runtime dependencies stay minimal: `qdrant-client` 1.20 (the server's minor). Downloads use `urllib` and
  `concurrent.futures`; no HTTP library until the API needs one (M3).
- Python 3.14 is reconsidered in M2 against the PyTorch and open_clip wheels.

## D6 — Qdrant on the laptop: pinned, non-root, loopback only, key required, no telemetry
- `qdrant/qdrant:v1.20.3-unprivileged` (latest on 2026-12-04; the variant that runs as a non-root user),
  pinned by its image-index digest: `scripts/pin_qdrant.py` pulls the tag and writes the digest into
  `versions.env`, `docker-compose.yml` and `ci.yml` together; `--check` (lint job) and a unit test refuse a
  mismatch or the all-zero placeholder.
- REST 6333 and gRPC 6334 published on 127.0.0.1 only; storage in the named volume `qdrant-storage`; 2 GB memory
  limit.
- `QDRANT__SERVICE__API_KEY` from the gitignored `.env` (32 random bytes, hex): the API refuses requests without it,
  and the code path is the one Azure needs. The probes (`/healthz`, `/livez`, `/readyz`) stay open. The key crosses
  plain HTTP to 127.0.0.1 only; on Azure TLS ends at API Management and the hop to Qdrant stays inside the
  Container Apps environment (M6). `QDRANT__TELEMETRY_DISABLED=true`.
- Proof: `scripts/smoke_qdrant.py` (probe open, no key 401, wrong key refused, a throwaway collection round trip),
  the same checks as `tests/integration/test_qdrant.py`.

## D7 — Evidence is written by the scripts
- `build_slice.py`, `fetch_images.py` and `smoke_qdrant.py` write their own summaries with `--evidence` (no shell
  redirects, so no terminal escape codes; Project 7's OSC 633 lesson). `tests/unit/test_evidence.py` requires each
  milestone's files, refuses escape codes, `@` and a missing final newline, and checks the success lines.

## D8 — A decisions index from day one
- `docs/decisions-index.md` is generated from the headings of this file by `scripts/decisions_index.py` (Project
  7's script), and `tests/unit/test_decisions.py` fails when the index is stale or a number is missing or repeated.
  A decision's status lives in the decision (`- **Status:** …`); updates are new decisions whose heading says
  `(updates Dx)`.

## D9 — CI and branch protection from the first milestone
- `.github/workflows/ci.yml`: `lint` (lockfile, ruff format and check, the Qdrant pin, the decisions index,
  shellcheck, actionlint), `unit` (pytest), `integration` (the pinned Qdrant as a service container with a CI-only
  key — a literal, not a secret, since there is nothing to protect — then the integration tests and the smoke
  report). `permissions: contents: read`, checkout without persisted credentials, no secrets.
- `main` protected by `scripts/protect-main.sh` (Project 7's script): PR required with 0 approvals, strict checks
  `lint`, `unit`, `integration` pinned to the GitHub Actions app, admins included, linear history, conversations
  resolved, no force-push or deletion. Dependabot for GitHub Actions, weekly, grouped.

## D10 — Index model: SigLIP2 ViT-B/16 at 256 px, behind an encoder interface
- `timm/ViT-B-16-SigLIP2-256` through open_clip (Apache-2.0, open_clip 4.2.2): one model embeds pictures and text
  into the same 768-dimensional space, so text-to-image, image-to-image and similar-item search use one index.
  SigLIP2's text side is multilingual (Gemma tokenizer), which keeps Arabic queries possible later.
- OpenCLIP ViT-B-32 (LAION-2B) is kept as M4's baseline for the model A/B, not indexed in M2.
- Code depends on `catalog.encoders.Encoder` (`embed_images`, `embed_texts`, `dim`, unit-length float32 rows):
  `OpenClipEncoder` on the laptop, `FakeEncoder` in CI (D15). A second model is a second manifest, a second
  embeddings file and a second collection version (D13), not a code change.

## D11 — Model files pinned by commit and by hash, loaded offline
- `models/<id>.manifest` names the Hugging Face repo, the commit (`fb14461786ff…`, never a branch) and every file the
  loader reads, with its size and hash: sha256 for the LFS files (the Hub's `lfs.oid`), git's blob sha1 for the small
  ones (the Hub's `oid`). Read twice from the Hub's tree API on 2026-12-05, before any download.
- `scripts/fetch_model.py --check-remote` compares the manifest with the Hub at that commit; a plain run downloads
  `resolve/<commit>/<file>` with resume (Range), never more bytes than the manifest says, into `<name>.part`, and
  renames only after size and hash match. Files land in the gitignored `data/models/<owner>--<name>/<commit>/`.
- Weights as safetensors only: `open_clip_pytorch_model.bin` (a pickle of the same weights) is never downloaded.
- Loading: `encoders.load()` re-checks every file, then open_clip's `local-dir:` loader with `HF_HUB_OFFLINE=1` and
  `TRANSFORMERS_OFFLINE=1` and `create_model_from_pretrained` (which raises instead of falling back to random weights).

## D12 — torch on the CPU, in a dependency group CI never installs; Python stays 3.13
- `embed` group: torch 2.15 and torchvision 0.29.2 from PyTorch's CPU index (`[[tool.uv.index]]`, `explicit = true`,
  so only those two come from it; no CUDA wheels), open-clip-torch 4.2, timm 1.0.31, transformers 5.26 (the
  tokenizer), pillow 13. `default-groups = ["dev", "embed"]`: `uv sync` on the laptop installs it; CI runs
  `uv sync --locked --no-group embed` and only `uv run --no-sync` (a unit test checks both).
- The lock covers Linux only (`environments`): the lab is WSL and the runners are Ubuntu.
- The project became a package (`src/catalog`, uv_build) so the scripts, the tests and the M3 API share one encoder,
  manifest and index module.
- Python 3.14 (D5's open point): torch 2.15 has cp314 wheels, but nothing here gains from it; stay on 3.13.

## D13 — The collection: named vectors, ids from item ids, a versioned name behind an alias
- One point per slice row, id `UUIDv5(NAMESPACE, "item:<item_id>")` (a unit test pins two values): indexing again
  replaces points, never duplicates them.
- Named vectors `image` (the picture) and `title` (the English item name), same model and size, cosine, in RAM;
  HNSW at Qdrant's defaults. Quantization and HNSW settings are M4's, measured.
- Payload: the slice row with `color` in lower case; empty colour and brand left out. Keyword payload indexes on
  `product_type`, `color`, `brand` for M3's filters. `item_name` is stored, not indexed; full-text/BM25 hybrid → M4.
- Collection `catalog-<model id>-v<INDEX_VERSION>`, searched through the alias `catalog` (`versions.env`). New model
  or new vector settings = new version, built beside the old one; the alias moves in one atomic call. An existing
  collection with other vector settings is refused, never altered.
- `scripts/index_catalog.py --evidence` checks counts (all, per type, through the alias, one colour filter), the
  payload index types, and for 50 seeded items that the stored vectors equal the file's and search finds them first.

## D14 — Embedding and indexing are separate steps joined by a file
- `scripts/embed_catalog.py` (needs the model) writes `data/embeddings/<model id>.npz`: item ids, `image` and
  `title` vectors (float32, unit length) and their provenance (model, commit, sha256 of `dataset/slice.csv`,
  library versions). It checks each picture against `dataset/images.sha256` before reading it, and reuses the file
  when model and slice match (`--force` to redo).
- `scripts/index_catalog.py` (no torch) loads that file into Qdrant and refuses one made from another model, commit
  or slice. CI exercises the same indexing code with fake vectors; M5's ingest job will be the same split.

## D15 — The fake encoder in CI, a drift check for the real one on the laptop
- CI never loads the model (no download, no torch): unit tests use `FakeEncoder` (vectors from a hash of the input)
  and qdrant-client's in-process mode; the integration job indexes fake vectors into the pinned Qdrant.
- On the laptop, `uv run pytest -m model` and `scripts/model_reference.py` embed probes made from code (a fixed
  256×256 picture and a sentence, `catalog/probe.py`) and compare them with `tests/model/reference-<id>.json`
  (written once with `--write`, committed): cosine ≥ 0.999, or a library upgrade changed the model's output. A red and
  a blue picture must each be nearest their own colour word, which catches a model that loads but is wired wrong.
- The reference is written only when the colour check passes, and a unit test ties it to the manifest's commit.

## D16 — ABO downloads checked against the server's size (M1 follow-up)
- `scripts/fetch-abo.sh` compares each finished download with the size the server announces (HEAD, Content-Length)
  and downloads the file again on a mismatch, before it can be recorded; `--sizes` compares the existing files
  without changing anything. M1's files were already backed by the published totals; this closes the gap for any
  future `--record`.

## D17 — The search API: FastAPI, the encoder in the same process
- `src/catalog/api/` (FastAPI 0.165, Starlette 1.10, Pydantic 2.14, uvicorn 0.55 without extras), started by
  uvicorn's `--factory catalog.api.app:create_app_from_env`. One process holds the model (≈ 1.5 GB of RAM after
  loading) and the Qdrant client; an encoder service was rejected: one caller, an extra hop and a second container
  for nothing yet. M5 packages this process as the container; M6 sizes Container Apps for it.
- Endpoints are plain `def` (FastAPI's thread pool), and model calls run under a lock: torch already spreads one
  batch over every core, so two at once only compete.
- On the laptop it runs as a host process on 127.0.0.1:8000 until M5's container. No authentication in the app:
  callers are authenticated by API Management (M6) and, on the laptop, by the gateway stand-in (M5).

## D18 — Contracts and errors
- `POST /v1/search/text` (JSON `TextSearch`), `POST /v1/search/image` (multipart: one `file` plus `limit`, `vector`
  and repeatable `product_type`, `color`, `brand` fields), `GET /v1/items/{item_id}/similar` (same as query
  parameters), `GET /healthz`, `GET /readyz`. A result: item id, score, product type, name, colour, brand and
  `image_url` (the ABO small image, built only from paths matching the slice's path rule).
- Requests refuse unknown fields (`extra="forbid"`); `query` 1–200 characters after trimming, `limit` 1–50,
  `vector` `image` (default) or `title`, at most 20 values per filter field of at most 100 characters.
- Errors are `{"error": <fixed text>, "fields": [...]}`. Field paths use known field names and list positions only;
  any other key becomes `<unknown>`, broken JSON `<body>`: nothing the client sent comes back (FastAPI's default 422
  echoes the input). Unknown or malformed item ids are 404. Qdrant failures are 503 `search backend unavailable`,
  logged by exception class only.

## D19 — Uploaded pictures are checked before the model sees them
- Request bodies are capped by FastAPI's `max_body_size`: 16 KB for JSON and query requests, 2 MB + 64 KB for the
  upload route, checked while the body streams in (a declared Content-Length over the cap is refused at once).
  This one 413 is Starlette's plain text `Content Too Large`, sent before the app's handlers run.
- Then: at most 2 MB; JPEG, PNG or WebP by magic bytes (the file name and declared type are ignored); Pillow opens it
  with that format only, decompression-bomb warnings raised as errors; at most 4,096 px on a side; a full decode
  (truncated files fail). Statuses: 400 unreadable or empty, 413 too large, 415 other formats. Multipart parsing
  allows one file and short form fields.

## D20 — Queries: one vector per request, keyword filters, similar items by stored vector
- Text queries search the `image` vectors by default (text-to-picture is the point of a CLIP-family model);
  `vector: "title"` compares with item names. Picture uploads search `image` by default.
- Filters: within a field any listed value matches (`MatchAny`), fields combine with AND; colour is lower-cased like
  the payload (D13). Similar items take the item's stored vector (`retrieve`), then search with the item excluded
  by id (`HasIdCondition` in `must_not`), so the item never appears as its own neighbour.
- Mixing the two vectors (and BM25) in one query is M4's question, decided by the eval.

## D21 — Configuration from the environment, Qdrant only through the alias
- `QDRANT_URL`, `QDRANT_API_KEY` (at least 32 characters, or the app refuses to start), `INDEX_ALIAS` (default
  `catalog`), `ENCODER` (a model id with a manifest, default `siglip2-b16-256`, or `fake` with `FAKE_DIM`),
  `IMAGE_BASE` (https only), `ENCODER_THREADS`. The same names become Container Apps settings and Key Vault
  references in M6.
- The app never names a collection: a re-index (D13) moves the alias and the API follows. `/readyz` answers 200 only
  when the alias resolves to at least one point; `/healthz` only says the process runs.
- CI and the unit tests run the app with the fake encoder: unit tests over qdrant-client's in-process mode, the
  integration job against the pinned Qdrant with a throwaway collection and alias (real payload indexes and a wrong
  key → 503). `scripts/api_smoke.py` checks the real model and index on the laptop and writes
  `docs/evidence/m3-api.txt`.

## D22 — Tests must fail: a fourth required check
- `scripts/tests_must_fail.py` copies the repository (without `.git`, `.venv`, `data/`), puts the copy's `src/` first
  on `PYTHONPATH`, and applies 17 mutations one at a time — upload limits and formats, the result limit, unknown
  fields, echoed input, colour case, similar items including themselves, unsafe image URLs, a short Qdrant key,
  readiness on an empty collection, the point-id prefix, unverified or unbounded model files, unchecked pictures,
  loose ABO paths. Each must turn the unit tests red; a survivor or an anchor that no longer matches once (STALE)
  fails the job. `test_evidence.py` is left out of those runs (it checks files the laptop writes, this report
  included).
- CI job `tests-must-fail`, required by `scripts/protect-main.sh` with the other three; a unit test keeps the
  script's list equal to the workflow's jobs. New protected behaviour = a test and a mutation in the same PR.

## D23 — Latency is measured on the laptop and reported, not gated (yet)
- `scripts/api_smoke.py` times 20 text, 10 picture and 20 similar queries against the real model and index and
  reports p50 and p95 in `docs/evidence/m3-api.txt`. M4 sets the gates, with the eval, once the model and index
  settings are chosen; CPU numbers here are the laptop's, not Container Apps'.
