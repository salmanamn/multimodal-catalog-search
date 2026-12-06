# eval/ (M4, D24 to D28)

| File | Written by | What |
|---|---|---|
| `queries.jsonl` | a person, by hand | about 30 shopping queries, one JSON object per line: `{"id": "q01", "query": "red running shoes"}` (ids q01 to q999, 1 to 200 characters, no `@`) |
| `pool.jsonl` | `scripts/eval_search.py pool` | the (query, item) pairs to grade: both models' top 10 by picture, name, hybrid and hybrid-bm25 |
| `judgements.jsonl` | `scripts/judge.py` | one grade per pooled pair: `{"query_id": "q01", "item_id": "B07…", "grade": 2}` |
| `gates.json` | `scripts/eval_search.py compare --decide` | the chosen configuration's tuning numbers minus 0.02 (D28) |

Grades: **2** what the query asks for; **1** the right kind of thing with a detail wrong (colour, size, material,
style); **0** not what the query asks for. Grade by what a shopper typing the query would want, not by what the
model probably matched on. Write the queries before looking at any results, the way a shopper would type them:
short and long, with and without colour or material, a few vague ones ("gift for a runner"), none copied from an
item name.

The split itself isn't stored: `catalog/evalsets.py` derives it from `dataset/slice.csv` and `EVAL_SEED` /
`EVAL_PER_TYPE` in `versions.env`, the same on every machine.
