"""Judge the pooled results of the shopping queries (D24): one screen per query, every grade typed in one line.

uv run python scripts/judge.py            asks about every query that still has ungraded pooled results
uv run python scripts/judge.py --links    the same, with each item's picture link under its name
uv run python scripts/judge.py --status   counts only

Each screen shows a query and its ungraded results, numbered. Type one digit per result, in order, then Enter:
    2  what the query asks for
    1  related: the right kind of thing with a detail wrong (colour, size, material, style)
    0  not what the query asks for
Spaces are ignored ("2210 0012" is the same as "22100012"). s skips the query for now; q stops. A query's grades are
appended to eval/judgements.jsonl as soon as its line is accepted, so stopping loses nothing. A wrong grade: delete
its line in eval/judgements.jsonl and run this again (that result is asked again).
"""

import argparse
import json
import sys
from collections.abc import Callable

import abo
import embed_catalog

from catalog import evalsets
from catalog.api.settings import DEFAULT_IMAGE_BASE


def pending(pool: list[tuple[str, str]], judged: dict[str, dict[str, int]]) -> list[tuple[str, str]]:
    return [(q, i) for q, i in pool if i not in judged.get(q, {})]


def by_query(todo: list[tuple[str, str]]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for query_id, item_id in todo:
        grouped.setdefault(query_id, []).append(item_id)
    return grouped


def parse(answer: str, count: int) -> list[int] | None:
    """The grades in one typed line, or None if it isn't exactly `count` digits 0, 1 or 2."""
    digits = answer.replace(" ", "")
    if len(digits) != count or any(d not in "012" for d in digits):
        return None
    return [int(d) for d in digits]


def append(rows: list[dict]) -> None:
    with evalsets.JUDGEMENTS.open("a", encoding="utf-8") as handle:
        handle.writelines(json.dumps(row, sort_keys=True) + "\n" for row in rows)


def judge(
    todo: list[tuple[str, str]],
    queries: dict[str, str],
    items: dict[str, abo.Item],
    links: bool = False,
    ask: Callable[[str], str] = input,
    say: Callable[[str], None] = print,
    save: Callable[[list[dict]], None] = append,
) -> int:
    """One screen per query; returns how many results were graded."""
    graded = 0
    grouped = by_query(todo)
    for number, (query_id, item_ids) in enumerate(grouped.items(), start=1):
        say(f"\n[query {number}/{len(grouped)}] {query_id}: {queries[query_id]}")
        for position, item_id in enumerate(item_ids, start=1):
            item = items[item_id]
            details = " | ".join(x for x in (item.product_type, item.color, item.brand) if x)
            say(f"{position:>3}. {item.item_name[:110]}  [{details}]")
            if links:
                say(f"     {DEFAULT_IMAGE_BASE}/{item.path}")
        while True:
            answer = ask(f"  {len(item_ids)} grades (0/1/2), s skip, q quit: ").strip().lower()
            if answer == "q":
                return graded
            if answer == "s":
                break
            grades = parse(answer, len(item_ids))
            if grades is None:
                say(f"  needs exactly {len(item_ids)} digits, each 0, 1 or 2")
                continue
            save([{"query_id": query_id, "item_id": i, "grade": g} for i, g in zip(item_ids, grades, strict=True)])
            graded += len(grades)
            break
    return graded


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--links", action="store_true", help="print each item's picture link too")
    parser.add_argument("--status", action="store_true", help="print the counts and stop")
    args = parser.parse_args()
    items = {item.item_id: item for item in abo.read_slice(embed_catalog.SLICE)}
    queries = {q.id: q.query for q in evalsets.load_queries()}
    pool = evalsets.load_pool()
    if not pool:
        print("FAIL eval/pool.jsonl is missing or empty: run scripts/eval_search.py pool first")
        return 1
    unknown = sorted({q for q, _ in pool} - set(queries))
    if unknown:
        print(f"FAIL the pool has queries that eval/queries.jsonl doesn't: {', '.join(unknown)} (run pool again)")
        return 1
    judged = evalsets.load_judgements(known_items=set(items))
    todo = pending(pool, judged)
    if not args.status and todo:
        judge(todo, queries, items, links=args.links)
        judged = evalsets.load_judgements(known_items=set(items))
        todo = pending(pool, judged)
    done = len(pool) - len(todo)
    print(f"judged: {done}/{len(pool)} pooled pairs over {len({q for q, _ in pool})} queries; left: {len(todo)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
