# Case study: multimodal catalog search

Project 6 of the Cloud AI Architect portfolio. The architecture is in the [README](../README.md#reference-architecture);
every decision is in [decisions.md](decisions.md), every number below links to the evidence the scripts wrote.

## The problem

A shop's catalog should be searchable three ways: by words ("oak dining table"), by a photo the customer uploads, and
"more like this item". The answer has to be measurably good, not just plausible; it has to run behind one keyed
gateway on Azure with no secret in code or state; and, by this project's own rule, it had to be built and proven
without spending anything on Azure ([D1](decisions.md)).

## What was built

- **Data:** 5,000 listings from Amazon Berkeley Objects (CC BY 4.0), 250 for each of 20 product types, every file
  checksummed ([D2–D4](decisions.md)).
- **Model and index:** SigLIP 2 (ViT-B/16, 256 px) pinned by commit and file hashes, a picture vector and a name
  vector per item in Qdrant, a versioned collection behind an alias ([D10–D16](decisions.md)).
- **API:** FastAPI with the encoder in-process: text, picture upload, similar items, keyword filters
  ([D17–D23](decisions.md)).
- **Containers:** one hardened image with the model baked in; indexing as two one-shot containers, the embedder
  with no network; nginx standing in for API Management, held to the same contract ([D32–D38](decisions.md)).
- **Azure as code:** Container Apps (internal), ACR, Key Vault, storage with private endpoints, API Management
  Standard v2, one identity per workload: 61 resources planned against the floci-az emulator and gated, never
  applied ([D39–D47](decisions.md)).

## Three decisions

1. **The model was chosen by rules written before the numbers** ([D27](decisions.md)). The challenger, OpenCLIP
   B/32, won the judged nDCG@10 by 0.021 (0.832 against 0.811), just over the 0.02 bar, but lost 0.05 of
   known-item recall for name-to-picture search (0.802 against 0.853). The recall guard kept SigLIP 2
   ([eval](evidence/m4-eval.md)). Without the guard, the headline metric would have swapped in a model that finds a
   named product less often.
2. **The API can't write to the index** ([D36](decisions.md), [D43](decisions.md)). Qdrant has two keys; the API
   holds the read-only one, and on Azure its identity may read exactly that one secret. A compromised API can
   search, not change what other users find. The same idea runs through the stack: the indexer's identity reads one
   blob container, no workload holds a write role, and Terraform never sees a secret value.
3. **The gateway's behaviour is code with a test, twice** ([D37](decisions.md), [D46](decisions.md)). The laptop
   runs nginx configured as API Management would be (key, rate, body limit, routes, error shape), and a contract
   suite of 23 tests passes against it. APIM's policy is three XML files, and a unit test holds them to the nginx
   template line by line. APIM was never deployed, so the parity test is what links the two.

## Results

| What | Result | Evidence |
|---|---|---|
| Name-to-picture search, tuning set | recall@10 0.853, MRR@10 0.638 | [m4-eval](evidence/m4-eval.md) |
| Free-text queries, judged | nDCG@10 0.811 over 25 judged queries | [m4-eval](evidence/m4-eval.md) |
| Latency through the gateway, laptop CPU | text p95 86 ms, picture 281 ms, similar 35 ms (gates 150 / 400 / 50) | [m5-gateway](evidence/m5-gateway.txt) |
| Containers | 60 of 60 runtime checks; 0 HIGH or CRITICAL findings with a fix | [m5-containers](evidence/m5-containers.txt), [m5-trivy](evidence/m5-trivy.txt) |
| Infrastructure | 61 resources planned; 44 policy rules pass; 47 of 47 broken plans denied | [m6-iac-gate](evidence/m6-iac-gate.txt) |
| Tests that must fail | every protected behaviour broken on purpose, each caught | [m7-mutations](evidence/m7-mutations.txt) |

## Cost

Priced from Azure's Retail Prices API, never from a bill ([D49](decisions.md), [estimate](evidence/m7-cost.md)):
**9.15 USD for a 4-hour lab evening, 859.15 USD for a month always on**. API Management Standard v2 is 81 % of
the month. It is the cheapest tier that reaches a private backend, so the honest choices are an evening at a time
for a demo, or paying for the gateway in production because it carries the SLA and the policies.

## What I would change

- **Deploy one evening** to close the gap the emulator leaves: Container Apps, Key Vault references, the identity
  endpoint, and `pytest -m gateway` against the real APIM.
- **Give Qdrant durable storage.** It keeps its index on the replica's disk ([D45](decisions.md)), which is fine for
  a rebuildable 5,000-item index and wrong for production: use a managed Qdrant or a node with a disk.
- **Re-judge "similar" by looks.** Similar items were graded by name, and the winning `hybrid` scoring searches
  names too, so it is partly graded on its own answer ([D27](decisions.md)).
- **Widen the holdout.** Name-to-picture search sits two standard errors under its gate on the holdout
  (recall@10 0.8175 against 0.8325, [holdout](evidence/m4-holdout.md)). With 400 items a 0.02 margin is narrow;
  the next gate needs a larger holdout, written before tuning ([D28](decisions.md)).
- **Shrink the image.** 4.87 GB with the model baked in, and 47 HIGH findings without a fix from the base image.
