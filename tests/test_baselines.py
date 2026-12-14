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


def test_no_sync_and_planning_failure_tier_zero():
    for run in (lambda c: run_open_loop(c),
                lambda c: run_cape(c, RecoveryConfig())):
        ctx = make_context("thor_dining", subgoals=[HAS_PLATE],
                           llm_responses=["```\n(drop robot plate_1 kitchen_1)\n```"])
        hold_plate(ctx)
        run(ctx)
        assert not events(ctx, "sync")
    ctx = make_context("thor_dining", subgoals=["(:goal (and (item_on mug_1 plate_1)))"])
    res = run_cape(ctx, RecoveryConfig())
    assert not res.success and res.failures
    fails = events(ctx, "failure")
    assert fails and all(e["tier"] == 0 for e in fails)
    assert not events(ctx, "llm_prompt")


def test_believed_is_single_application_of_predicted_state(monkeypatch):
    from closed_loop import recovery
    from closed_loop.pddl_io import apply, parse_action_str, parse_domain
    seen = []
    real = recovery.goal_unmet
    monkeypatch.setattr(recovery, "goal_unmet",
                        lambda g, o, b: seen.append(set(b)) or real(g, o, b))
    ctx = make_context("thor_dining", subgoals=[OPEN_CAB, MUG_ON_TABLE])
    dom = parse_domain(ctx.llm_domain_text)
    init = set(ctx.problem.init)
    res = run_open_loop(ctx)
    assert res.success
    state = init
    for e in events(ctx, "plan"):
        for step in e["plan"]:
            name, args = parse_action_str(step)
            state = apply(dom.actions[name], args, state)
    assert seen == [state]


def test_cape_retry_prompt_carries_rejection_reason():
    ctx = make_context("thor_dining", subgoals=[HAS_PLATE], llm_responses=[
        "```\n(teleport robot kitchen_1)\n```",
        "```\n(drop robot plate_1 kitchen_1)\n```"])
    hold_plate(ctx)
    res = run_cape(ctx, RecoveryConfig())
    assert res.success and res.llm_calls == 2
    first, second = [e["prompt"] for e in events(ctx, "llm_prompt")]
    assert "previous correction" not in first
    assert "Your previous correction ((teleport robot kitchen_1))" in second
    assert "unknown action teleport" in second
    assert "Output a different corrective action sequence." in second


def test_cape_rejection_reasons():
    from closed_loop.baselines import _Baseline
    from closed_loop.pddl_io import parse_domain
    from closed_loop.recovery import Controller, RecoveryConfig as Cfg
    ctx = make_context("thor_dining")
    base = _Baseline(Controller(ctx, Cfg(), parse_domain(ctx.llm_domain_text)), cape=True)
    assert base.reject([]) == "it contained no parseable action"
    assert base.reject(["(teleport robot kitchen_1)"]) == \
        "(teleport robot kitchen_1) uses the unknown action teleport"
    assert "wrong number of arguments" in base.reject(["(drop robot plate_1)"])
    assert base.reject(["(drop robot ghost_9 kitchen_1)"]) == \
        "(drop robot ghost_9 kitchen_1) uses the unknown object ghost_9"
    assert base.reject(["(drop robot plate_1 kitchen_1)"]) is None
