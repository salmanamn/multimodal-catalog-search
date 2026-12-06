# M4 HNSW and quantization (scripts/eval_search.py ann)

- model: siglip2-b16-256, 5000 points, dim 768; queries: 400 item names (their title vectors) and 400 pictures (image vectors) of the tuning split, against `image`
- served collection catalog-siglip2-b16-256-v1: indexed vectors 0, segments 6; one float32 vector set = 14.6 MB, under Qdrant's 20,000 KB plain-index threshold per segment, so it is searched exactly (D29)
- each variant: a throwaway collection with HNSW forced (indexing and full-scan thresholds 10 KB, 2 segments); overlap@10 against exact float32 search (numpy); latency per query from this client, Qdrant on the laptop

| variant | queries | hnsw_ef | overlap@10 | p50 ms | p95 ms | vectors MB |
|---|---|---|---|---|---|---|
| float32, m 16 | names | 32 | 0.9578 | 2.9 | 5.0 | 14.6 |
| float32, m 16 | names | 128 | 0.9975 | 2.8 | 3.5 | 14.6 |
| float32, m 16 | pictures | 32 | 0.9965 | 2.6 | 3.4 | 14.6 |
| float32, m 16 | pictures | 128 | 0.9997 | 2.8 | 4.3 | 14.6 |
| float32, m 32 | names | 32 | 0.9792 | 2.6 | 4.4 | 14.6 |
| float32, m 32 | names | 128 | 0.9990 | 2.9 | 5.0 | 14.6 |
| float32, m 32 | pictures | 32 | 0.9995 | 2.8 | 3.9 | 14.6 |
| float32, m 32 | pictures | 128 | 1.0000 | 2.8 | 3.2 | 14.6 |
| int8 + rescore, m 16 | names | 32 | 0.9617 | 3.0 | 5.1 | 18.3 |
| int8 + rescore, m 16 | names | 128 | 0.9945 | 2.6 | 3.2 | 18.3 |
| int8 + rescore, m 16 | pictures | 32 | 0.9970 | 2.5 | 3.3 | 18.3 |
| int8 + rescore, m 16 | pictures | 128 | 0.9997 | 2.6 | 2.9 | 18.3 |
| turbo8, m 16 | names | 32 | 0.9515 | 2.8 | 5.7 | 3.7 |
| turbo8, m 16 | names | 128 | 0.9853 | 2.7 | 3.1 | 3.7 |
| turbo8, m 16 | pictures | 32 | 0.9960 | 2.6 | 3.4 | 3.7 |
| turbo8, m 16 | pictures | 128 | 0.9972 | 2.9 | 3.5 | 3.7 |

- for M6's sizing: the smallest variant with overlap@10 >= 0.99 at hnsw_ef 128 on both query sets: float32, m 16
- the served collection keeps Qdrant's defaults at this size (D29)
ANN DONE
