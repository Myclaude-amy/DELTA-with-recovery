from __future__ import annotations

import os

import pytest

from closed_loop.pddl_io import parse_domain, parse_goal
from closed_loop.planning import BFSPlanner
from data import example

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

COMMON_PREDS = {
    "agent_at", "item_at", "neighbor", "item_pickable", "item_accessible", "agent_loaded",
    "agent_has_item", "item_openable", "item_open", "item_in", "item_inside",
}
COMMON_ACTS = {"goto", "pick", "drop", "open", "close", "pick_from"}
SPECIFIC = {
    "dining": {"place_on"},
    "clean": {"dispose", "wash"},
    "laundry": {"wash", "place_on"},
}


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


@pytest.mark.parametrize("name", ["dining", "clean", "laundry"])
def test_thor_domains_parse(name):
    dom = parse_domain(_read("data", "pddl", "domain", "thor_%s_domain.pddl" % name))
    assert set(dom.types) >= {"agent", "room", "item"}
    assert COMMON_PREDS <= set(dom.predicates)
    assert (COMMON_ACTS | SPECIFIC[name]) <= set(dom.actions)


def test_thor_domains_solvable_open_then_pick():
    dom = _read("data", "pddl", "domain", "thor_clean_domain.pddl")
    prob = """(define (problem t)
    (:domain thor_clean)
    (:objects
        robot - agent
        kitchen_1 - room
        mug_1 cabinet_1 sinkbasin_1 - item
    )
    (:init
        (agent_at robot kitchen_1)
        (item_at cabinet_1 kitchen_1)
        (item_at sinkbasin_1 kitchen_1)
        (item_openable cabinet_1)
        (item_in mug_1 cabinet_1)
        (item_inside mug_1)
        (item_pickable mug_1)
        (item_dirty mug_1)
        (item_is_sink sinkbasin_1)
    )
    (:goal (not (item_dirty mug_1)))
)
"""
    res = BFSPlanner().solve(dom, prob, 30)
    assert res.plan, res.err_msg
    verbs = [s.strip("()").split()[0] for s in res.plan]
    assert verbs.index("open") < verbs.index("pick_from") < verbs.index("wash")


def test_thor_examples_registered():
    assert example.get_example("thor_dining")["goal"] == (
        "Set up the dining table: place a plate, a fork, a butter knife, a spoon and a cup "
        "on the dining table. Also bring a candle to the dining table.")
    for n in ("thor_dining", "thor_clean", "thor_laundry"):
        ex = example.get_example(n)
        assert ex["subgoal_pddl"]
        assert len(ex["subgoal"]) == len(ex["subgoal_pddl"])
        for g in ex["subgoal_pddl"]:
            assert parse_goal(g)
