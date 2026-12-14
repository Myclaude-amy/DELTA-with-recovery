from __future__ import annotations

import os

import pytest

from closed_loop.pddl_io import (
    Literal, PDDLParseError, UnsupportedPDDL, apply, ground, parse_action_str, parse_domain,
    parse_goal, parse_problem, render_problem, unmet,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


def _dining():
    return parse_domain(_read("data", "pddl", "domain", "dining_domain.pddl"))


def test_parse_delta_dining_domain():
    d = _dining()
    assert d.name == "dining"
    assert set(d.actions) == {"goto", "pick", "drop", "place_on"}
    assert d.predicates["item_on"] == 2
    assert d.actions["pick"].params[1] == ("?i", "item")
    assert Literal(False, ("agent_loaded", "?a")) in d.actions["pick"].pre


def test_parse_delta_problem_roundtrip():
    p = parse_problem(_read("data", "pddl", "problem", "parole_dining_problem.pddl"))
    assert ("item_on", "plate", "dining_table") in [l.atom for l in p.goal]
    assert parse_problem(render_problem(p)) == p
    text = render_problem(p)
    for marker in ("objects", "init", "goal"):
        assert "    ; Begin %s\n" % marker in text
        assert "\n    ; End %s\n" % marker in text


def test_parse_goal_single_and_and():
    assert parse_goal("(:goal\n (item_on fork dining_table)\n)") == [
        Literal(True, ("item_on", "fork", "dining_table"))]
    g = parse_goal("(:goal (and (a x) (not (b y))))")
    assert g == [Literal(True, ("a", "x")), Literal(False, ("b", "y"))]


def test_ground_and_apply_pick():
    d = _dining()
    pick = d.actions["pick"]
    state = {("agent_at", "robot", "kitchen"), ("item_at", "plate", "kitchen"),
             ("item_accessible", "plate"), ("item_pickable", "plate")}
    args = ["robot", "plate", "kitchen"]
    pre, _, _ = ground(pick, args)
    assert unmet(pre, state) == []
    new = apply(pick, args, state)
    assert ("agent_has_item", "robot", "plate") in new
    assert ("item_at", "plate", "kitchen") not in new
    assert ("item_at", "plate", "kitchen") in state  # input not mutated


def test_unsupported_raises():
    text = """(define (domain x) (:types t)
      (:predicates (p ?a - t))
      (:action a :parameters (?a - t)
        :precondition (forall (?b - t) (p ?b))
        :effect (p ?a)))"""
    with pytest.raises(UnsupportedPDDL):
        parse_domain(text)


def test_parse_action_str_both_formats():
    want = ("pick", ["robot", "plate", "kitchen"])
    assert parse_action_str("(pick robot plate kitchen)") == want
    assert parse_action_str("pick(robot:agent,plate:item,kitchen:room)") == want


@pytest.mark.parametrize("text", [
    "(define (domain d) (:action))",
    "(define (domain d) (:action (x)))",
    "(define (domain))",
    "(define (domain (x)))",
    "(define (domain d) (:types t) (:action a :parameters ?x :effect (p ?x)))",
    "(define (domain d) (:action a :parameters (?x - t) :precondition p))",
    "(define (domain d) (:predicates (p ?a - t) p2 x))",
    "(define (domain d) (:predicates ((p))))",
    "(define",
])
def test_malformed_domain_raises_parse_error(text):
    with pytest.raises(PDDLParseError):
        parse_domain(text)


@pytest.mark.parametrize("text", [
    "(define (problem))",
    "(define (problem (x)))",
    "(define (problem p) (:domain))",
    "(define (problem p) (:domain (d)))",
    "(define (problem p) (:init x))",
    "(define (problem p) (:objects a - ))",
    "(define (problem p) (:goal (a) (b)))",
])
def test_malformed_problem_raises_parse_error(text):
    with pytest.raises(PDDLParseError):
        parse_problem(text)
