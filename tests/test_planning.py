from __future__ import annotations

import os

import pytest

from closed_loop.pddl_io import (
    Literal, apply, ground, parse_action_str, parse_domain, parse_problem, render_problem, unmet,
)
from closed_loop.planning import BFSPlanner, FDPlanner

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


def _texts(goal_atom):
    dom = _read("data", "pddl", "domain", "dining_domain.pddl")
    prob = parse_problem(_read("data", "pddl", "problem", "parole_dining_problem.pddl"))
    prob.goal = [Literal(True, goal_atom)]
    return dom, render_problem(prob)


def _check_plan(dom_text, prob_text, plan):
    dom, prob = parse_domain(dom_text), parse_problem(prob_text)
    state = set(prob.init)
    for step in plan:
        name, args = parse_action_str(step)
        action = dom.actions[name]
        pre, _, _ = ground(action, args)
        assert not unmet(pre, state)
        state = apply(action, args, state)
    assert not unmet(prob.goal, state)


def test_bfs_solves_single_subgoal():
    dom, prob = _texts(("item_on", "fork", "dining_table"))
    res = BFSPlanner().solve(dom, prob, 30)
    assert res.exit_code == 1
    assert res.plan[-1].startswith("(place_on") and "fork" in res.plan[-1]
    _check_plan(dom, prob, res.plan)


def test_bfs_unsolvable_returns_2():
    dom, prob = _texts(("item_on", "dining_table", "fork"))
    res = BFSPlanner().solve(dom, prob, 30)
    assert res.exit_code == 2 and res.plan is None


def test_bfs_parse_error_returns_5():
    dom, prob = _texts(("item_on", "fork", "dining_table"))
    prob = prob.replace("(:init", "(:init\n        (bogus_pred fork)")
    res = BFSPlanner().solve(dom, prob, 30)
    assert res.exit_code == 5 and "bogus_pred" in res.err_msg
    res = BFSPlanner().solve(dom, "(define (problem", 30)
    assert res.exit_code == 5


def test_bfs_state_limit_returns_3():
    dom, prob = _texts(("item_on", "fork", "dining_table"))
    assert BFSPlanner(max_states=2).solve(dom, prob, 30).exit_code == 3


def test_fd_planner_matches_bfs():
    pytest.importorskip("pddlgym")
    dom, prob = _texts(("item_on", "fork", "dining_table"))
    res = FDPlanner().solve(dom, prob, 60)
    assert res.exit_code == 1


def test_fd_env_setup_failure_returns_6(monkeypatch, tmp_path):
    import sys
    import types

    pddlgym = types.ModuleType("pddlgym")

    def make(env_id):
        raise RuntimeError("Environment %s not registered" % env_id)

    pddlgym.make = make
    pkg = types.ModuleType("pddlgym_planners")
    fd = types.ModuleType("pddlgym_planners.fd")
    fd.FD = object
    planner = types.ModuleType("planner")
    planner.PDDLGYM_PATH = str(tmp_path)
    planner.export_domain_to_pddlgym = lambda *a, **k: None
    planner.export_problem_to_pddlgym = lambda *a, **k: None
    planner.register_new_pddlgym_env = lambda *a, **k: None
    gym = types.ModuleType("gym")
    envs = types.ModuleType("gym.envs")
    reg = types.ModuleType("gym.envs.registration")
    reg.registry = {}
    reg.register = lambda **k: None
    for n, m in [("pddlgym", pddlgym), ("pddlgym_planners", pkg), ("pddlgym_planners.fd", fd),
                 ("planner", planner), ("gym", gym), ("gym.envs", envs),
                 ("gym.envs.registration", reg)]:
        monkeypatch.setitem(sys.modules, n, m)
    dom, prob = _texts(("item_on", "fork", "dining_table"))
    res = FDPlanner().solve(dom, prob, 5)
    assert res.exit_code == 6 and "not registered" in res.err_msg
