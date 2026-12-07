"""The Conftest policies (D47), evaluated with regopy on a stand-in plan: the good plan passes, and every mutation in
scripts/iac_must_fail.py is denied with its rule's message. The laptop and CI run the same mutations on the real
plan with Conftest (`scripts/iac.sh gate`)."""

import json

import iac_must_fail
import plan_fixture
import pytest
from regopy import Interpreter

POLICY = iac_must_fail.POLICY


def denials(plan: dict) -> list[str]:
    interpreter = Interpreter()
    for path in sorted(POLICY.glob("*.rego")):
        interpreter.add_module(path.name, path.read_text(encoding="utf-8"))
    # regopy doesn't escape quotes in its JSON output, and the messages carry addresses with for_each keys
    # (workload["api-acrpull"]): the addresses get single quotes here, Conftest's own output is unaffected
    plan = json.loads(json.dumps(plan))
    for rc in plan["resource_changes"]:
        rc["address"] = rc["address"].replace('"', "'")
    interpreter.set_input(plan)
    result = json.loads(str(interpreter.query("x := data.main.deny")))
    return sorted(result["bindings"]["x"])


def test_the_good_plan_passes():
    assert denials(plan_fixture.plan()) == []


def test_the_stand_in_plan_has_every_resource():
    assert len(plan_fixture.plan()["resource_changes"]) == 61


def test_mutation_names_are_unique():
    names = [m.name for m in iac_must_fail.MUTATIONS]
    assert len(names) == len(set(names)) == 47


@pytest.mark.parametrize("mutation", iac_must_fail.MUTATIONS, ids=lambda m: m.name)
def test_every_mutation_is_denied(mutation):
    [(name, ok, detail)] = iac_must_fail.check(plan_fixture.plan(), denials, [mutation])
    assert ok, f"{name}: {detail}"


def test_a_target_that_moved_is_stale():
    moved = iac_must_fail.Mutation("moved", "azurerm_container_app.gone", "x", path=("name",), value="y")
    [(_, ok, detail)] = iac_must_fail.check(plan_fixture.plan(), denials, [moved])
    assert not ok and detail.startswith("STALE")


def test_a_denied_baseline_stops_the_run():
    plan = iac_must_fail.apply(plan_fixture.plan(), iac_must_fail.MUTATIONS[0])
    [(name, ok, _)] = iac_must_fail.check(plan, denials, iac_must_fail.MUTATIONS)
    assert (name, ok) == ("BASELINE", False)


def test_a_rule_that_lets_a_mutation_through_is_reported():
    """An evaluator that denies nothing: every mutation must come back SURVIVED, none counted as denied."""
    results = iac_must_fail.check(plan_fixture.plan(), lambda plan: [], iac_must_fail.MUTATIONS[:3])
    assert [ok for _, ok, _ in results] == [False, False, False]
    assert all(detail.startswith("SURVIVED") for _, _, detail in results)


def test_a_denial_with_another_rules_message_does_not_count():
    mutation = iac_must_fail.MUTATIONS[0]
    [(_, ok, detail)] = iac_must_fail.check(
        plan_fixture.plan(), lambda plan: ["some other rule"] if plan != plan_fixture.plan() else [], [mutation]
    )
    assert not ok and detail.startswith("SURVIVED")
