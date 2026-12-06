# M4 eval, holdout split (scripts/eval_search.py compare)

- split: seed 6, 20 items per product type, 400 items, ids sha256 b279be52af2b6855
- models: siglip2-b16-256 (catalog-siglip2-b16-256-v1), openclip-b32-laion2b (catalog-openclip-b32-laion2b-v1)
- items with variants in the catalog: 2057; in this split: 163

## Known item: name -> picture (n=400)

| model | scoring | recall@10 | mrr@10 |
|---|---|---|---|
| siglip2-b16-256 | image | 0.818 | 0.603 |
| openclip-b32-laion2b | image | 0.785 | 0.529 |

## Known item: augmented picture -> item (n=400)

| model | scoring | recall@10 | mrr@10 |
|---|---|---|---|
| siglip2-b16-256 | image | 0.990 | 0.951 |
| siglip2-b16-256 | title | 0.835 | 0.618 |
| siglip2-b16-256 | hybrid | 0.963 | 0.791 |
| openclip-b32-laion2b | image | 0.980 | 0.904 |
| openclip-b32-laion2b | title | 0.728 | 0.479 |
| openclip-b32-laion2b | hybrid | 0.940 | 0.722 |

## Similar items: variants by name (n=163)

| model | scoring | recall@10 | mrr@10 |
|---|---|---|---|
| siglip2-b16-256 | image | 0.787 | 0.722 |
| siglip2-b16-256 | hybrid | 0.895 | 0.801 |
| openclip-b32-laion2b | image | 0.740 | 0.679 |
| openclip-b32-laion2b | hybrid | 0.862 | 0.807 |

## Judged shopping queries

tuning only: there is one set of judged queries (D24)

## The profile's configuration against its tuning gates (reported, not gated: holdout)

- above: gates were written for siglip2-b16-256, profile says siglip2-b16-256
- above: known_picture.image.mrr_10: 0.9510 (gate 0.9189)
- above: known_picture.image.recall_10: 0.9900 (gate 0.9750)
- BELOW: known_text.image.mrr_10: 0.6032 (gate 0.6178)
- BELOW: known_text.image.recall_10: 0.8175 (gate 0.8325)
- above: similar.hybrid.mrr_10: 0.8010 (gate 0.7511)
- above: similar.hybrid.recall_10: 0.8950 (gate 0.8464)
EVAL DONE
