from __future__ import annotations

import json
import os

from closed_loop.executor import TRANSLATABLE, Executor, check_alignment
from closed_loop.naming import NameMap
from closed_loop.pddl_io import parse_domain
from sim.fake_sim import FakeSim

ROOT = os.path.dirname(os.path.dirname(__file__))
FIX = os.path.join(os.path.dirname(__file__), "fixtures")
DOM = os.path.join(ROOT, "data", "pddl", "domain")


def make():
    with open(os.path.join(FIX, "mini_house.json")) as f:
        house = json.load(f)
    with open(os.path.join(FIX, "mini_metadata.json")) as f:
        meta = json.load(f)
    sim = FakeSim(house, meta)
    names = NameMap(sim.objects(), [r.name for r in sim.rooms()])
    return sim, names, Executor(sim, names, sim.rooms())


def obj(sim, oid):
    return [o for o in sim.objects() if o["objectId"] == oid][0]


def load(name):
    with open(os.path.join(DOM, name)) as f:
        return parse_domain(f.read())


def test_alignment_ok_for_reference_domain():
    for n in ("thor_dining_domain.pddl", "thor_clean_domain.pddl", "thor_laundry_domain.pddl"):
        d = load(n)
        assert check_alignment(d, d) == []


def test_alignment_detects_renamed_action():
    ref = load("thor_dining_domain.pddl")
    llm = load("thor_dining_domain.pddl")
    llm.actions["put"] = llm.actions.pop("place_on")
    assert check_alignment(llm, ref)
    assert "goto" in TRANSLATABLE


def test_goto_then_pick_succeeds_on_fake():
    sim, names, ex = make()
    o = ex.run("(goto robot kitchen_1 livingroom_1)")
    assert o.success and o.thor_actions == ["Teleport"]
    o = ex.run("(goto robot livingroom_1 kitchen_1)")
    assert o.success
    assert ex.run("(open robot cabinet_1 kitchen_1)").success
    o = ex.run("(pick_from robot mug_1 cabinet_1 kitchen_1)")
    assert o.success, o.thor_error
    assert o.thor_actions == ["Teleport", "PickupObject"]
    assert sim.agent()["heldObjectId"] == "Mug|1"


def test_pick_far_object_attempt0_fails_attempt1_succeeds():
    sim, names, ex = make()
    sim.inject_failure("PickupObject", 1, "object not visible or too far")
    o0 = ex.run("(pick robot plate_1 kitchen_1)", attempt=0)
    assert not o0.success and "too far" in o0.thor_error
    o1 = ex.run("(pick robot plate_1 kitchen_1)", attempt=1)
    assert o1.success


def test_unknown_object_returns_failure():
    sim, names, ex = make()
    o = ex.run("(pick robot unicorn_9 kitchen_1)")
    assert not o.success and o.thor_error == "unknown object unicorn_9"
    assert o.thor_actions == []
    o = ex.run("(frobnicate robot kitchen_1)")
    assert not o.success
    o = ex.run("garbage ((")
    assert not o.success


def test_wash_cleans_cloth():
    sim, names, ex = make()
    ex.run("(goto robot kitchen_1 kitchen_1)")
    assert ex.run("(pick robot cloth_1 kitchen_1)").success
    assert obj(sim, "Cloth|1")["isDirty"]
    o = ex.run("(wash robot cloth_1 sinkbasin_1 kitchen_1)")
    assert o.success, o.thor_error
    # ProcTHOR sinks are too small for plates and bowls (PutObject fails), so wash
    # cleans the held item at the sink with CleanObject (verification A4 rule)
    assert o.thor_actions[-2:] == ["Teleport", "CleanObject"]
    assert not obj(sim, "Cloth|1")["isDirty"]
    assert sim.agent()["heldObjectId"] == "Cloth|1"


def test_wash_requires_holding_the_item():
    sim, names, ex = make()
    ex.run("(goto robot kitchen_1 kitchen_1)")
    o = ex.run("(wash robot cloth_1 sinkbasin_1 kitchen_1)")
    assert not o.success and "not holding" in o.thor_error
    assert "CleanObject" not in o.thor_actions
    assert obj(sim, "Cloth|1")["isDirty"]
