from __future__ import annotations

import json
import os

from closed_loop.naming import NameMap
from closed_loop.observer import OBSERVED_PREDICATES, observe, sync_init
from closed_loop.pddl_io import Domain
from sim.fake_sim import FakeSim

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def make():
    with open(os.path.join(FIX, "mini_house.json")) as f:
        house = json.load(f)
    with open(os.path.join(FIX, "mini_metadata.json")) as f:
        meta = json.load(f)
    sim = FakeSim(house, meta)
    names = NameMap(sim.objects(), [r.name for r in sim.rooms()])
    return sim, names


def test_observe_initial_fixture():
    sim, names = make()
    obs = observe(sim, names)
    assert ("agent_at", "robot", "kitchen_1") in obs
    assert ("item_in", "mug_1", "cabinet_1") in obs
    assert ("item_inside", "mug_1") in obs
    assert ("item_dirty", "cloth_1") in obs
    assert ("item_on", "plate_1", "diningtable_1") in obs
    assert ("item_at", "plate_1", "kitchen_1") in obs
    assert not any(a[0] == "agent_has_item" for a in obs)
    assert {a[0] for a in obs} <= OBSERVED_PREDICATES


def test_held_item_follows_agent():
    sim, names = make()
    sim.step("PickupObject", objectId="Plate|1")
    sim.step("Teleport", position={"x": 5.0, "y": 0.9, "z": 2.0})
    obs = observe(sim, names)
    assert ("agent_has_item", "robot", "plate_1") in obs
    assert ("agent_loaded", "robot") in obs
    assert ("agent_at", "robot", "livingroom_1") in obs
    assert not [a for a in obs if a[0] == "item_at" and a[1] == "plate_1"]
    assert not [a for a in obs if a[0] in ("item_on", "item_in") and a[1] == "plate_1"]
    sim.step("DropHandObject")
    obs = observe(sim, names)
    assert ("item_at", "plate_1", "livingroom_1") in obs
    assert not any(a[0] == "agent_has_item" for a in obs)


def test_sync_replaces_only_shared_observed():
    ref = Domain("r", [], {"agent_at": 2, "item_dirty": 1, "neighbor": 2}, {})
    llm = Domain("l", [], {"agent_at": 2, "neighbor": 2}, {})
    old = {("agent_at", "robot", "bedroom_1"), ("item_dirty", "cup_1"),
           ("neighbor", "kitchen_1", "livingroom_1")}
    observed = {("agent_at", "robot", "kitchen_1"), ("item_dirty", "cloth_1")}
    new, rep = sync_init(old, observed, llm, ref)
    assert ("agent_at", "robot", "kitchen_1") in new
    assert ("agent_at", "robot", "bedroom_1") not in new
    assert ("item_dirty", "cup_1") in new and ("item_dirty", "cloth_1") not in new
    assert ("neighbor", "kitchen_1", "livingroom_1") in new
    assert rep.replaced == {"agent_at"} and rep.kept == {"item_dirty", "neighbor"}
    assert rep.removed == {("agent_at", "robot", "bedroom_1")}
    assert rep.added == {("agent_at", "robot", "kitchen_1")}


def test_garbagecan_put_is_item_in_and_inside():
    sim, names = make()
    sim.step("Teleport", position={"x": 0.5, "y": 0.9, "z": 3.5})
    sim.step("Teleport", position={"x": 5.0, "y": 0.9, "z": 1.0})
    assert sim.step("PickupObject", objectId="TissueBox|1").success
    sim.step("Teleport", position={"x": 0.5, "y": 0.9, "z": 3.5})
    assert sim.step("PutObject", objectId="GarbageCan|1").success
    obs = observe(sim, names)
    assert ("item_in", "tissuebox_1", "garbagecan_1") in obs
    assert ("item_inside", "tissuebox_1") in obs
    assert ("item_on", "tissuebox_1", "garbagecan_1") not in obs


def test_laundryhamper_is_surface_even_if_openable():
    sim, names = make()
    sim._objs["LaundryHamper|1"]["openable"] = True
    sim._objs["LaundryHamper|1"]["isOpen"] = True
    sim.step("Teleport", position={"x": 3.5, "y": 0.9, "z": 0.5})
    assert sim.step("PickupObject", objectId="Cloth|1").success
    sim.step("Teleport", position={"x": 10.0, "y": 0.9, "z": 2.0})
    assert sim.step("PutObject", objectId="LaundryHamper|1").success
    obs = observe(sim, names)
    assert ("item_on", "cloth_1", "laundryhamper_1") in obs
    assert ("item_in", "cloth_1", "laundryhamper_1") not in obs


def test_dresser_is_surface():
    """Dresser is the laundry target in houses without a hamper: contents are item_on."""
    from closed_loop.observer import SURFACE_TYPES
    assert "Dresser" in SURFACE_TYPES and "Bed" not in SURFACE_TYPES
