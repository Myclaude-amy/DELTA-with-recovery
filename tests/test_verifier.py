from __future__ import annotations

import os

import pytest

from closed_loop.executor import ActionOutcome
from closed_loop.pddl_io import Literal, parse_domain
from closed_loop.verifier import FailureType, classify_plan_failure, explicit_cause, goal_unmet

ROOT = os.path.dirname(os.path.dirname(__file__))


def dom():
    with open(os.path.join(ROOT, "data", "pddl", "domain", "thor_dining_domain.pddl")) as f:
        return parse_domain(f.read())


def test_classify_exit_codes():
    assert classify_plan_failure(2) == FailureType.INFEASIBLE
    assert classify_plan_failure(3) == FailureType.INFEASIBLE
    for c in (4, 5, 6):
        assert classify_plan_failure(c) == FailureType.PDDL_ERROR
    assert classify_plan_failure(99) == FailureType.PDDL_ERROR
    with pytest.raises(ValueError):
        classify_plan_failure(1)


def test_goal_unmet_observed():
    goal = [Literal(True, ("item_at", "a", "k")), Literal(False, ("agent_loaded", "robot")),
            Literal(True, ("item_on", "a", "t"))]
    obs = {("item_at", "a", "k"), ("agent_loaded", "robot")}
    assert goal_unmet(goal, obs, set()) == goal[1:]


def test_unobservable_literal_uses_believed_state():
    lit = Literal(True, ("item_is_dining_table", "t"))
    assert goal_unmet([lit], set(), {("item_is_dining_table", "t")}) == []
    assert goal_unmet([lit], {("item_is_dining_table", "t")}, set()) == [lit]


def test_explicit_cause_lists_unmet_preconditions():
    obs = {("agent_at", "robot", "kitchen_1"), ("agent_loaded", "robot"),
           ("agent_has_item", "robot", "cup_1"), ("item_at", "mug_1", "kitchen_1"),
           ("item_pickable", "mug_1"), ("item_accessible", "mug_1")}
    o = ActionOutcome(False, "Agent hand is full", [], "(pick robot mug_1 kitchen_1)")
    s = explicit_cause(o, dom(), obs)
    assert s.startswith("Agent hand is full; unmet preconditions: ")
    assert "(not (agent_loaded robot))" in s


def test_explicit_cause_fallbacks():
    d = dom()
    assert explicit_cause(ActionOutcome(False, "e", [], "(bogus robot)"), d, set()) == "e"
    assert explicit_cause(ActionOutcome(False, "e", [], "(pick robot)"), d, set()) == "e"
    assert explicit_cause(ActionOutcome(False, "e", [], "garbage(("), d, set()) == "e"
