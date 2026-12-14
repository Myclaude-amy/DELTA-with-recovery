from __future__ import annotations

import json
import os

from sim.fake_sim import FakeSim

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def make():
    with open(os.path.join(FIX, "mini_house.json")) as f:
        house = json.load(f)
    with open(os.path.join(FIX, "mini_metadata.json")) as f:
        meta = json.load(f)
    return FakeSim(house, meta)


def obj(sim, oid):
    return [o for o in sim.objects() if o["objectId"] == oid][0]


def tp(sim, x, z):
    return sim.step("Teleport", position={"x": x, "y": 0.9, "z": z}, rotation={"x": 0, "y": 0, "z": 0})


def test_fake_pick_succeeds_near():
    sim = make()
    r = sim.step("PickupObject", objectId="Plate|1")
    assert r.success and r.action == "PickupObject"
    assert sim.agent()["heldObjectId"] == "Plate|1"
    assert obj(sim, "Plate|1")["isPickedUp"] is True
    assert "Plate|1" not in obj(sim, "DiningTable|1")["receptacleObjectIds"]


def test_fake_pick_fails_when_far():
    sim = make()
    tp(sim, 7.0, 3.0)
    r = sim.step("PickupObject", objectId="Plate|1")
    assert not r.success and r.error == "object not visible or too far"


def test_fake_pick_fails_hand_full():
    sim = make()
    assert sim.step("PickupObject", objectId="Plate|1").success
    r = sim.step("PickupObject", objectId="Plate|2")
    assert not r.success and r.error == "Agent hand is full"


def test_fake_pick_not_pickupable():
    sim = make()
    r = sim.step("PickupObject", objectId="DiningTable|1")
    assert not r.success and r.error == "object not pickupable"


def test_fake_pick_inside_closed_cabinet_fails_then_succeeds_after_open():
    sim = make()
    tp(sim, 3.0, 2.5)
    r = sim.step("PickupObject", objectId="Mug|1")
    assert not r.success and r.error == "object not visible or too far"
    assert sim.step("OpenObject", objectId="Cabinet|1").success
    assert obj(sim, "Cabinet|1")["isOpen"] is True
    assert sim.step("PickupObject", objectId="Mug|1").success


def test_fake_put_object():
    sim = make()
    assert sim.step("PickupObject", objectId="Plate|1").success
    r = sim.step("PutObject", objectId="Cup|1")
    assert r.success
    assert sim.agent()["heldObjectId"] is None
    p = obj(sim, "Plate|1")
    assert p["isPickedUp"] is False and p["parentReceptacles"] == ["Cup|1"]
    assert "Plate|1" in obj(sim, "Cup|1")["receptacleObjectIds"]


def test_fake_put_errors():
    sim = make()
    r = sim.step("PutObject", objectId="DiningTable|1")
    assert not r.success and r.error == "Agent hand is empty"
    tp(sim, 3.0, 2.5)
    assert sim.step("PickupObject", objectId="Cloth|1").error == "object not visible or too far"
    tp(sim, 3.5, 1.0)
    assert sim.step("PickupObject", objectId="Cloth|1").success
    tp(sim, 3.0, 2.5)
    r = sim.step("PutObject", objectId="Cabinet|1")
    assert not r.success and r.error == "receptacle is closed"
    r = sim.step("PutObject", objectId="Fork|1")
    assert not r.success and r.error == "object not a receptacle"
    tp(sim, 7.0, 3.0)
    r = sim.step("PutObject", objectId="GarbageCan|1")
    assert not r.success and r.error == "object not visible or too far"


def test_fake_faucet_cleans_items_in_sink():
    sim = make()
    assert obj(sim, "Cloth|1")["isDirty"] is True
    tp(sim, 3.5, 1.2)
    assert sim.step("ToggleObjectOn", objectId="Faucet|1").success
    assert obj(sim, "Faucet|1")["isToggled"] is True
    assert obj(sim, "Cloth|1")["isDirty"] is False
    assert obj(sim, "Mug|1")["isDirty"] is True
    assert sim.step("ToggleObjectOff", objectId="Faucet|1").success
    assert obj(sim, "Faucet|1")["isToggled"] is False


def test_inject_failure_consumed():
    sim = make()
    sim.inject_failure("PickupObject", 1, "boom")
    r1 = sim.step("PickupObject", objectId="Plate|1")
    assert not r1.success and r1.error == "boom"
    assert sim.step("PickupObject", objectId="Plate|1").success


def test_reset_applies_setup_and_restores():
    sim = make()
    sim.step("PickupObject", objectId="Plate|1")
    sim.reset([{"action": "DirtyObject", "objectId": "Plate|2"}])
    assert sim.agent()["heldObjectId"] is None
    assert obj(sim, "Plate|1")["isPickedUp"] is False
    assert obj(sim, "Plate|2")["isDirty"] is True
    sim.reset([])
    assert obj(sim, "Plate|2")["isDirty"] is False


def test_misc_interface():
    sim = make()
    assert len(sim.rooms()) == 3 and ("kitchen_1", "livingroom_1") in sim.neighbors()
    assert sim.reachable_positions()
    assert sim.step("CleanObject", objectId="Mug|1").success
    assert obj(sim, "Mug|1")["isDirty"] is False
    assert not sim.step("Bogus").success
    assert sim.step("PickupObject", objectId="Nope|9").error == "object not found"


def test_fake_drop_hand_object():
    sim = make()
    assert sim.step("DropHandObject").error == "Agent hand is empty"
    sim.step("PickupObject", objectId="Plate|1")
    tp(sim, 5.0, 2.0)
    r = sim.step("DropHandObject")
    assert r.success
    o = obj(sim, "Plate|1")
    assert o["isPickedUp"] is False and not o["parentReceptacles"]
    assert o["position"]["x"] == 5.0 and sim.agent()["heldObjectId"] is None


def test_place_object_at_point_only_moves_position():
    sim = make()
    sim.reset([{"action": "PlaceObjectAtPoint", "objectId": "Plate|1",
                "position": {"x": 6.0, "y": 0.9, "z": 2.0}}])
    p = obj(sim, "Plate|1")
    assert p["position"] == {"x": 6.0, "y": 0.9, "z": 2.0}
    assert p["parentReceptacles"] == []
    assert "Plate|1" not in obj(sim, "DiningTable|1")["receptacleObjectIds"]
    assert not sim.step("PlaceObjectAtPoint", objectId="Nope|9",
                        position={"x": 1, "y": 0, "z": 1}).success
