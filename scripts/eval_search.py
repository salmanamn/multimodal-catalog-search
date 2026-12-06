"""M4's eval on the laptop (D24 to D29): both models over their own collections, through the API's search code.

uv run --env-file .env python scripts/eval_search.py pool
    the judged queries (eval/queries.jsonl) against both models and every text scoring -> eval/pool.jsonl,
    the pairs scripts/judge.py asks about
uv run --env-file .env python scripts/eval_search.py compare --decide --evidence docs/evidence/m4-eval.md
    the tuning split: every task, model and scoring; then the rules (D27) write src/catalog/profile.json and
    eval/gates.json, and versions.env INDEX_MODEL if the challenger wins
uv run --env-file .env python scripts/eval_search.py gate --evidence docs/evidence/m4-gate.txt
    the profile's configuration through the alias, on the tuning split, against eval/gates.json (D28)
uv run --env-file .env python scripts/eval_search.py compare --split holdout --evidence docs/evidence/m4-holdout.md
    the holdout, reported only (never with --decide)
uv run --env-file .env python scripts/eval_search.py ann --evidence docs/evidence/m4-ann.md
    HNSW and quantization on throwaway collections (D29); needs no model, only data/embeddings/

Models: versions.env AB_INCUMBENT and AB_CHALLENGER, collections catalog-<model>-v<INDEX_VERSION>. Each model is
loaded in turn (pictures are embedded on the CPU: a few minutes per model and split).
"""

import argparse
import gc
import hashlib
import json
import os
import re
import sys
import warnings
from pathlib import Path

import abo
import embed_catalog
import fetch_images
import numpy as np
import versions
from qdrant_client import QdrantClient

from catalog import encoders, evalsets, evaluation, index, vectors
from catalog import profile as profiles
from catalog.api.search import Searcher
from catalog.api.settings import DEFAULT_IMAGE_BASE

warnings.filterwarnings("ignore", message="Api key is used with an insecure connection")
GATES = evalsets.FOLDER / "gates.json"
BATCH = 32
LABELS = {
    "known_text": "Known item: name -> picture",
    "known_picture": "Known item: augmented picture -> item",
    "similar": "Similar items: variants by name",
    "judged": "Judged shopping queries",
}


def client_from_env() -> QdrantClient:
    key = os.environ.get("QDRANT_API_KEY", "")
    if len(key) < 32:
        raise SystemExit("FAIL QDRANT_API_KEY is missing or short: run with --env-file .env")
    return QdrantClient(url=os.environ.get("QDRANT_URL", "http://127.0.0.1:6333"), api_key=key, timeout=60)


def batched_texts(encoder: encoders.Encoder, texts: dict[str, str]) -> dict[str, np.ndarray]:
    keys = list(texts)
    out: dict[str, np.ndarray] = {}
    for start in range(0, len(keys), BATCH):
        chunk = keys[start : start + BATCH]
        out.update(zip(chunk, encoder.embed_texts([texts[k] for k in chunk]), strict=True))
    return out


def batched_pictures(encoder: encoders.Encoder, pictures: dict[str, bytes]) -> dict[str, np.ndarray]:
    keys = list(pictures)
    out: dict[str, np.ndarray] = {}
    for start in range(0, len(keys), BATCH):
        chunk = keys[start : start + BATCH]
        out.update(zip(chunk, encoder.embed_images([pictures[k] for k in chunk]), strict=True))
    return out


class Context:
    def __init__(self):
        self.values = versions.load()
        self.items = abo.read_slice(embed_catalog.SLICE)
        self.by_id = {item.item_id: item for item in self.items}
        self.incumbent = self.values["AB_INCUMBENT"]
        self.challenger = self.values["AB_CHALLENGER"]
        self.models = (self.incumbent, self.challenger)

    def collection(self, model: str) -> str:
        return index.collection_name(model, self.values["INDEX_VERSION"])

    def split(self, which: str) -> list[str]:
        tuning, holdout = evalsets.split(self.items, self.values["EVAL_SEED"], int(self.values["EVAL_PER_TYPE"]))
        return tuning if which == "tuning" else holdout

    def pictures(self, item_ids: list[str]) -> dict[str, bytes]:
        sums = fetch_images.read_sums(embed_catalog.SUMS)
        out = {}
        for item_id in item_ids:
            path = self.by_id[item_id].path
            out[item_id] = evalsets.augment(embed_catalog.read_image(embed_catalog.IMAGES, path, sums[path]), item_id)
        return out


def judged_inputs(ctx: Context) -> tuple[dict[str, str], dict[str, dict[str, int]]]:
    if not evalsets.QUERIES.is_file():
        return {}, {}
    queries = {q.id: q.query for q in evalsets.load_queries()}
    return queries, evalsets.load_judgements(known_items=set(ctx.by_id))


def run_model(ctx: Context, client: QdrantClient, model: str, split_ids: list[str], judged: bool) -> dict:
    print(f"{model}: load (verifying its files first)", flush=True)
    encoder = encoders.load(model)
    searcher = Searcher(client, ctx.collection(model), encoder, DEFAULT_IMAGE_BASE)
    names = {i: ctx.by_id[i].item_name for i in split_ids}
    print(f"{model}: embed {len(names)} names and {len(names)} augmented pictures", flush=True)
    name_vectors = batched_texts(encoder, names)
    picture_vectors = batched_pictures(encoder, ctx.pictures(split_ids))
    related = evalsets.variants(ctx.items)
    with_variants = [i for i in split_ids if i in related]
    print(f"{model}: search", flush=True)
    results = {
        "known_text": evaluation.known_text(searcher, names, name_vectors),
        "known_picture": evaluation.known_picture(searcher, picture_vectors),
        "similar": evaluation.similar(searcher, with_variants, related),
    }
    if judged:
        queries, judgements = judged_inputs(ctx)
        if queries and judgements:
            results["judged"] = evaluation.judged(searcher, queries, batched_texts(encoder, queries), judgements)
    del encoder, searcher
    gc.collect()
    return results


def table(task: str, by_model: dict, metric_names: tuple[str, ...]) -> list[str]:
    first = next(iter(by_model.values()))[task]
    n = next(iter(first.values()))["n"]
    header = " | ".join(name.replace("_", "@") for name in metric_names)
    lines = [
        "",
        f"## {LABELS[task]} (n={n})",
        "",
        f"| model | scoring | {header} |",
        "|---|---|" + "---|" * len(metric_names),
    ]
    for model, results in by_model.items():
        for using, scores in results[task].items():
            lines.append(f"| {model} | {using} | " + " | ".join(f"{scores[m]:.3f}" for m in metric_names) + " |")
    return lines


def ids_digest(item_ids: list[str]) -> str:
    return hashlib.sha256("\n".join(item_ids).encode()).hexdigest()


def compare(args) -> int:
    if args.decide and args.split != "tuning":
        print("FAIL --decide only on the tuning split: the holdout never chooses anything (D28)")
        return 1
    ctx = Context()
    client = client_from_env()
    split_ids = ctx.split(args.split)
    by_model = {model: run_model(ctx, client, model, split_ids, judged=args.split == "tuning") for model in ctx.models}
    variants = evalsets.variants(ctx.items)
    lines = [
        f"# M4 eval, {args.split} split (scripts/eval_search.py compare)",
        "",
        f"- split: seed {ctx.values['EVAL_SEED']}, {ctx.values['EVAL_PER_TYPE']} items per product type, "
        f"{len(split_ids)} items, ids sha256 {ids_digest(split_ids)[:16]}",
        "- models: " + ", ".join(f"{m} ({ctx.collection(m)})" for m in ctx.models),
        f"- items with variants in the catalog: {len(variants)}; in this split: "
        f"{sum(i in variants for i in split_ids)}",
    ]
    lines += table("known_text", by_model, ("recall_10", "mrr_10"))
    lines += table("known_picture", by_model, ("recall_10", "mrr_10"))
    lines += table("similar", by_model, ("recall_10", "mrr_10"))
    if all("judged" in r for r in by_model.values()):
        lines += table("judged", by_model, ("ndcg_10", "judged_10"))
    elif args.split == "tuning":
        lines += ["", "## Judged shopping queries", "", "not run: no eval/queries.jsonl or no judgements yet"]
    else:
        lines += ["", "## Judged shopping queries", "", "tuning only: there is one set of judged queries (D24)"]
    status = 0
    if args.decide:
        lines += ["", "## Decision (pre-registered rules, D27)", ""]
        problems = evaluation.ready_to_decide(by_model)
        if problems:
            lines += [f"- NOT DECIDED: {p}" for p in problems]
            status = 1
        else:
            chosen, why = evaluation.decide(by_model, ctx.incumbent, ctx.challenger)
            profiles.PATH.write_text(profiles.dump(chosen), encoding="utf-8")
            gates = evaluation.make_gates(by_model[chosen.model], chosen)
            GATES.write_text(json.dumps(gates, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            changed = set_index_model(chosen.model)
            lines += [f"- {line}" for line in why]
            lines.append(f"- wrote src/catalog/profile.json and eval/gates.json ({len(gates['gates'])} gates)")
            lines.append(f"- versions.env INDEX_MODEL: {'changed to ' + chosen.model if changed else 'unchanged'}")
            lines.append(
                f"DECIDED: {chosen.model}, text {chosen.text}, picture {chosen.image}, similar {chosen.similar}"
            )
    else:
        chosen = profiles.load()
        if chosen.model in by_model and GATES.is_file():
            gates = json.loads(GATES.read_text(encoding="utf-8"))
            lines += [
                "",
                f"## The profile's configuration against its tuning gates (reported, not gated: {args.split})",
                "",
            ]
            checks = evaluation.check_gates(by_model[chosen.model], chosen, gates, optional=("judged",))
            lines += [f"- {'above' if ok else 'BELOW'}: {text}" for ok, text in checks]
    lines.append("EVAL DONE" if status == 0 else "EVAL NOT DECIDED")
    return finish(lines, args.evidence, status)


def set_index_model(model: str) -> bool:
    text = versions.VERSIONS.read_text(encoding="utf-8")
    updated = re.sub(r"(?m)^INDEX_MODEL=.*$", f"INDEX_MODEL={model}", text, count=1)
    if updated != text:
        versions.VERSIONS.write_text(updated, encoding="utf-8")
    return updated != text


def gate(args) -> int:
    ctx = Context()
    client = client_from_env()
    chosen = profiles.load()
    if not GATES.is_file():
        print("FAIL eval/gates.json is missing: run compare --decide first")
        return 1
    gates = json.loads(GATES.read_text(encoding="utf-8"))
    alias = ctx.values["INDEX_ALIAS"]
    target = {a.alias_name: a.collection_name for a in client.get_aliases().aliases}.get(alias)
    expected = index.collection_name(chosen.model, ctx.values["INDEX_VERSION"])
    checks = [(target == expected, f"alias {alias} -> {target} (profile: {expected})")]
    tuning = ctx.split("tuning")
    encoder = encoders.load(chosen.model)
    searcher = Searcher(client, alias, encoder, DEFAULT_IMAGE_BASE)
    names = {i: ctx.by_id[i].item_name for i in tuning}
    related = evalsets.variants(ctx.items)
    queries, judgements = judged_inputs(ctx)
    results = {
        "known_text": evaluation.known_text(searcher, names, batched_texts(encoder, names)),
        "known_picture": evaluation.known_picture(searcher, batched_pictures(encoder, ctx.pictures(tuning))),
        "similar": evaluation.similar(searcher, [i for i in tuning if i in related], related),
        "judged": evaluation.judged(searcher, queries, batched_texts(encoder, queries), judgements),
    }
    checks += evaluation.check_gates(results, chosen, gates)
    failed = sum(not ok for ok, _ in checks)
    lines = [
        "# M4 gate (scripts/eval_search.py gate)",
        f"profile: {chosen.model}, text {chosen.text}, picture {chosen.image}, similar {chosen.similar}",
        f"tuning split: {len(tuning)} items; gates = first tuning run - {gates['margin']} (D28)",
    ]
    lines += [f"{'OK  ' if ok else 'FAIL'} {text}" for ok, text in checks]
    lines.append(f"GATE {'PASSED' if not failed else 'FAILED'}: {len(checks) - failed}/{len(checks)}")
    return finish(lines, args.evidence, 1 if failed else 0)


def pool(args) -> int:
    ctx = Context()
    client = client_from_env()
    queries = {q.id: q.query for q in evalsets.load_queries()}
    pairs: set[tuple[str, str]] = set()
    for model in ctx.models:
        print(f"{model}: load", flush=True)
        encoder = encoders.load(model)
        searcher = Searcher(client, ctx.collection(model), encoder, DEFAULT_IMAGE_BASE)
        pairs |= evaluation.pool(searcher, queries, batched_texts(encoder, queries))
        del encoder, searcher
        gc.collect()
    rows = [{"query_id": q, "item_id": i} for q, i in sorted(pairs)]
    evalsets.write_jsonl(evalsets.POOL, rows)
    judgements = evalsets.load_judgements(known_items=set(ctx.by_id))
    done = sum(i in judgements.get(q, {}) for q, i in pairs)
    print(f"pool: {len(queries)} queries, 2 models x {len(evaluation.POOL_DEPTH)} scorings -> {len(rows)} pairs")
    print(f"wrote {evalsets.POOL.relative_to(versions.ROOT)}; judged already: {done}; to judge: {len(rows) - done}")
    return 0


def ann(args) -> int:
    ctx = Context()
    client = client_from_env()
    model = profiles.load().model
    embeddings = vectors.load(vectors.path_for(model))
    tuning = ctx.split("tuning")
    rows_of = [embeddings.row(i) for i in tuning]
    queries = {"names": embeddings.title[rows_of], "pictures": embeddings.image[rows_of]}
    served = client.get_collection(ctx.collection(model))
    mb = len(ctx.items) * embeddings.dim * 4 / 1024 / 1024
    lines = [
        "# M4 HNSW and quantization (scripts/eval_search.py ann)",
        "",
        f"- model: {model}, {len(ctx.items)} points, dim {embeddings.dim}; queries: {len(tuning)} item names "
        f"(their title vectors) and {len(tuning)} pictures (image vectors) of the tuning split, against `image`",
        f"- served collection {ctx.collection(model)}: indexed vectors {served.indexed_vectors_count}, "
        f"segments {served.segments_count}; one float32 vector set = {mb:.1f} MB, under Qdrant's 20,000 KB "
        "plain-index threshold per segment, so it is searched exactly (D29)",
        f"- each variant: a throwaway collection with HNSW forced (indexing and full-scan thresholds "
        f"{evaluation.FORCED_THRESHOLD_KB} KB, 2 segments); overlap@10 against exact float32 search (numpy); latency "
        "per query from this client, Qdrant on the laptop",
        "",
        "| variant | queries | hnsw_ef | overlap@10 | p50 ms | p95 ms | vectors MB |",
        "|---|---|---|---|---|---|---|",
    ]
    rows, refused = [], []
    for variant in evaluation.VARIANTS:
        name = f"{ctx.collection(model)}-ann"
        try:
            rows += evaluation.measure_ann(client, name, variant, ctx.items, embeddings, queries, report=print)
        except Exception as error:  # one variant the server refuses (or can't index) shouldn't stop the others
            refused.append(f"- {variant.name}: not measured ({type(error).__name__}: {str(error)[:150]})")
            if client.collection_exists(name):
                client.delete_collection(name)
    for row in rows:
        lines.append(
            f"| {row['variant']} | {row['queries']} | {row['hnsw_ef']} | {row['overlap_10']:.4f} | "
            f"{row['p50_ms']:.1f} | {row['p95_ms']:.1f} | {row['vector_mb']} |"
        )
    good = {}
    for variant in evaluation.VARIANTS:
        mine = [r for r in rows if r["variant"] == variant.name and r["hnsw_ef"] == max(evaluation.HNSW_EF)]
        if mine and all(r["overlap_10"] >= 0.99 for r in mine):
            good[variant.name] = mine[0]["vector_mb"]
    pick = min(good, key=lambda name: good[name]) if good else "none reaches 0.99"
    lines += ["", *refused] if refused else []
    lines += [
        "",
        f"- for M6's sizing: the smallest variant with overlap@10 >= 0.99 at hnsw_ef {max(evaluation.HNSW_EF)} on "
        f"both query sets: {pick}",
        "- the served collection keeps Qdrant's defaults at this size (D29)",
        "ANN DONE",
    ]
    return finish(lines, args.evidence, 0)


def finish(lines: list[str], evidence: Path | None, status: int) -> int:
    text = "\n".join(lines) + "\n"
    print(text, end="")
    if evidence:
        evidence.write_text(text, encoding="utf-8")
        print(f"wrote {evidence}")
    return status


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("pool", help="pool the judged queries' results for scripts/judge.py")
    compare_parser = commands.add_parser("compare", help="every task, model and scoring on one split")
    compare_parser.add_argument("--split", choices=("tuning", "holdout"), default="tuning")
    compare_parser.add_argument("--decide", action="store_true", help="apply the rules (tuning only)")
    for name in ("compare", "gate", "ann"):
        sub = compare_parser if name == "compare" else commands.add_parser(name)
        sub.add_argument("--evidence", type=Path, help="write the report to this file too")
    args = parser.parse_args()
    return {"pool": pool, "compare": compare, "gate": gate, "ann": ann}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
