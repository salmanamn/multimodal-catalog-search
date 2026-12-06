# M4 eval, tuning split (scripts/eval_search.py compare)

- split: seed 6, 20 items per product type, 400 items, ids sha256 37948413e0e7bdd6
- models: siglip2-b16-256 (catalog-siglip2-b16-256-v1), openclip-b32-laion2b (catalog-openclip-b32-laion2b-v1)
- items with variants in the catalog: 2057; in this split: 155

## Known item: name -> picture (n=400)

| model | scoring | recall@10 | mrr@10 |
|---|---|---|---|
| siglip2-b16-256 | image | 0.853 | 0.638 |
| openclip-b32-laion2b | image | 0.802 | 0.574 |

## Known item: augmented picture -> item (n=400)

| model | scoring | recall@10 | mrr@10 |
|---|---|---|---|
| siglip2-b16-256 | image | 0.995 | 0.939 |
| siglip2-b16-256 | title | 0.892 | 0.649 |
| siglip2-b16-256 | hybrid | 0.968 | 0.833 |
| openclip-b32-laion2b | image | 0.978 | 0.926 |
| openclip-b32-laion2b | title | 0.810 | 0.595 |
| openclip-b32-laion2b | hybrid | 0.950 | 0.795 |

## Similar items: variants by name (n=155)

| model | scoring | recall@10 | mrr@10 |
|---|---|---|---|
| siglip2-b16-256 | image | 0.772 | 0.689 |
| siglip2-b16-256 | hybrid | 0.866 | 0.771 |
| openclip-b32-laion2b | image | 0.731 | 0.689 |
| openclip-b32-laion2b | hybrid | 0.870 | 0.767 |

## Judged shopping queries (n=25)

| model | scoring | ndcg@10 | judged@10 |
|---|---|---|---|
| siglip2-b16-256 | image | 0.811 | 1.000 |
| siglip2-b16-256 | title | 0.730 | 0.992 |
| siglip2-b16-256 | hybrid | 0.812 | 1.000 |
| siglip2-b16-256 | hybrid-bm25 | 0.816 | 1.000 |
| openclip-b32-laion2b | image | 0.832 | 1.000 |
| openclip-b32-laion2b | title | 0.614 | 0.984 |
| openclip-b32-laion2b | hybrid | 0.758 | 1.000 |
| openclip-b32-laion2b | hybrid-bm25 | 0.805 | 0.984 |

## Decision (pre-registered rules, D27)

- model rule: judged nDCG@10 openclip-b32-laion2b 0.832 vs siglip2-b16-256 0.811 (needs +0.02: yes); known-item recall@10 text 0.802 vs 0.853, picture 0.978 vs 0.995 (at most 0.02 lower: no)
- model: siglip2-b16-256 (the incumbent stays)
- scoring for siglip2-b16-256: text image, picture image, similar hybrid (the simplest within 0.01 of the best)
- wrote src/catalog/profile.json and eval/gates.json (7 gates)
- versions.env INDEX_MODEL: unchanged
DECIDED: siglip2-b16-256, text image, picture image, similar hybrid
EVAL DONE
