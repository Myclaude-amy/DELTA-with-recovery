from __future__ import annotations

import json
import os

import pytest

from sim.thor_sim import ThorSim
from tests.helpers import FIX


class _Event:
    def __init__(self, metadata):
        self.metadata = metadata


class FakeController:
    """Records steps; PlaceObjectAtPoint succeeds only at ``good_points``."""

    def __init__(self, objects, reachable, good_points=None):
        self.objects = objects
        self.reachable = reachable
        self.good_points = good_points
        self.calls = []
        self.resets = []
        self.held = []
        self.last_event = self._event(True, "")

    def _event(self, ok, err, ret=None):
        return _Event({"lastActionSuccess": ok, "errorMessage": err, "actionReturn": ret,
                       "objects": self.objects,
                       "agent": {"position": {"x": 1.5, "y": 0.9, "z": 1.5},
                                 "rotation": {"x": 0, "y": 90, "z": 0}},
                       "inventoryObjects": [{"objectId": h} for h in self.held]})

    def reset(self, scene=None, **kw):
        self.resets.append(scene)
        self.last_event = self._event(True, "")
        return self.last_event

    def step(self, action=None, **kw):
        self.calls.append((action, kw))
        ok, err, ret = True, "", None
        if action == "GetReachablePositions":
            ret = self.reachable
        elif action == "PlaceObjectAtPoint":
            pt = (kw["position"]["x"], kw["position"]["z"])
            if self.good_points is not None and pt not in self.good_points:
                ok, err = False, "no valid placement"
        elif action == "DirtyObject" and kw.get("objectId") == "Bad|1":
            ok, err = False, "object not dirtyable"
        self.last_event = self._event(ok, err, ret)
        return self.last_event


def house():
    with open(os.path.join(FIX, "mini_house.json")) as f:
        return json.load(f)


def objects():
    with open(os.path.join(FIX, "mini_metadata.json")) as f:
        return json.load(f)["objects"]


REACH = [{"x": x + 0.5, "y": 0.9, "z": z + 0.5} for x in range(12) for z in range(4)]


def test_import_without_ai2thor_and_basic_passthrough():
    c = FakeController(objects(), REACH)
    sim = ThorSim(house(), controller=c)
    assert [r.name for r in sim.rooms()] == ["bedroom_1", "kitchen_1", "livingroom_1"]
    assert ("kitchen_1", "livingroom_1") in sim.neighbors()
    sim.reset([])
    assert sim.objects() == objects()
    assert sim.reachable_positions() == REACH
    c.held = ["Plate|1"]
    c.step("Pass")  # refresh last_event
    a = sim.agent()
    assert a["heldObjectId"] == "Plate|1" and a["position"]["x"] == 1.5
    c.held = []
    c.step("Pass")
    assert sim.agent()["heldObjectId"] is None
    r = sim.step("Teleport", position={"x": 0.5, "y": 0.9, "z": 0.5},
                 rotation={"x": 0, "y": 0, "z": 0})
    assert r.success and r.action == "Teleport"
    act, kw = c.calls[-1]
    assert act == "Teleport" and kw["horizon"] == 30 and kw["standing"] is True
    r = sim.step("DropHandObject")
    assert r.success and c.calls[-1][0] == "DropHandObject"


def test_failed_step_reports_error():
    c = FakeController(objects(), REACH)
    sim = ThorSim(house(), controller=c)
    r = sim.step("DirtyObject", objectId="Bad|1")
    assert not r.success and r.error == "object not dirtyable"


def test_place_retries_nearest_reachable_in_room():
    # target point (2.0, 2.0) in kitchen_1; only reachable (2.5, 2.5) accepts it
    c = FakeController(objects(), REACH, good_points={(2.5, 2.5)})
    sim = ThorSim(house(), controller=c)
    sim.reset([{"action": "PlaceObjectAtPoint", "objectId": "Plate|1",
                "position": {"x": 2.0, "y": 0.9, "z": 2.0}}])
    places = [kw for a, kw in c.calls if a == "PlaceObjectAtPoint"]
    assert len(places) >= 2
    assert places[-1]["position"]["x"] == 2.5 and places[-1]["position"]["z"] == 2.5
    # retries stay inside the target room and use the object's current y
    for kw in places[1:]:
        assert kw["position"]["x"] < 4.0
        assert kw["position"]["y"] == 0.9


def test_setup_failure_raises():
    c = FakeController(objects(), REACH, good_points=set())
    sim = ThorSim(house(), controller=c)
    with pytest.raises(RuntimeError):
        sim.reset([{"action": "PlaceObjectAtPoint", "objectId": "Plate|1",
                    "position": {"x": 2.0, "y": 0.9, "z": 2.0}}])
    places = [kw for a, kw in c.calls if a == "PlaceObjectAtPoint"]
    assert len(places) == 1 + 5
    with pytest.raises(RuntimeError):
        sim.reset([{"action": "DirtyObject", "objectId": "Bad|1"}])


def test_interactable_poses_passes_through_and_handles_failure():
    poses = [{"x": 1.0, "y": 0.9, "z": 2.0, "rotation": 90.0, "horizon": 0.0, "standing": False}]

    class C(FakeController):
        def step(self, action=None, **kw):
            if action == "GetInteractablePoses":
                self.calls.append((action, kw))
                ok = kw["objectId"] == "Plate|1"
                self.last_event = self._event(ok, "" if ok else "not found", poses if ok else None)
                return self.last_event
            return super().step(action, **kw)

    c = C(objects(), REACH)
    sim = ThorSim(house(), controller=c)
    assert sim.interactable_poses("Plate|1") == poses
    assert sim.interactable_poses("Nope|1") == []
