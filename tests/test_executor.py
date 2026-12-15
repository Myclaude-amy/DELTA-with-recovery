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


class _PoseSim(FakeSim):
    """FakeSim that also offers interactable poses (as ThorSim does) and records steps."""

    def __init__(self, house, meta, poses):
        super().__init__(house, meta)
        self._poses = poses
        self.steps = []

    def interactable_poses(self, object_id):
        return [dict(p) for p in self._poses.get(object_id, [])]

    def step(self, action, **kw):
        self.steps.append((action, kw))
        return super().step(action, **kw)


def _make_pose_sim(poses_for):
    with open(os.path.join(FIX, "mini_house.json")) as f:
        house = json.load(f)
    with open(os.path.join(FIX, "mini_metadata.json")) as f:
        meta = json.load(f)
    sim = _PoseSim(house, meta, {})
    sim._poses = poses_for(sim)
    names = NameMap(sim.objects(), [r.name for r in sim.rooms()])
    return sim, names, Executor(sim, names, sim.rooms())


def _pose_near(o, dx, standing=False, horizon=0.0):
    p = o["position"]
    return {"x": p["x"] + dx, "y": 0.9, "z": p["z"], "rotation": 270.0,
            "standing": standing, "horizon": horizon}


def test_pick_uses_interactable_pose_in_agent_room():
    """Objects on the floor next to the nearest position are out of view; THOR's
    interactable poses (e.g. crouched, level camera) can see them."""
    def poses(sim):
        o = obj(sim, "Cloth|1")
        far_room = {"x": 100.0, "y": 0.9, "z": 100.0, "rotation": 0.0, "standing": True, "horizon": 30.0}
        return {"Cloth|1": [far_room, _pose_near(o, 0.5), _pose_near(o, 0.3)]}
    sim, names, ex = _make_pose_sim(poses)
    ex.run("(goto robot kitchen_1 kitchen_1)")
    c = dict(obj(sim, "Cloth|1")["position"])  # before the pick (a held item moves)
    sim.steps.clear()
    o = ex.run("(pick robot cloth_1 kitchen_1)")
    assert o.success, o.thor_error
    action, kw = sim.steps[0]
    assert action == "Teleport"
    assert abs(kw["position"]["x"] - (c["x"] + 0.3)) < 1e-6  # nearest pose in the room first
    assert kw["standing"] is False and kw["horizon"] == 0.0
    assert kw["rotation"] == {"x": 0, "y": 270.0, "z": 0}


def test_pick_retry_takes_next_distinct_interactable_position():
    def poses(sim):
        o = obj(sim, "Cloth|1")
        return {"Cloth|1": [_pose_near(o, 0.3), _pose_near(o, 0.3, standing=True), _pose_near(o, -0.5)]}
    sim, names, ex = _make_pose_sim(poses)
    ex.run("(goto robot kitchen_1 kitchen_1)")
    c = dict(obj(sim, "Cloth|1")["position"])
    sim.steps.clear()
    ex.run("(pick robot cloth_1 kitchen_1)", attempt=1)
    kw = sim.steps[0][1]
    assert abs(kw["position"]["x"] - (c["x"] - 0.5)) < 1e-6  # same-spot pose skipped


def test_pick_falls_back_to_nearest_position_without_poses():
    sim, names, ex = _make_pose_sim(lambda sim: {})
    ex.run("(goto robot kitchen_1 kitchen_1)")
    assert ex.run("(pick robot cloth_1 kitchen_1)").success


def test_place_keeps_nearest_position_approach():
    """Placing needs a visible free spot on the surface: the nearest position facing
    the receptacle works better there than interactable poses (diagnostic)."""
    def poses(sim):
        r = obj(sim, "DiningTable|1")
        return {"DiningTable|1": [_pose_near(r, 0.4)]}
    sim, names, ex = _make_pose_sim(poses)
    ex.run("(goto robot kitchen_1 kitchen_1)")
    sim.steps.clear()
    ex.run("(place_on robot cloth_1 diningtable_1 kitchen_1)")
    tele = [kw for a, kw in sim.steps if a == "Teleport"]
    assert tele and "standing" not in tele[0]


def test_drop_forces_the_drop():
    """DropHandObject fails when the held item touches the agent or furniture
    (2 of 14 without force, 5 of 5 with); drop means put it down in this room."""
    sim, names, ex = _make_pose_sim(lambda sim: {})
    ex.run("(goto robot kitchen_1 kitchen_1)")
    ex.run("(pick robot cloth_1 kitchen_1)")
    sim.steps.clear()
    assert ex.run("(drop robot cloth_1 kitchen_1)").success
    assert sim.steps == [("DropHandObject", {"forceAction": True})]
