from __future__ import annotations

from closed_loop.baselines import run_cape, run_open_loop
from closed_loop.recovery import RecoveryConfig
from tests.helpers import make_context

HAS_PLATE = "(:goal (and (agent_has_item robot plate_1)))"
MUG_ON_TABLE = "(:goal (and (item_on mug_1 diningtable_1)))"
OPEN_CAB = "(:goal (and (item_open cabinet_1)))"
FAR = "object not visible or too far"


def events(ctx, name):
    return [e for e in ctx.log if e["event"] == name]


def hold_plate(ctx):
    ctx.sim.reset([{"action": "PickupObject", "objectId": "Plate|1"}])
    assert ctx.sim.agent()["heldObjectId"] == "Plate|1"


def test_open_loop_success_without_failures():
    ctx = make_context("thor_dining", subgoals=[OPEN_CAB, MUG_ON_TABLE])
    res = run_open_loop(ctx)
    assert res.success and not res.domain_error
    assert res.llm_calls == 0 and res.tier_triggered == {}
    assert res.subgoals_completed == res.subgoals_total == 2
    assert events(ctx, "final_observation")


def test_open_loop_stops_at_first_failure():
    ctx = make_context("thor_dining", subgoals=[HAS_PLATE],
                       fails=[("PickupObject", 1, FAR)])
    res = run_open_loop(ctx)
    assert not res.success and not res.all_actions_succeeded
    plan = events(ctx, "plan")[0]["plan"]
    pick = [i for i, a in enumerate(plan) if a.startswith("(pick")][0]
    assert res.actions_executed == pick + 1
    assert res.failures.get("execution") == 1
    assert res.subgoals_completed == 0


def test_cape_inserts_corrective_action():
    ctx = make_context("thor_dining", subgoals=[HAS_PLATE],
                       llm_responses=["```\n(drop robot plate_1 kitchen_1)\n```"])
    hold_plate(ctx)
    res = run_cape(ctx, RecoveryConfig())
    assert res.success
    assert res.llm_calls == 1
    assert res.tier_triggered == {3: 1} and res.tier_succeeded == {3: 1}
    assert len(events(ctx, "llm_prompt")) == 1


def test_cape_rejects_invalid_correction():
    ctx = make_context("thor_dining", subgoals=[HAS_PLATE],
                       llm_responses=["```\n(teleport robot kitchen_1)\n```"] * 3)
    hold_plate(ctx)
    res = run_cape(ctx, RecoveryConfig())
    assert not res.success
    assert res.tier_triggered == {3: 3} and not res.tier_succeeded
    assert res.llm_calls == 3


def test_cape_rejects_unknown_object_and_llm_exception():
    ctx = make_context("thor_dining", subgoals=[HAS_PLATE],
                       llm_responses=["```\n(drop robot ghost_9 kitchen_1)\n```"])
    hold_plate(ctx)
    res = run_cape(ctx, RecoveryConfig(max_redecomp=2))
    assert not res.success and res.tier_triggered == {3: 2}


def test_baselines_domain_error():
    bad = "(define (domain x) (:predicates (p)) (:action fly :parameters (?a) :effect (p)))"
    ctx = make_context("thor_dining", subgoals=[HAS_PLATE], llm_domain_text=bad)
    res = run_open_loop(ctx)
    assert res.domain_error and not res.success
    assert events(ctx, "final_observation")
