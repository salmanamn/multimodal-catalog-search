"""scripts/judge.py (D24): only ungraded pooled pairs are asked, one screen per query, a line of exactly one digit
0/1/2 per result is saved at once, anything else is asked again; s skips a query, q stops."""

import abo
import judge


def item(k: int) -> abo.Item:
    return abo.Item(f"I{k}", f"m{k}", f"0{k}/0000000{k}.jpg", 9, 9, "SHOES", "Red", "", f"shoe {k}")


ITEMS = {f"I{k}": item(k) for k in (1, 2, 3)}
QUERIES = {"q01": "red shoes", "q02": "boots", "q03": "sandals"}


def test_pending_skips_judged_pairs():
    pool = [("q01", "I1"), ("q01", "I2"), ("q02", "I1")]
    assert judge.pending(pool, {"q01": {"I1": 2}}) == [("q01", "I2"), ("q02", "I1")]


def test_parse_needs_one_digit_per_result():
    assert judge.parse("2 1 0", 3) == [2, 1, 0]
    assert judge.parse("210", 3) == [2, 1, 0]
    assert judge.parse("21", 3) is None
    assert judge.parse("2103", 4) is None
    assert judge.parse("21x", 3) is None


def test_a_line_per_query_saved_at_once_until_q():
    saved, said = [], []
    answers = iter(["21", "2 1 0", "s", "q"])  # q01: too short, then three grades; q02 skipped; q03: stop
    todo = [("q01", "I1"), ("q01", "I2"), ("q01", "I3"), ("q02", "I1"), ("q03", "I2")]
    graded = judge.judge(todo, QUERIES, ITEMS, ask=lambda _: next(answers), say=said.append, save=saved.extend)
    assert graded == 3
    assert saved == [
        {"query_id": "q01", "item_id": "I1", "grade": 2},
        {"query_id": "q01", "item_id": "I2", "grade": 1},
        {"query_id": "q01", "item_id": "I3", "grade": 0},
    ]
    assert "  needs exactly 3 digits, each 0, 1 or 2" in said
    assert not any("https://" in line for line in said)  # links only with --links


def test_links_on_request():
    said = []
    judge.judge([("q01", "I1")], QUERIES, ITEMS, links=True, ask=lambda _: "2", say=said.append, save=lambda _: None)
    assert any(line.strip().startswith("https://") and line.endswith("01/00000001.jpg") for line in said)
