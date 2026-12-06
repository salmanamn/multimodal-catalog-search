"""The eval sets (D24), all derived from dataset/slice.csv with fixed seeds, plus the judged queries.

- split: per product type, the items in a seeded order; the first `per_type` are the tuning set, the next `per_type`
  the holdout. The holdout is never used to choose anything (D28).
- known item, text: the query is the item's name, the one relevant item is the item (searched against pictures).
- known item, picture: the query is an augmented copy of the item's picture (crop, maybe a mirror, a smaller size,
  JPEG again), seeded by the item id; the one relevant item is the item.
- similar by title: items whose names, without brand and colour words, share at least 70 % of their words (Jaccard)
  are "variants" (the same product in another colour, size or design); a query item's variants are the relevant set.
  Relevance is never "same product_type": types overlap (M1).
- judged queries: eval/queries.jsonl ({"id", "query"}), written by a person; eval/judgements.jsonl
  ({"query_id", "item_id", "grade"}, grade 0/1/2) for the pooled results (eval/pool.jsonl, scripts/judge.py).
"""

import io
import json
import random
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from PIL import Image

from catalog import ROOT

FOLDER = ROOT / "eval"
QUERIES = FOLDER / "queries.jsonl"
POOL = FOLDER / "pool.jsonl"
JUDGEMENTS = FOLDER / "judgements.jsonl"
VARIANT_JACCARD = 0.7
QUERY_ID = re.compile(r"^q[0-9]{2,3}$")
WORD = re.compile(r"[a-z0-9]+")


class Item(Protocol):
    item_id: str
    product_type: str
    color: str
    brand: str
    item_name: str


@dataclass(frozen=True)
class Query:
    id: str
    query: str


def split(items: Sequence[Item], seed: int | str, per_type: int) -> tuple[list[str], list[str]]:
    """(tuning ids, holdout ids): per type, sorted by id, shuffled with a per-type seed, first per_type / next."""
    by_type: dict[str, list[str]] = defaultdict(list)
    for item in items:
        by_type[item.product_type].append(item.item_id)
    tuning, holdout = [], []
    for product_type in sorted(by_type):
        ids = sorted(by_type[product_type])
        if len(ids) < 2 * per_type:
            raise ValueError(f"{product_type}: {len(ids)} items, the split needs {2 * per_type}")
        random.Random(f"eval:{seed}:{product_type}").shuffle(ids)  # noqa: S311 not crypto
        tuning += ids[:per_type]
        holdout += ids[per_type : 2 * per_type]
    return tuning, holdout


def augment(data: bytes, item_id: str) -> bytes:
    """A changed copy of a catalog picture, the same for the same item: crop 80 to 95 % of each side at a seeded place,
    mirror half of the time, scale the longest side to 70 to 100 %, then JPEG at quality 60 to 85."""
    rng = random.Random(f"augment:{item_id}")  # noqa: S311 not crypto
    with Image.open(io.BytesIO(data)) as opened:
        image = opened.convert("RGB")
    width, height = image.size
    keep = rng.uniform(0.80, 0.95)
    crop_w, crop_h = max(1, round(width * keep)), max(1, round(height * keep))
    left, top = rng.randint(0, width - crop_w), rng.randint(0, height - crop_h)
    image = image.crop((left, top, left + crop_w, top + crop_h))
    if rng.random() < 0.5:
        image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    scale = rng.uniform(0.70, 1.0)
    image = image.resize((max(16, round(crop_w * scale)), max(16, round(crop_h * scale))), Image.Resampling.BICUBIC)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=rng.randint(60, 85))
    return buffer.getvalue()


def words(text: str) -> set[str]:
    return set(WORD.findall(text.lower()))


def name_words(item: Item) -> frozenset[str]:
    return frozenset(words(item.item_name) - words(item.brand) - words(item.color))


def variants(items: Sequence[Item], threshold: float = VARIANT_JACCARD) -> dict[str, set[str]]:
    """item id -> ids of the other items whose name words overlap at least `threshold` (Jaccard). Items without
    variants are left out."""
    tokens = {item.item_id: name_words(item) for item in items}
    postings: dict[str, list[str]] = defaultdict(list)
    for item_id, its in tokens.items():
        for word in its:
            postings[word].append(item_id)
    found: dict[str, set[str]] = {}
    for item_id, its in tokens.items():
        if not its:
            continue
        shared = Counter(other for word in its for other in postings[word] if other != item_id)  # words in common
        close = {other for other, n in shared.items() if n / len(its | tokens[other]) >= threshold}
        if close:
            found[item_id] = close
    return found


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                raise ValueError(f"{path.name}:{number}: not JSON") from None
    return rows


def load_queries(path: Path | None = None) -> list[Query]:
    path = path or QUERIES
    queries = []
    for row in read_jsonl(path):
        if set(row) != {"id", "query"}:
            raise ValueError(f"{path.name}: each line is {{'id', 'query'}}, got {sorted(row)}")
        if not QUERY_ID.match(str(row["id"])):
            raise ValueError(f"{path.name}: id {row['id']!r} is not q01 … q999")
        text = str(row["query"]).strip()
        if not 1 <= len(text) <= 200 or "@" in text:
            raise ValueError(f"{path.name}: {row['id']}: the query needs 1 to 200 characters and no '@'")
        queries.append(Query(row["id"], text))
    if len({q.id for q in queries}) != len(queries):
        raise ValueError(f"{path.name}: query ids repeat")
    return queries


def load_judgements(path: Path | None = None, known_items: set[str] | None = None) -> dict[str, dict[str, int]]:
    """query id -> {item id: grade}. A pair judged twice, a grade outside 0/1/2 or an unknown item is an error."""
    path = path or JUDGEMENTS
    judged: dict[str, dict[str, int]] = defaultdict(dict)
    if not path.is_file():
        return {}
    for row in read_jsonl(path):
        if set(row) != {"query_id", "item_id", "grade"}:
            raise ValueError(f"{path.name}: each line is {{'query_id', 'item_id', 'grade'}}, got {sorted(row)}")
        query_id, item_id, grade = row["query_id"], row["item_id"], row["grade"]
        if grade not in (0, 1, 2) or isinstance(grade, bool):
            raise ValueError(f"{path.name}: {query_id}/{item_id}: grade {grade!r} is not 0, 1 or 2")
        if known_items is not None and item_id not in known_items:
            raise ValueError(f"{path.name}: {query_id}/{item_id}: not a catalog item")
        if item_id in judged[query_id]:
            raise ValueError(f"{path.name}: {query_id}/{item_id} judged twice")
        judged[query_id][item_id] = grade
    return dict(judged)


def load_pool(path: Path | None = None) -> list[tuple[str, str]]:
    path = path or POOL
    return [(row["query_id"], row["item_id"]) for row in read_jsonl(path)] if path.is_file() else []


def write_jsonl(path: Path, rows: Sequence[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows), encoding="utf-8")
