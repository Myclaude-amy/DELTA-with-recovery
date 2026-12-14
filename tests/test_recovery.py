from __future__ import annotations

from closed_loop.recovery import RecoveryConfig, run_closed_loop
from tests.helpers import domain_text, make_context

OPEN_CAB = "(:goal (and (item_open cabinet_1)))"
MUG_ON_TABLE = "(:goal (and (item_on mug_1 diningtable_1)))"
HAS_PLATE = "(:goal (and (agent_has_item robot plate_1)))"
HAS_MUG = "(:goal (and (agent_has_item robot mug_1)))"
IMPOSSIBLE = "(:goal (and (item_on mug_1 plate_1)))"
GOOD_REPLAN = ("The cabinet must be opened first.\n"
               "```\n" + OPEN_CAB + "\n```\n"
               "```\n" + MUG_ON_TABLE + "\n```\n")
FAR = "object not visible or too far"


def events(ctx, name):
    return [e for e in ctx.log if e["event"] == name]


def test_no_failure_success_no_llm():
    ctx = make_context("thor_dining", subgoals=[OPEN_CAB, MUG_ON_TABLE])
    res = run_closed_loop(ctx, RecoveryConfig())
    assert res.success and not res.domain_error
    assert res.llm_calls == 0
    assert res.tier_triggered == {}
    assert res.subgoals_completed == res.subgoals_total == 2
    assert res.all_actions_succeeded and res.actions_executed > 0
    assert events(ctx, "final_observation")


def test_l1_retry_fixes_transient_pick_failure():
    ctx = make_context("thor_dining", subgoals=[HAS_PLATE],
                       fails=[("PickupObject", 1, FAR)])
    res = run_closed_loop(ctx, RecoveryConfig())
    assert res.success
    assert res.tier_triggered.get(1) == 1 and res.tier_succeeded.get(1) == 1
    assert res.llm_calls == 0
    assert res.failures.get("execution") == 1
    assert not res.all_actions_succeeded


def test_l2_replans_after_closed_cabinet():
    def wrong_init(init):
        # LLM believes the mug lies openly in the kitchen
        return {a for a in init
                if a not in {("item_in", "mug_1", "cabinet_1"), ("item_inside", "mug_1")}}

    ctx = make_context("thor_clean", subgoals=[HAS_MUG], edit_init=wrong_init)
    res = run_closed_loop(ctx, RecoveryConfig())
    assert res.success
    assert res.tier_triggered.get(1) == 1 and not res.tier_succeeded.get(1)
    assert res.tier_succeeded.get(2) == 1
    assert res.llm_calls == 0
    syncs = events(ctx, "sync")
    assert syncs and "(item_in mug_1 cabinet_1)" in syncs[0]["added"]
    replan = events(ctx, "plan")[-1]["plan"]
    assert any(a.startswith("(open") for a in replan)
    assert any(a.startswith("(pick_from") for a in replan)


def test_l3_redecompose_on_infeasible_subgoal():
    ctx = make_context("thor_dining", subgoals=[IMPOSSIBLE], llm_responses=[GOOD_REPLAN],
                       gt_goal=MUG_ON_TABLE)
    res = run_closed_loop(ctx, RecoveryConfig())
    assert res.success
    assert res.llm_calls == 1
    assert res.tier_triggered.get(3) == 1 and res.tier_succeeded.get(3) == 1
    assert res.failures.get("infeasible") == 1
    assert len(events(ctx, "llm_prompt")) == 1 and len(events(ctx, "llm_response")) == 1
    assert res.subgoals_completed == 2


def test_l3_unparseable_response_counts_as_attempt():
    ctx = make_context("thor_dining", subgoals=[IMPOSSIBLE],
                       llm_responses=["I am not sure what to do.", GOOD_REPLAN],
                       gt_goal=MUG_ON_TABLE)
    res = run_closed_loop(ctx, RecoveryConfig())
    assert res.tier_triggered[3] == 2
    assert res.success
    assert res.llm_calls == 2


def test_only_tier3_ablation():
    ctx = make_context("thor_dining", subgoals=[HAS_PLATE], llm_responses=[
        "Try again.\n```\n" + HAS_PLATE + "\n```\n"], fails=[("PickupObject", 1, FAR)])
    res = run_closed_loop(ctx, RecoveryConfig(tiers=frozenset({3})))
    assert res.success
    assert 1 not in res.tier_triggered and 2 not in res.tier_triggered
    assert res.tier_triggered[3] == 1
    assert res.llm_calls == 1
    prompt = events(ctx, "llm_prompt")[0]["prompt"]
    assert "because" in prompt and FAR in prompt


def test_caps_exhausted_fails():
    ctx = make_context("thor_dining", subgoals=[HAS_PLATE], llm_responses=[
        "```\n" + HAS_PLATE + "\n```\n"], fails=[("PickupObject", 99, FAR)])
    res = run_closed_loop(ctx, RecoveryConfig(max_redecomp=1))
    assert res.success is False and not res.domain_error
    assert res.tier_triggered[3] == 1
    assert res.tier_triggered[2] == 4  # max_replans per subgoal, two subgoal lists
    assert res.llm_calls == 1
    assert events(ctx, "final_observation")


def test_domain_mismatch_short_circuits():
    bad = domain_text("thor_dining").replace("(:action pick\n", "(:action grab\n")
    ctx = make_context("thor_dining", subgoals=[HAS_PLATE], llm_domain_text=bad)
    res = run_closed_loop(ctx, RecoveryConfig())
    assert res.domain_error and not res.success
    assert res.actions_executed == 0
    assert not events(ctx, "action")
