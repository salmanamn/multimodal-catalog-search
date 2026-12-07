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

## D24 — Eval sets from the slice, a holdout never tuned against, and a person's judged queries
- `catalog/evalsets.py` splits the slice per product type with a fixed seed (`EVAL_SEED` 6): 20 items per type for
  tuning (400) and the next 20 for the holdout (400), disjoint, the same on every machine.
- Three tasks need no person: an item's **name finds its picture** (scored against pictures only: its own name, or
  BM25 over it, would find the item's own words — a leak, not a measurement); an **augmented copy of its picture**
  (crop 80 to 95 %, mirrored half the time, 70 to 100 % size, JPEG 60 to 85, seeded by the item id) finds the item;
  an item's **variants** — names sharing at least 70 % of their words once brand and colour words are removed, the
  same product in another colour, size or design (2,057 of the 5,000 items have one; 155 of the tuning items) — are what `/similar` should
  return. Relevance is never "same product_type": the types overlap (M1).
- About 30 shopping queries written by Salman (`eval/queries.jsonl`) are graded 0/1/2 on the pooled results of both
  models and every text scoring (the top 10 of each, as every metric is @10: `eval/pool.jsonl`) with
  `scripts/judge.py`; the judgements are committed (`eval/judgements.jsonl`). There is one set of judged queries, so
  nDCG is a tuning number only; the holdout reports the three automatic tasks.
- Metrics (`catalog/metrics.py`): recall@10 and MRR@10 for the automatic tasks, nDCG@10 (gain 2^grade − 1, ideal
  from every judgement of the query, unjudged = 0) with judged@10 beside it.

## D25 — Model A/B: SigLIP2 against OpenCLIP ViT-B/32 LAION-2B, each in its own collection
- The challenger `laion/CLIP-ViT-B-32-laion2B-s34B-b79K` is pinned like D11 by `models/openclip-b32-laion2b.manifest`:
  commit `1a25a446…f9b435cf`, MIT, dim 512, two files (`open_clip_config.json` 604 B, git blob `1b6eff34…`;
  `open_clip_model.safetensors` 605,143,316 B, sha256 `ac4f8c4b…2656e6`); no pickles, no tokenizer files (open_clip's
  own tokenizer is in the package). It loads through the same `OpenClipEncoder` (`local-dir:`, offline).
- Embedded (`embed_catalog.py --model`) and indexed (`index_catalog.py --model … --no-alias`) as
  `catalog-openclip-b32-laion2b-v1` beside SigLIP2's collection; the alias moves only if the rules say so (D27).
- Its model card calls any deployed use "currently out of scope" (no licence restriction). If it wins in the lab,
  M6 has to revisit that before it is served on Azure; SigLIP2 (Apache-2.0) has no such note.

## D26 — Hybrid scoring: RRF over the two vectors and Qdrant 1.20's BM25 on the item names
- Qdrant 1.20 scores BM25 directly on a full-text payload index (`scoring: bm25`): no sparse vectors, no tokenizer
  or IDF table of ours. `item_name` gets that index (word tokenizer, lower case, no stemming or stopwords: the
  in-process client implements only the default tokenization, so the unit tests run the same scoring the server
  does). Adding the index to the existing collection needs no new version; `index.verify` checks it.
- A request's `vector`: `image`, `title`, `hybrid` (both vectors) or `hybrid-bm25` (both plus BM25, text queries
  only; pictures and similar items answer 422). Fused queries send one prefetch per source, each with the request's
  filter, 50 candidates each, merged by RRF with k = 60 (given explicitly; Qdrant's default k is smaller). BM25 is
  queried with k1 1.2 and b 0.75, also explicit. Hybrid scores are fused ranks (≈ 0.03), not cosines.

## D27 — Pre-registered rules choose the model and the scoring; the profile records the choice
- Written before any number was seen, applied by `scripts/eval_search.py compare --decide` on the tuning split only:
  the challenger replaces the incumbent only if its judged nDCG@10 is at least 0.02 higher and neither known-item
  recall@10 (name, picture) is more than 0.02 lower; per kind of query the scoring is the simplest candidate within
  0.01 of the best (nDCG@10 for text; MRR@10 for pictures and similar items; simpler = image, title, hybrid,
  hybrid-bm25). `/similar` chooses between `image` and `hybrid` only: `title` would be graded on its own answer (the
  variants are defined by the names). The rules refuse to decide with fewer than 25 judged queries or a judged@10
  below 0.95 for any candidate.
- The choice lands in `src/catalog/profile.json` (model + default scoring per kind of query), which the API reads
  for its defaults (`TEXT_VECTOR`, `IMAGE_VECTOR`, `SIMILAR_VECTOR`, `ENCODER` still override); if the model
  changes, `versions.env INDEX_MODEL` changes with it and the next `index_catalog.py` moves the alias. A unit test
  keeps the two equal; a drift reference is written for both models, so either can be served.

## D28 — Gates: the first tuning run minus 0.02; the holdout is reported, never gated
- `compare --decide` writes `eval/gates.json`: the chosen configuration's tuning numbers minus 0.02 (recall@10 and
  MRR@10 of the three automatic tasks, nDCG@10 of the judged queries). `eval_search.py gate` re-measures that
  configuration through the alias and fails below any gate, or if the alias or the gates don't match the profile
  (`docs/evidence/m4-gate.txt`). It runs on the laptop after any change to the model, the index or the scoring.
- The holdout (`compare --split holdout`) is reported beside the gates and can't decide (`--decide` refuses it). A
  fix made because of a holdout number needs a new holdout first (Project 3's D12).

## D29 — HNSW and quantization: measured on throwaway copies, the served collection keeps the defaults
- At 5,000 points one float32 vector set is 15 MB (SigLIP2) or 10 MB (OpenCLIP): under Qdrant's 20,000 KB
  plain-index threshold per segment, so the served collection is searched exactly and `m`/`ef` change nothing.
  `eval_search.py ann` records its indexed-vector count to show it.
- For M6's sizing it builds throwaway copies with HNSW forced (thresholds 10 KB, two segments): float32 m 16 and
  m 32, scalar int8 with rescoring, and Qdrant 1.20's TurboQuant `turbo8` storage; each at hnsw_ef 32 and 128, with
  overlap@10 against exact float32 search (numpy) and per-query latency, into `docs/evidence/m4-ann.md`. The
  smallest variant with overlap@10 ≥ 0.99 at hnsw_ef 128 is the sizing input; nothing changes in M4.

## D30 — Latency gates on the laptop CPU
- `scripts/api_smoke.py --gate`: p95 at most 150 ms for text, 400 ms for a picture upload, 50 ms for similar items
  (`versions.env LATENCY_P95_*`), measured with the profile's default scoring — about twice M3's p95 (75 / 265 /
  12 ms), a regression guard, not a service level. Container Apps' CPU is another machine: M6 measures again.

## D31 — The eval's code is tested and broken on purpose; the eval itself runs on the laptop
- CI unit-tests the metrics on hand-worked numbers, the split, augmentation, variants, the rules and the gates, and
  hybrid scoring over in-process Qdrant; the integration job checks the BM25 index and fused queries on the real
  server. `tests_must_fail.py` adds 17 mutations (34 in all): metric formulas, split overlap and seed, augmentation,
  variants, the model margin and recall guard, the simplest-candidate rule, the judged-query minimum, the gate
  direction, a holdout that decides, unfiltered prefetches, BM25 dropped from `hybrid-bm25`, an ignored latency gate.
- The eval needs the models, so it runs on the laptop only; its outputs are committed: `eval/` (queries, pool,
  judgements, gates), `src/catalog/profile.json`, and `docs/evidence/m4-eval.md`, `m4-holdout.md`, `m4-ann.md`,
  `m4-gate.txt`, `m4-api.txt`, `m4-mutations.txt`.

## D32 — One image for the API and the ingest job, the model baked in, every base pinned by digest
- One multi-stage `Dockerfile`, two targets. `api` (the laptop's): the lock's main dependencies plus the `embed` group
  (torch for the CPU, open_clip), and the search profile's model copied in as its own layer from a BuildKit named
  context (`--build-context model=data/models/<repo>/<revision>`), then checked file by file against its manifest
  during the build (`scripts/fetch_model.py --offline`). `api-ci` (CI's): no torch, no model, `ENCODER=fake`; the
  same base, layout, user and command. `scripts/build_image.py` builds `api` as `catalog-api:<version>` and
  `catalog-api:local` and writes `docs/evidence/m5-image.txt`.
- The model is part of the image, not mounted or downloaded at start: the image digest then names the exact model,
  the API needs no network or storage to start, and M6's Container Apps revision pulls one artefact. The price is a
  large image (a few GB: the venv with torch, and the model's 1.5 GB; `m5-image.txt` has the sizes), built and
  scanned on the laptop only.
- Base: `python:3.13.18-slim-trixie`, the laptop's Python, Debian 13 slim. Rejected: distroless (its Python is
  Debian's 3.13 build, a different interpreter path, so uv's venv breaks) and Chainguard's free images (`latest`
  only). The builder installs uv 0.13.8 with pip and runs `uv sync --locked --no-default-groups [--group embed]`
  twice (dependencies, then the project), so a code change doesn't reinstall torch.
- /app mirrors the repo (`src/`, `scripts/`, `models/*.manifest`, `dataset/`, `versions.env`) and the project is
  installed editable, so the package finds `models/` and `data/` exactly as on the laptop (the list of choices said
  `--no-editable`; editable keeps `catalog.ROOT` true without a new setting). The build context is an allowlist
  (`.dockerignore`): no `data/`, `.env` or `.git` reaches the builder.
- `scripts/pin_images.py` replaces M1's `pin_qdrant.py`: it pulls `QDRANT`, `PYTHON` and `NGINX` (`versions.env
  <NAME>_IMAGE`), writes each digest into `versions.env` and the one file reference each (compose and `ci.yml`, the
  `Dockerfile`, `gateway/Dockerfile`); `--check` runs in `lint`.

## D33 — Containers run hardened, and a script checks the running ones
- Runtime stages have no pip (uninstalled, `ensurepip` removed), no uv and no compiler, and run as uid/gid
  10001 (`USER 10001:10001`, the last instruction of the shared base). Caches and `HOME` point at `/tmp`;
  `HF_HUB_OFFLINE` and `TRANSFORMERS_OFFLINE` are set in the image. uvicorn runs one worker with `--no-server-header`.
- Compose gives the API, the gateway and both ingest steps one anchor: `read_only: true`, `cap_drop: [ALL]`,
  `no-new-privileges`, `/tmp` as a 64 MB tmpfs; plus memory and process limits per service (no CPU cap: the laptop's
  core count varies, and Container Apps sets vCPU in M6). Qdrant keeps its own non-root image and drops every
  capability too; its storage needs writing, so its root filesystem stays as it is.
- `scripts/container_check.py` checks what Docker actually runs (`docker inspect`, and `scripts/probe_container.py`
  executed inside each container): user, read-only root, capabilities, no-new-privileges, limits, tmpfs, networks,
  published ports, health; inside, the uid, nothing writable but `/tmp`, no route to the internet, Qdrant reachable
  only where it should be, no package installer. The ingest services are started once with a sleep for this.
  Evidence `m5-containers.txt`; CI runs the same script.
- The API's healthcheck: timeout 10 s, start period 300 s (checking and loading the model in the container takes
  more than 120 s; M5's first run).

## D34 — Images are scanned; the gate is a fixable HIGH or CRITICAL finding
- Trivy (`versions.env TRIVY_VERSION` 0.76.2) scans with `--scanners vuln`; `scripts/scan_images.py` reports every
  severity split into "a fix exists" and "no fix yet", and fails on any HIGH or CRITICAL finding that has a fix.
  Unfixed findings are counted, not gated: nothing can be upgraded to remove them, and a gate on them would stay red.
- CI installs Trivy from its GitHub release with `scripts/install-trivy.sh`, which checks the tarball against
  `TRIVY_SHA256` recorded in this repo (not against the release's own checksum file at install time), and scans the
  `api-ci` image and the gateway. The laptop scans the full `api` image (torch, the model) and the gateway:
  `m5-trivy.txt`. A finding that appears later (a new advisory for a pinned base) turns the gate red on the next
  run: re-pin the base (`pin_images.py`) or upgrade the package, then build again.
- OS security updates are applied at build (`apt-get upgrade`, `apk upgrade`): the official images lagged the
  distributions' fixes (first scan: 7 and 10 fixable HIGH), so an image now depends on its build date; the scan gate
  checks every build. Trivy's limit is 60 minutes (the 4.9 GB image took ≈ 17).

## D35 — The ingest job: embed and index as two steps in two containers, handing over a file with its digest
- Both steps run the image of D32 with another command: `ingest-embed` (`scripts/embed_catalog.py`) and
  `ingest-index` (`scripts/index_catalog.py`), one-shot compose services under the profile `ingest`. The same image
  as the API, so documents and queries are encoded by the same bytes; `scripts/compare_embeddings.py` checks the
  container's vectors against the laptop's M2 file (every row's cosine ≥ 0.9999: `m5-embeddings-match.txt`), so
  M4's quality numbers hold for the image.
- `ingest-embed` has **no network at all** (`network_mode: none`): the model is in the image, the pictures are
  mounted read-only. It writes `<model>.npz` and `<model>.npz.sha256` into the named volume `embeddings`.
  `ingest-index` mounts that volume read-only, never the pictures, reaches Qdrant over `backend` with the read-write
  key, and reads the file only through `vectors.load_checked` (a missing or different digest stops it before
  Qdrant). Then upsert, verify, alias, as in D13 — re-runs replace the same points (UUIDv5) in the current
  collection version; a collection per run (blue/green) is left out because versions change with the layout only.
- The steps print their summaries; the laptop redirects each container's output into its evidence file (the root
  filesystem is read-only, so nothing is written inside). In M6 the same two commands become a Container Apps job's
  steps with Azure Files in place of the volume. A file from before M5 (no digest) is sealed by `embed_catalog.py`
  when it reuses it; a file whose digest differs is embedded again.

## D36 — Two Qdrant keys: the API reads with a read-only key
- Qdrant 1.20 accepts a second key, `service.read_only_api_key` (`QDRANT__SERVICE__READ_ONLY_API_KEY`): reads and
  searches only, every write answered 403. The API container gets that key; the read-write key stays with the
  indexer and the laptop's scripts and tests. A leaked or misused API container can't change the index.
- `.env` holds both (`QDRANT_READ_ONLY_API_KEY` is new); CI's integration service has both as throwaway literals,
  and `tests/integration/test_qdrant_keys.py` checks reads, four kinds of write refused with 403, and the API
  serving with the read-only key. In M6 they become two Key Vault secrets, one per app identity.

## D37 — The gateway stand-in: nginx with API Management's policies, and a contract both must pass
- `nginxinc/nginx-unprivileged:1.31.7-alpine-slim` (mainline, uid 101), pinned by digest, built from `gateway/` with
  its own `nginx.conf` (every temporary file under `/tmp`) and one template rendered at start into `/tmp/conf.d`.
  Rejected: Envoy (more configuration for the same job), a Python proxy (not a gateway), APIM's self-hosted gateway
  container (it needs a paid APIM instance, D1).
- Policies, chosen to match what M6's APIM policy will do: only the API's three operations are routed (`POST
  /v1/search/text`, `POST /v1/search/image`, `GET /v1/items/{id}/similar`; the API's health, OpenAPI and docs routes
  stay inside); a subscription key in `Ocp-Apim-Subscription-Key`, one of two (primary and secondary, for rotation),
  compared exactly (nginx compares a map's plain strings ignoring case, so the keys are anchored regular
  expressions), never forwarded; a rate limit per subscription (20 requests a second, bursts of 40, then 429 with
  `Retry-After`); bodies up to 2 MB + 64 KB; `X-Request-Id` on every response and to the backend; no server version;
  the API's own JSON errors pass through, the gateway's own errors are JSON in APIM's shape
  (`{"statusCode", "message"}`); APIM's built-in `/status-0123456789abcdef` answers without a key. The access log
  holds the operation and the subscription's name, never the key or the query string.
- `gateway/05-check-keys.sh` runs before the template is rendered (the image's entrypoint stops on its failure):
  both keys present, 32 to 100 characters of `[A-Za-z0-9_-]`, different from each other. An empty key would match
  a request that sends none.
- `tests/gateway/test_gateway_contract.py` (`-m gateway`, 23 tests) needs only a base URL and two keys: it runs
  against the stand-in on the laptop and in CI now, and against APIM in M6. `scripts/api_smoke.py --gateway` runs
  M4's smoke and latency gates through it: `m5-gateway.txt`.

## D38 — Topology: the gateway is the only way in; a fifth required check runs the lab
- Networks: `edge` (the gateway, published on 127.0.0.1:8080), `backend` (internal: no route out; the gateway, the
  API, Qdrant, the indexer), `lab` (Qdrant's 127.0.0.1 ports for the laptop's scripts and tests). The API has no
  published port; the embedder has no network. Docker publishes ports only from a network with a route out, hence
  `lab` and `edge`.
- CI's fifth required check, `containers`: build `api-ci`, `docker compose up --wait` (Qdrant, the API, the
  gateway, hardened as on the laptop), index fake vectors (`scripts/seed_fake.py`, which refuses to replace a real
  model's index), `container_check.py`, the gateway contract, Trivy on both images. `protect-main.sh` requires it.
- Unit tests read the `Dockerfile`, `.dockerignore`, compose, the gateway's files and the CI job, and run the key
  check script; `tests_must_fail.py` adds 19 mutations (53 in all): root user, pip left in, the model unchecked in
  the build, a writable root, the API with the write key, a network for the embedder, a backend with a route out,
  the digest unchecked or a changed file reused, seeding over a real index, the key compared ignoring case or
  forwarded, no rate limit, every route forwarded, short or equal keys, a root user accepted by the check, the scan
  gate ignoring fixes, Trivy installed unchecked.

## D39 — Terraform: one stack module, planned against floci-az, never applied
- `infra/modules/` holds one module per concern (`network`, `private_endpoint`, `registry`, `keyvault`, `storage`,
  `containerapps`, `apim`) and `stack`, the composition root both envs call. `infra/envs/local` points azurerm at
  floci-az and is only ever planned (the gate, D47). `infra/envs/azure` is the same stack configured for real Azure
  and is validated and scanned only: it has no backend, no state key and no tfvars, and nothing plans it against
  Azure — no federated credentials or Project 1 bootstrap change either (D1). A deployment would add those, as
  Projects 3 to 7 did.
- Versions: floci-az **0.18.0** (2026-11-30; 0.17.0 and 0.18.0 added Key Vault references in Container Apps,
  stored role assignments and APIM product policies), pinned by digest through `pin_images.py --only FLOCI` in
  `docker-compose.yml` (profile `iac`) and CI; azurerm `~> 4.81` (4.81.0 is the last 4.x; 5.x is out but floci-az's
  support for it is unproven, and Projects 1 to 7 use 4.x); Terraform 1.17.1, Checkov 3.4.3 and Conftest 0.71.1 —
  Project 7's versions, already on the laptop.
- Names are known at plan time: a six-character suffix from `sha1(subscription/env)` for the globally unique ones
  (`acrcatalog<suffix>`, `kv-catalog-<suffix>`, `stcatalog<suffix>`, `apim-catalog-<suffix>`). Region `uaenorth`
  (Standard v2 and workload-profile environments are offered there).

## D40 — Network: a spoke of its own, three /27 subnets, no peering
- `vnet-catalog-<env>` 10.62.0.0/24: `snet-aca` (delegated to `Microsoft.App/environments`, the documented /27
  minimum for a workload-profiles environment), `snet-apim` (delegated to `Microsoft.Web/serverFarms`, Standard v2's
  outbound integration, with the NSG it requires and its Key Vault outbound rule), `snet-pe` (private endpoints,
  network policies on: inbound 443 from `snet-aca` only, everything else denied). Default outbound access off.
- Not peered with Project 1's hub: nothing there is needed, and APIM reaches the backend over this VNet. Private DNS
  zones for the registry, the vault and blob storage are linked to the spoke; the environment's own zone (D42)
  lives in its module.
- The environment's subnet keeps the default NSG rules: who may call the API is enforced by its ingress restriction
  (D42). Tighter NSG rules for a workload-profiles environment need a real environment to test.

## D41 — The registry and the data services: private endpoints, the operator's address only, images by digest
- ACR Premium (the tier with private endpoints), Project 7's module: no admin user, no anonymous pull, dedicated data
  endpoints, untagged manifests kept 7 days, a private endpoint, and a public endpoint that denies everything but the
  operator's addresses — from which the laptop pushes `catalog-api` (`docker push`, AcrPush) and copies Qdrant with
  `az acr import` by digest (the same digest as `versions.env`, which the envs read). The vault (D43) and the
  embeddings account (D44) follow the same pattern. Operator ranges: IPv4 only, /24 to /30 or one address as /32
  (a storage firewall refuses /31 and takes a single address without its /32); found by PR #6's review.
- Every container in every app and job uses `<registry>.azurecr.io/<repository>@sha256:<digest>`, the registry its
  identity pulls from; a tag, another registry or the all-zero placeholder is refused by the gate. Docker Content
  Trust and quarantine are skipped in Checkov with this reason: only the operator pushes, by digest, images built and
  scanned on the laptop (D34).

## D42 — Container Apps: an internal environment, the API reachable from APIM's subnet only
- Workload-profiles environment (Consumption profile) in `snet-aca`, **internal** (no public address),
  **mTLS** between apps, logs through `azure-monitor` plus a diagnostic setting into `log-slz-platform`: the
  `log-analytics` destination makes azurerm read the workspace's shared key (listKeys, Project 2's SLZ-003). Its
  default domain resolves through a private zone named after it (`*` → the environment's internal address), linked
  to the spoke, so APIM finds the API.
- `ca-catalog-api`: the M5 image (model baked in), 2 vCPU / 4 Gi (M5 measured 2.0 of 3 GB), one to three replicas on
  a concurrency rule (10), never zero (loading the model takes minutes). Startup probe on `/healthz` for up to
  60 + 30 × 10 s (the image allows 300 s, D33), readiness on `/readyz` (points behind the alias), liveness on
  `/healthz`. Ingress on the VNet (`external_enabled`), HTTPS only, **allowed from APIM's subnet only**
  (`ip_security_restriction`): anything else in the VNet can't call it around the gateway.
- `QDRANT_URL` is `http://ca-catalog-qdrant:80`: inside the environment an app answers on its ingress port, and
  qdrant-client adds 6333 to a URL without a port (checked in the client; a unit test keeps it).
- What doesn't carry over from compose (D33): Container Apps has no read-only root filesystem, capability or
  no-new-privileges settings. The image's own hardening still holds (uid 10001, no pip or uv, offline settings).

## D43 — One identity per workload, roles at the narrowest scope, secrets only as Key Vault references
- Three user-assigned identities, `id-catalog-api`, `-qdrant`, `-index`; no system-assigned identity, no registry
  password. Each pulls with AcrPull on the registry. **Key Vault Secrets User is granted per secret**: the API reads
  only `qdrant-read-only-api-key` (D36), Qdrant both keys, the index job only `qdrant-api-key`; the index job also
  gets Storage Blob Data Reader on the `embeddings` container only. Workload identities never get a write role.
- The operator (`operator_object_id`) gets AcrPush on the registry, Key Vault Secrets Officer on the vault and Storage
  Blob Data Contributor on the container. Role scopes, secret ids (`https://<vault>.vault.azure.net/secrets/<name>`,
  versionless) and image references are built from names, so they are known at plan time and the gate checks each
  one; `depends_on` orders them after what they name.
- The vault: Azure RBAC, purge protection, a private endpoint, the operator's address only. Terraform creates the
  vault, **never a secret value** (it would be in the state); the operator writes the two keys before the apps
  start. Never applied (D1), so that order is documented, not exercised.

## D44 — The ingest job on Azure: the index step only, reading a sealed file from blob storage
- Embedding stays on the laptop, in M5's network-less container (D35): on Azure it would need the 5,000 pictures and
  about 20 CPU minutes of the 1.5 GB model for a file that never changes for a given slice. The operator uploads
  `<model>.npz` and its `.sha256` to the `embeddings` container (`az storage blob upload --auth-mode login`).
- `caj-catalog-index`, a manual-trigger job: an init container (the same image, `scripts/fetch_embeddings.py`) gets a
  Storage token for the job's identity from the Container Apps identity endpoint (`IDENTITY_ENDPOINT`,
  `IDENTITY_HEADER`, `client_id`; init containers have managed identity in a Consumption workload-profile
  environment) and reads both blobs into an EmptyDir volume shared with the main container, keeping the file only if
  it matches its digest; then `scripts/index_catalog.py` checks it again and loads Qdrant with the read-write key
  (D35). Standard library only: no Azure SDK in the image. The endpoint must be local and the container URL a blob
  endpoint, so the token can't be sent elsewhere; neither the token nor the header is printed.
- This replaces D35's plan of an Azure Files volume: an SMB mount needs the storage account's key, and NFS needs a
  premium account with secure transfer off. The account here has no keys at all (shared key off), a private
  endpoint and the operator's address only.
- The image built in M5 predates `fetch_embeddings.py`: a deployment would build and push 0.6.0 first.

## D45 — Qdrant on Container Apps: one replica, the replica's own disk, rebuilt by the index job
- `ca-catalog-qdrant`: the pinned non-root image from the registry, one replica (min = max = 1: a second replica would
  be a second, empty database), ingress inside the environment only, both keys from the vault (D36), telemetry off.
  Storage is an EmptyDir volume: Qdrant needs block storage and doesn't support network file systems, so Azure
  Files is not an option. A restart empties it; the API's `/readyz` stays red until the index job runs again
  (seconds for 5,000 points). Sizing from `m4-ann.md`: exact search, about 30 MB of vectors → 0.5 vCPU / 1 Gi.
- Rejected: Qdrant Cloud (outside the subscription and this project's rule), Azure AI Search (another engine and a
  code change), AKS with a disk (Project 7's platform for one container). For production the honest answer is a
  managed Qdrant or a node with a disk; the write-up (M7) says so.

## D46 — API Management Standard v2: the gateway contract as policy files, held to the stand-in by a test
- `StandardV2_1` with outbound VNet integration into `snet-apim`: the gateway stays public, its requests to the
  backend leave from the spoke. Rejected: Developer (no SLA, not for production), Consumption and Basic v2 (no route
  to a private backend), Premium v2 (cost). Standard v2 is offered in UAE North.
- One API (`v1`, HTTPS only, subscription required) with exactly the contract's three operations; one product
  (approval required, one subscription) and one subscription, `lab`, whose primary and secondary keys play
  `GATEWAY_KEY_PRIMARY` / `_SECONDARY`; no tracing. APIM makes the keys (they are in the state as sensitive values).
- The policies are three files in `infra/modules/apim/policies/`: **global** (`on-error` rewrites every gateway
  error into the contract's JSON with the stand-in's messages, `X-Request-Id`, `nosniff`); **API** (a key in the
  query string refused, `rate-limit-by-key` 40 calls per 2 s per subscription — the v2 tiers' token bucket refills
  20 a second and holds 40, nginx's 20 r/s burst 40 — bodies over 2,162,688 bytes refused by `Content-Length`, the
  key header deleted before the backend, a request id to the backend and on every response, no `Server` header);
  **similar** (an item id outside `[A-Za-z0-9]{1,20}` is a 404, as the stand-in's route).
- Proven without APIM: `tests/unit/test_apim_parity.py` reads the nginx template, the policy files and the Terraform
  operations and holds them to each other (operations, key header, rate, body limit, every message by status,
  headers). The acceptance test stays `pytest -m gateway` against a deployed APIM (never, D1). Known differences:
  a key in the query string gets 400 from APIM and 401 from nginx (which reads only the header); APIM has its own
  500 for a policy failure; a chunked body without `Content-Length` isn't limited by the policy; v2 rate limiting
  is approximate by Microsoft's own description.

## D47 — The IaC gate: Checkov, Conftest on the plan, every rule broken on purpose; two more required checks
- `scripts/iac.sh static` (CI `iac-static`): `terraform fmt`, `validate` both envs (envs/azure with the providers
  copied from envs/local, no backend), Checkov per env (37 passed, 0 failed, 18 skipped with reasons — Checkov has
  checks for the data services, none for Container Apps or APIM's policies), then Conftest and
  `scripts/iac_must_fail.py` on the stand-in plan (`tests/unit/plan_fixture.py`). `scripts/iac.sh gate` (CI
  `iac-plan`, floci-az as a service container): the whole stack planned (61 resources), the stand-in plan checked to
  hold the same addresses, Conftest on the real plan, then the same mutations. Evidence `m6-iac-static.txt`,
  `m6-iac-gate.txt`.
- `infra/policy/*.rego` (Conftest): the environment internal, mTLS and logs without the workspace key; images by
  digest from the stack's registry; user-assigned identities, no registry passwords, secrets only as references to
  the stack's vault, no key in a plain variable; the API open to APIM's subnet only and over HTTPS; Qdrant
  environment-only with one replica; the API never at zero; private endpoints and deny-by-default for the registry,
  vault and storage, no keys or anonymous access; roles from a short list at their narrowest scope (a secret, a
  container), none written by a workload; three identities; delegated subnets, an NSG on each, no peering;
  Standard v2 with VNet integration, the three operations, the policy files' key parts, no tracing, approval;
  diagnostics into `log-slz-platform`.
- **47 IaC mutations** (`iac_must_fail.py`), each denied with its rule's message (a denial by another rule doesn't
  count). The unit tests run the same mutations on the stand-in plan with regopy (Project 7's Rego engine), so a
  rule and its mutation are tested in the `unit` job without Terraform; CI runs them with Conftest on the stand-in
  (static) and on the real plan (gate). regopy doesn't escape quotes in its output and lacks `net.cidr_*`: the
  policies avoid both.
- Required checks: seven (`iac-static`, `iac-plan` added). `tests_must_fail.py` adds 16 mutations (69): the fetcher
  (any endpoint, any storage, a mismatched file kept, size unchecked declared or streamed), the stack's contract
  with the image (no port in `QDRANT_URL`, the API with the write key, a startup probe too short, a /31 operator
  range), APIM's policy
  (rate, key forwarded, body limit, a message changed), two weakened Rego rules, and `iac_must_fail` counting a
  survivor as denied. Version 0.6.0; dev dependencies python-hcl2 and regopy for these tests.

## D48 — The README is the reference architecture, its links and names checked by tests
- The README opens with the architecture as built in M6: one Mermaid diagram of the Azure side, a query's path in
  one paragraph, a table of concerns (quality, API, supply chain, hardening, gateway, identity, network, data, IaC,
  tests, cost) each with its decisions and its evidence, the cost summary, and the limits — what is not proven.
  The run instructions follow it. Project 7's README set this shape.
- `docs/case-study.md` tells the same project in one page for a reader who won't open the code: the problem, what
  was built, three decisions, the results with their evidence, the cost, what I would change. It is the template
  for the other projects' case studies (portfolio packaging).
- `tests/unit/test_docs.py` keeps both honest: every relative link points at a file that exists, every decision
  cited exists, every Azure name in the diagram is a name the Terraform uses, and the cost figures quoted are the
  ones the estimate computes from the committed snapshot. The diagram's syntax is checked by GitHub rendering it on
  the pull request (no Mermaid parser runs in CI).

## D49 — The cost estimate: Azure's retail prices for the planned stack, two scenarios, nothing deployed
- `cost/model.json` names the 15 meters the stack would use by their Retail Prices API meter id, with region,
  product, SKU, meter name, unit and price tier; the stack's sizing (equal to the Terraform: a unit test compares
  the apps' CPU, memory and minimum replicas, the job's containers, the APIM SKU, the registry SKU, the private
  endpoints and DNS zones); and two scenarios with their usage assumptions: a 4-hour lab evening (half of it
  active) and a month always on at the minimum replicas (10 % active, a million requests).
- `scripts/cost_estimate.py snapshot` asks the public, unauthenticated API (prices.azure.com: no Azure account, no
  spend) for each meter by id and keeps the single Consumption item that matches the model, refusing none or two;
  `cost/prices.json` is committed with its date. `estimate` only reads files, so the unit tests and CI recompute
  it; evidence `m7-cost.md`.
- Rules: list prices in USD; no free grants subtracted (Container Apps' monthly grant and Log Analytics' first 5 GB
  belong to the subscription and the billing account, which Projects 1 and 2 already use); a registry is billed by
  the started day and a private DNS zone by the month, so an evening pays one day and one month of each.
- Left out, and shown: Container Apps' new "Environment Management Hour" meter (2026-11-01). The billing page reads
  as charging plan management only for Dedicated profiles, environment private endpoints or planned maintenance,
  none of which this environment has; the line is priced beside the total in case it applies. Not priced: the
  environment's managed load balancer and outbound address, internet egress, Defender, Sentinel on the extra logs.
- Result: about 9 USD an evening, about 860 USD a month, 81 % of it API Management Standard v2 — the cheapest tier
  that reaches a private backend (D46).

## D50 — Close: what is proven, what is not, and the open notes
- Proven on the laptop and in CI: the data, the model pin, the eval and its gates, the API and its contracts, the
  hardened containers and their scan, the gateway contract against the stand-in, the Terraform's validation, scan,
  plan and policy gate, the cost arithmetic. 76 mutations (69 from M3–M6, 7 new: the cost selection, tiers, days,
  exclusions, the snapshot's host, a dead link, a diagram name) each turn the unit tests red.
- Not proven, by D1: anything on Azure. The open notes go to the README's limits and the case study: Qdrant on the
  replica's disk (D45; production: a managed Qdrant or a disk), `similar` = hybrid graded on names (D27), the
  narrow holdout margin on name-to-picture search (D28), the APIM acceptance run (`pytest -m gateway`, D46).
- Version 0.7.0. Nothing to retire: no Azure resource exists. Project 1's shared bootstrap gained nothing for this
  project, so the portfolio's retirement order is unchanged.
