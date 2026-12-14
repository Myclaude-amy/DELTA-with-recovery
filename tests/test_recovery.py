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


def _prune(*drop):
    """edit_init + objects edit simulating Stage-2 pruning of ``drop``: no atom
    mentions them and the LLM wrongly believes mug_1 lies openly in the room."""
    def edit(init):
        return {a for a in init
                if not set(a[1:]) & set(drop) and a != ("item_inside", "mug_1")}
    return edit


def _pruned_ctx(*drop):
    from tests.helpers import StrictPlanner
    ctx = make_context("thor_clean", subgoals=[HAS_MUG], edit_init=_prune(*drop))
    for n in drop:
        del ctx.problem.objects[n]
    ctx.planner = StrictPlanner()
    return ctx


def test_strict_planner_rejects_undeclared_objects():
    from closed_loop.pddl_io import render_problem
    from tests.helpers import StrictPlanner
    ctx = make_context("thor_clean")
    p = ctx.problem
    p.init = set(p.init) | {("item_at", "unicorn_1", "kitchen_1")}
    res = StrictPlanner().solve(ctx.llm_domain_text, render_problem(p), 10)
    assert res.exit_code == 4 and "unicorn_1" in res.err_msg


def test_l2_sync_declares_parent_of_pruned_receptacle():
    ctx = _pruned_ctx("cabinet_1")
    res = run_closed_loop(ctx, RecoveryConfig())
    assert res.success, [e for e in ctx.log if e["event"] in ("plan", "failure")]
    assert res.tier_succeeded.get(2) == 1 and res.llm_calls == 0
    sync = events(ctx, "sync")[0]
    assert sync["declared"] == ["cabinet_1"]
    assert ctx.problem.objects["cabinet_1"] == "item"
    replan = events(ctx, "plan")[-1]
    assert replan["exit_code"] == 1
    assert any(a.startswith("(open") for a in replan["plan"])
    assert any(a.startswith("(pick_from") for a in replan["plan"])


def test_sync_drops_atoms_over_undeclared_objects():
    ctx = _pruned_ctx("cabinet_1", "cloth_1")
    res = run_closed_loop(ctx, RecoveryConfig())
    assert res.success
    sync = events(ctx, "sync")[0]
    assert sync["declared"] == ["cabinet_1"]  # cloth_1 is no parent of a declared item
    assert not any("cloth_1" in a for a in sync["added"])
    assert "cloth_1" not in ctx.problem.objects
    for ev in events(ctx, "plan"):
        assert ev["exit_code"] == 1, ev


class _Crash(Exception):
    pass


def _crash_after(ctx, n):
    """The simulator's step raises from its ``n``-th call on (a dead backend)."""
    sim = ctx.sim
    real = sim.step
    calls = []

    def step(action, **kw):
        calls.append(action)
        if len(calls) >= n:
            raise _Crash("thor server died")
        return real(action, **kw)

    sim.step = step
    return calls


def test_simulator_crash_raises_infra_error_after_final_state():
    import pytest
    from closed_loop.recovery import InfraError
    ctx = make_context("thor_dining", subgoals=[OPEN_CAB, MUG_ON_TABLE])
    calls = _crash_after(ctx, 2)
    with pytest.raises(InfraError) as ei:
        run_closed_loop(ctx, RecoveryConfig())
    assert "thor server died" in str(ei.value)
    assert len(calls) == 2  # aborted at once: no L1 retries against a dead simulator
    assert events(ctx, "infra_error") and events(ctx, "final_observation")
    assert not events(ctx, "llm_prompt")


def test_observe_crash_raises_infra_error():
    import pytest
    from closed_loop.baselines import run_cape
    from closed_loop.recovery import InfraError
    ctx = make_context("thor_dining", subgoals=[HAS_PLATE], fails=[("PickupObject", 5, FAR)])

    def dead():
        raise _Crash("metadata unavailable")

    ctx.sim.objects = dead
    with pytest.raises(InfraError):
        run_cape(ctx, RecoveryConfig())


HAS_UNICORN = "(:goal (and (agent_has_item robot unicorn_9)))"


def test_unknown_object_goes_to_l3_with_problem_fix_and_objects_merge():
    def invent(init):
        room = [a for a in init if a[0] == "agent_at"][0][2]
        return init | {("item_at", "unicorn_9", room), ("item_pickable", "unicorn_9"),
                       ("item_accessible", "unicorn_9")}

    fix = ("unicorn_9 does not exist; take the plate instead.\n"
           "```\n" + HAS_PLATE + "\n```\n"
           "```\n(:objects\n    sponge_7 - item\n)\n```\n")
    ctx = make_context("thor_dining", subgoals=[HAS_UNICORN], edit_init=invent,
                       llm_responses=[fix], gt_goal=HAS_PLATE)
    ctx.problem.objects["unicorn_9"] = "item"  # the LLM problem declares its invention
    res = run_closed_loop(ctx, RecoveryConfig())
    assert res.success
    assert res.failures == {"pddl_error": 1}
    assert events(ctx, "failure")[0]["tier"] == 3  # no L1/L2 for a PDDL error
    assert 1 not in res.tier_triggered and 2 not in res.tier_triggered
    assert res.tier_triggered[3] == 1 and res.tier_succeeded[3] == 1
    act = [e for e in events(ctx, "action") if not e["success"]][0]
    assert act["error"].startswith("unknown object unicorn_9")
    content = events(ctx, "llm_prompt")[0]["content"]
    assert "(:objects ...)" in content  # allow_problem_fix instructions
    assert ctx.problem.objects["sponge_7"] == "item"  # merged ...
    assert ctx.problem.objects["plate_1"] == "item" and ctx.problem.objects["robot"] == "agent"
